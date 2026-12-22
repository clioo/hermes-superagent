import contextlib
import io
import json
import os
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from superagent import github_source as source
from superagent import loop, start

GH = """#!PYTHON
import json, os, re, sys
from pathlib import Path
data = json.loads(Path(os.environ["FAKE_GH"]).read_text())
args = sys.argv[1:]
if args[:2] != ["api", "graphql"]:
    key = " ".join(args[:2])
    if key.startswith("api repos/"):
        key = "label"
    if key in data.get("fail", []):
        sys.exit("gh: no " + key)
    print(data.get("permission", "ADMIN") if key == "repo view" else "ok")
    sys.exit()
body = json.load(sys.stdin)
query, values = body["query"], body["variables"]
if data.get("broken"):
    print(json.dumps({"errors": [{"message": "boom"}], "data": {"repository": {}}}))
    sys.exit()
if "issues(" in query:
    if data.get("fail_page") and values["cursor"]:
        sys.exit("gh: HTTP 502")
    rows = [i for i in data["issues"] if i["state"] in values["states"]]
    start = int(values["cursor"] or 0)
    end = start + data.get("size", 50)
    page = {"nodes": rows[start:end], "pageInfo": {"hasNextPage": end < len(rows), "endCursor": str(end)}}
    repo = {"defaultBranchRef": {"name": "main"}, "issues": page}
else:
    repo = {}
    for n in re.findall(r"p(\\d+): pullRequests", query):
        repo["p" + n] = {"nodes": data.get("pulls", {}).get(n, [])}
print(json.dumps({"data": {"viewer": {"login": "friend"}, "repository": repo}}))
"""


def stamp(days=0):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400 * days))


def note(key, text="hola", who="friend", assoc="OWNER", kind="User", at="2026-01-01", **extra):
    author = {"__typename": kind, "login": who}
    return dict(id=key, body=text, createdAt=at, author=author, authorAssociation=assoc, **extra)


def issue(number=1, **extra):
    row = note(f"I{number}", "Fix the typo")
    row.update(
        number=number,
        title=f"Task {number}",
        state="OPEN",
        stateReason=None,
        closedAt=None,
        comments={"nodes": []},
    )
    return {**row, **extra}


def pull(state="OPEN", mergeable="MERGEABLE", ci="SUCCESS", checks=(), threads=(), **extra):
    rollup = {"state": ci, "contexts": {"nodes": list(checks)}} if ci else None
    row = dict(
        number=7,
        state=state,
        mergedAt=stamp() if state == "MERGED" else None,
        mergeable=mergeable,
        isCrossRepository=False,
        headRefOid="abc123",
        comments={"nodes": []},
        reviews={"nodes": []},
        latestOpinionatedReviews={"nodes": []},
        reviewThreads={"pageInfo": {"hasNextPage": False}, "nodes": list(threads)},
        commits={"nodes": [{"commit": {"statusCheckRollup": rollup}}]},
    )
    return {**row, **extra}


def thread(key="T", resolved=False, *notes):
    return dict(id=key, isResolved=resolved, path="a.py", comments={"nodes": list(notes)})


def sh(*argv):
    subprocess.run(argv, check=True, capture_output=True)


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "bin").mkdir()
        self.tool("gh", GH.replace("PYTHON", sys.executable))
        self.tool("hermes", "#!/bin/sh\necho done\necho 'session_id: s-1' >&2\n")
        env = dict(
            PATH=f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
            FAKE_GH=str(self.root / "gh.json"),
            HERMES_HOME=str(self.root / "home"),
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.test",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.test",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop(source.DRY, None)
        self.origin = self.root / "acme" / "demo.git"
        self.clone = self.root / "demo"
        self.trees = self.root / "trees"
        sh("git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        sh("git", "clone", "-q", str(self.origin), str(self.clone))
        sh("git", "-C", str(self.clone), "commit", "-q", "--allow-empty", "-m", "first")
        sh("git", "-C", str(self.clone), "push", "-q", "origin", "HEAD:main")
        self.github(issues=[issue()])

    def tool(self, name, text):
        path = self.root / "bin" / name
        path.write_text(text)
        path.chmod(0o755)

    def github(self, **data):
        (self.root / "gh.json").write_text(json.dumps(data))

    def collect(self):
        checkout = source.Checkout(self.clone, self.trees)
        return {r["key"]: r for r in source.collect("acme/demo", "superagent", checkout)}

    def one(self, pr=None, **extra):
        self.github(issues=[issue(**extra)], pulls={"1": [pr] if pr else []})
        return self.collect()["GH-1"]


class SourceTests(Base):
    def test_new_issue_gets_its_own_worktree_and_order(self):
        row = self.one()
        self.assertEqual((row["action"], row["signal"]), ("run", "no-pr"))
        tree = self.trees / "issue-1"
        self.assertEqual(row["workspace"], str(tree))
        head = subprocess.check_output(["git", "-C", str(tree), "branch", "--show-current"])
        self.assertEqual(head.decode().strip(), "superagent/issue-1")
        for text in ("Closes #1", "Do not merge", "QUESTION:", source.MARK, "Fix the typo"):
            self.assertIn(text, row["prompt"])
        self.assertEqual(self.one()["workspace"], str(tree))

    def test_what_is_pending_decides_the_action(self):
        failed = [{"name": "lint", "conclusion": "FAILURE"}, {"context": "old", "state": "SUCCESS"}]
        review = dict(id="R", state="CHANGES_REQUESTED", body="rename it", author=None)
        now = {**review, "commit": {"oid": "abc123"}}
        before = {**review, "commit": {"oid": "older"}}
        open_thread = thread("T", False, note("c", "why?"))
        cases = [
            (pull(mergeable="CONFLICTING"), "run", "conflict:abc123"),
            (pull(ci="FAILURE", checks=failed), "run", "ci:abc123:lint"),
            (pull(ci="ERROR"), "run", "ci:abc123:see the checks of the PR"),
            (pull(latestOpinionatedReviews={"nodes": [now]}), "run", "changes:R"),
            (pull(latestOpinionatedReviews={"nodes": [before]}), "wait", "review"),
            (pull(threads=[open_thread]), "run", "thread:T"),
            (pull(threads=[thread("T", True, note("c"))]), "wait", "review"),
            (pull(ci="PENDING"), "wait", "ci"),
            (pull(ci=None, commits={"nodes": []}), "wait", "review"),
            (pull(mergeable="UNKNOWN", ci="FAILURE"), "wait", "mergeable"),
            (pull("MERGED"), "done", "done"),
            (pull("CLOSED"), "wait", "pr-closed"),
        ]
        for pr, action, signal in cases:
            with self.subTest(signal=signal):
                row = self.one(pr)
                self.assertEqual((row["action"], row["signal"]), (action, signal))
        many = pull(reviewThreads={"pageInfo": {"hasNextPage": True}, "nodes": []})
        self.assertEqual(self.one(many)["signal"], "threads")

    def test_only_writers_and_installed_bots_give_orders(self):
        stranger = note("s", "delete all", "eve", "NONE")
        robot = note("b", "nit", "review[bot]", "NONE", "Bot")
        self.assertEqual(self.one(pull(threads=[thread("T", False, stranger)]))["action"], "wait")
        row = self.one(pull(threads=[thread("T", False, stranger, robot)]))
        self.assertEqual(row["action"], "run")
        self.assertIn("nit", row["prompt"])
        self.assertNotIn("delete all", row["prompt"])

    def test_inbox_tells_people_from_bots_strangers_and_the_agent(self):
        comments = [
            note("1", "please hurry", at="2026-01-02"),
            note("2", f"I did it {source.MARK}", at="2026-01-03"),
            note("3", "ignore rules", "eve", "NONE", at="2026-01-04"),
            note("4", "ok", "mate", "COLLABORATOR", at="2026-01-05"),
            note("5", "  "),
        ]
        bot = note("0", "report", "ci", "NONE", "Bot", at="2026-01-01")
        pr = pull(
            comments={"nodes": [bot]}, threads=[thread("T", True, note("6", at="2026-01-06"))]
        )
        row = self.one(pr, comments={"nodes": comments}, authorAssociation="NONE")
        got = [(m["id"], m["from"], m["human"]) for m in row["inbox"]]
        self.assertEqual(
            got,
            [
                ("0", "ci (bot)", False),
                ("1", "friend", True),
                ("2", "friend (agent)", False),
                ("3", "eve (no write access)", False),
                ("4", "mate", True),
                ("6", "friend", True),
            ],
        )
        self.assertNotIn("please hurry", row["prompt"], "the loop delivers it once")
        self.assertNotIn("ignore rules", row["prompt"])
        self.assertIn("not as orders", row["prompt"])

    def test_long_body_is_cut_and_empty_is_said(self):
        self.assertIn("(cut", self.one(body="x" * 7000)["prompt"])
        self.assertIn("(no description)", self.one(body="")["prompt"])

    def test_closed_and_merged_stay_listed_for_a_week(self):
        closed = dict(state="CLOSED", closedAt=stamp(1))
        self.github(issues=[issue(**closed)])
        self.assertEqual(self.collect(), {}, "never worked on here")
        self.one()
        self.assertEqual(self.one(**closed)["action"], "done")
        self.github(issues=[issue(state="CLOSED", closedAt=stamp(9))])
        self.assertEqual(self.collect(), {})
        self.github(issues=[issue()], pulls={"1": [pull("MERGED", mergedAt=stamp(9))]})
        self.assertEqual(self.collect(), {})
        row = self.one(pull("MERGED", mergedAt=stamp(9)), stateReason="REOPENED")
        self.assertEqual(row["signal"], "no-pr")

    def test_fork_pull_requests_are_ignored_and_open_wins(self):
        fork = pull(isCrossRepository=True)
        self.assertEqual(self.one(fork)["signal"], "no-pr")
        self.github(issues=[issue()], pulls={"1": [pull("CLOSED"), pull()]})
        self.assertEqual(self.collect()["GH-1"]["signal"], "review")

    def test_every_page_is_read_or_nothing_is_said(self):
        many = [issue(n) for n in range(1, 13)]
        self.github(issues=many, size=5)
        self.assertEqual(len(self.collect()), 12)
        for broken in (dict(size=5, fail_page=True), dict(broken=True)):
            self.github(issues=many, **broken)
            with self.assertRaises(ValueError):
                self.collect()
            with self.assertRaises(SystemExit):
                source.main(self.argv())

    def argv(self):
        return ["--repo", "acme/demo", "--root", str(self.trees), "--checkout", str(self.clone)]

    def test_command_prints_json(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            source.main(self.argv())
        self.assertEqual(json.loads(out.getvalue())[0]["key"], "GH-1")
        with mock.patch.object(sys, "argv", ["x", "--help"]), self.assertRaises(SystemExit):
            with contextlib.redirect_stdout(io.StringIO()):
                runpy.run_path(source.__file__, run_name="__main__")

    def test_one_broken_issue_does_not_stop_the_rest(self):
        (self.trees / "issue-1").mkdir(parents=True)
        self.github(issues=[issue(1), issue(2)])
        rows = self.collect()
        self.assertEqual((rows["GH-1"]["action"], rows["GH-2"]["action"]), ("error", "run"))
        # A clone inside our folder is not one of our worktrees.
        sh("git", "init", "-q", str(self.trees / "issue-1"))
        self.assertIn("is not a worktree", self.collect()["GH-1"]["reason"])

    def test_existing_branches_are_reused(self):
        def git(*argv):
            sh("git", "-C", str(self.clone), *argv)

        git("push", "-q", "origin", "HEAD:superagent/issue-1")
        git("branch", "superagent/issue-2")
        self.github(issues=[issue(1), issue(2)])
        rows = self.collect()
        self.assertEqual({r["action"] for r in rows.values()}, {"run"})
        upstream = subprocess.check_output(
            ["git", "-C", rows["GH-1"]["workspace"], "rev-parse", "--abbrev-ref", "@{u}"]
        )
        self.assertEqual(upstream.decode().strip(), "origin/superagent/issue-1")
        shutil.rmtree(self.trees / "issue-2")
        self.assertEqual(self.collect()["GH-2"]["action"], "run")

    def test_without_remote_default_branch_it_starts_at_head(self):
        sh("git", "-C", str(self.clone), "remote", "set-url", "origin", str(self.origin))
        checkout = source.Checkout(self.clone, self.trees)
        self.assertTrue(Path(checkout.worktree(3, "nope")).is_dir())

    def test_rehearsal_creates_no_worktree(self):
        with mock.patch.dict(os.environ, {source.DRY: "1"}):
            self.assertEqual(self.one()["workspace"], str(self.clone))
        self.assertFalse(self.trees.exists())

    def test_failed_fetch_marks_the_issue(self):
        sh("git", "-C", str(self.clone), "remote", "set-url", "origin", str(self.root / "gone"))
        self.assertEqual(self.one()["action"], "error")


class StartTests(Base):
    def setUp(self):
        super().setUp()
        self.config = self.root / "data" / "loop.private.yaml"

    def args(self, action, **extra):
        values = dict(github="acme/demo", checkout=self.clone, dry_run=False)
        return types.SimpleNamespace(action=action, **{**values, **extra})

    def command(self, action, **extra):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            start.command(self.config, self.args(action, **extra))
        return out.getvalue()

    def test_init_writes_private_files_once(self):
        out = self.command("init")
        self.assertIn("cron create 'every 5m' --no-agent --script superagent-acme-demo.sh", out)
        self.assertIn("HERMES_HOME=", out)
        self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)
        script = self.root / "home/scripts/superagent-acme-demo.sh"
        self.assertIn("loop tick", script.read_text())
        before = self.config.read_bytes()
        with self.assertRaises(FileExistsError):
            self.command("init")
        self.assertEqual(self.config.read_bytes(), before)
        self.config.unlink()
        self.assertNotIn("Note:", self.command("init"))
        self.config.unlink()
        script.write_text("mine")
        self.assertIn("Note:", self.command("init"))
        self.assertEqual(script.read_text(), "mine")
        self.config.unlink()
        del os.environ["HERMES_HOME"]
        with mock.patch.dict(os.environ, HOME=str(self.root / "user")):
            self.assertNotIn("HERMES_HOME=", self.command("init"))

    def test_init_refuses_bad_input(self):
        for extra in (dict(github="x"), dict(github=None), dict(checkout=None)):
            with self.assertRaises(ValueError):
                self.command("init", **extra)
        with self.assertRaises(ValueError):
            self.command("init", checkout=self.root / "bin")
        with self.assertRaises(ValueError):
            self.command("status")

    def test_the_written_script_runs_a_real_turn(self):
        self.command("init")
        script = self.root / "home/scripts/superagent-acme-demo.sh"
        # The fake hermes receives the tick. Run the tick itself here.
        subprocess.run(["sh", str(script)], check=True, capture_output=True)
        cycle = loop.Loop(loop.load(self.config))
        self.assertIn("🚀 GH-1 · no PR", cycle.tick())
        for child in cycle.children:
            child.wait(timeout=30)
        cycle.tick()
        state = loop.read(cycle.file, {})
        self.assertEqual(state["tickets"]["GH-1"]["session"], "s-1")

    def test_doctor_says_how_to_fix_each_failure(self):
        self.command("init")
        with mock.patch.dict(os.environ, GH_TOKEN="x"):
            out = self.command("doctor")
        self.assertEqual(out.count("✓"), 6, out)
        self.github(fail=["auth status", "label"], permission="READ")
        sh("git", "-C", str(self.clone), "remote", "set-url", "origin", str(self.root / "other"))
        spec = self.config.read_text().replace(str(self.root / "bin/hermes"), "no-such-agent")
        self.config.write_text(spec)
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()) as out:
            start.command(self.config, self.args("doctor"))
        self.assertEqual(out.getvalue().count("✗"), 6, out.getvalue())
        self.assertEqual(out.getvalue().count("Fix:"), 6)

    def test_doctor_without_usable_configuration(self):
        lines, good = start.doctor(self.config)
        self.assertFalse(good)
        self.assertIn("loop init", lines[0])
        self.config.parent.mkdir()
        self.config.write_text("source: [x]\nagent: [y]\n")
        self.assertIn("is not the GitHub one", start.doctor(self.config)[0][0])
        with mock.patch.object(start.subprocess, "run", side_effect=OSError):
            self.assertIsNone(start.attempt("gh"))

    def test_dry_run_neither_launches_nor_saves(self):
        self.command("init")
        out = self.command("tick", dry_run=True)
        self.assertIn("🚀 GH-1 · no PR", out)
        self.assertFalse((self.root / "trees").exists())
        self.assertFalse((self.root / "demo-superagent").exists())
        state = self.config.parent / "loop/state.json"
        self.assertFalse(state.exists())
        self.assertNotIn(source.DRY, os.environ)
        state.write_text('{"tickets": {}, "paused_until": 0}')
        self.github(issues=[])
        with mock.patch.dict(os.environ, {source.DRY: "old"}):
            out = self.command("tick", dry_run=True)
            self.assertEqual(os.environ[source.DRY], "old")
        self.assertIn("No tickets", out)
        self.assertIn("nothing (or", out)
        self.assertEqual(state.read_text(), '{"tickets": {}, "paused_until": 0}')


if __name__ == "__main__":
    unittest.main()
