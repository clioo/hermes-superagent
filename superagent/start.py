"""First steps with GitHub: write the configuration, check it and rehearse a tick."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

from . import loop
from .github_source import DRY

SOURCE = Path(__file__).resolve().with_name("github_source.py")
REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
LABEL = "superagent"
# Hermes removes these before running a cron script, so checks must not rely on them.
SCRUBBED = ("GH_TOKEN", "GITHUB_TOKEN")


def attempt(*argv):
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None if done.returncode else done.stdout.strip()


def create(path, text, mode):
    """Write a new private file. An existing one is never replaced."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)


def init(config, repo, checkout):
    if not repo or not REPO.fullmatch(repo) or not checkout:
        raise ValueError("Use: loop init --github owner/repo --checkout PATH")
    top = attempt("git", "-C", str(checkout), "rev-parse", "--show-toplevel")
    if not top:
        raise ValueError(f"Not a git clone: {checkout}. Use: gh repo clone {repo}")
    top = Path(top)
    hermes = shutil.which("hermes") or "hermes"
    source = [sys.executable, str(SOURCE), "--repo", repo, "--label", LABEL]
    # Worktrees live beside the clone, outside the Hermes home.
    source += ["--root", str(top.parent / f"{top.name}-superagent"), "--checkout", str(top)]
    spec = dict(source=source, agent=[hermes, "chat"], slots=1)
    create(config, yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), 0o600)

    home = Path(os.environ.get("HERMES_HOME") or "~/.hermes").expanduser().absolute()
    name = "superagent-" + repo.replace("/", "-")
    script = home / "scripts" / (name + ".sh")
    tools = [shutil.which(x) for x in ("hermes", "gh", "git")]
    folders = dict.fromkeys(str(Path(t).parent) for t in tools if t)
    tick = shlex.join([hermes, "superagent", "--config", str(config), "loop", "tick"])
    body = (
        "#!/bin/sh\n"
        f"export HERMES_HOME={shlex.quote(str(home))}\n"
        f'export PATH={shlex.quote(os.pathsep.join(folders))}:"$PATH"\n'
        f"exec {tick}\n"
    )
    lines = [f"Configuration created: {config}"]
    try:
        create(script, body, 0o700)
    except FileExistsError:
        if script.read_text(encoding="utf-8") != body:
            lines.append(
                f"Note: {script} already existed and was not changed. Review it or delete it."
            )
    command = shlex.join(
        ["hermes", "cron", "create", "every 5m", "--no-agent", "--script", script.name]
        + ["--name", name, "--deliver", "local"]
    )
    if os.environ.get("HERMES_HOME"):
        command = f"HERMES_HOME={shlex.quote(str(home))} {command}"
    return [
        *lines,
        f"1. Add the {LABEL} label to an issue (create it with: gh label create {LABEL} -R {repo})",
        "2. Check: hermes superagent loop doctor",
        "3. Rehearse: hermes superagent loop tick --dry-run",
        "4. Schedule the loop:",
        f"   {command}",
    ]


def option(argv, name):
    return argv[argv.index(name) + 1] if name in argv[:-1] else None


def doctor(config):
    """Return one line per check and whether all of them passed."""
    fix = "hermes superagent loop init --github owner/repo --checkout PATH"
    try:
        cfg = loop.load(config)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"✗ Configuration: {type(exc).__name__}. Fix: {fix}"], False
    repo = option(cfg["source"], "--repo")
    checkout = option(cfg["source"], "--checkout")
    label = option(cfg["source"], "--label") or LABEL
    if not repo or not checkout:
        return [
            f"✗ The source is not the GitHub one. Fix: use another --config with `{fix}`"
        ], False
    checks = []

    def check(name, good, how):
        checks.append((bool(good), f"✓ {name}" if good else f"✗ {name}. Fix: {how}"))

    check("gh signed in", attempt("gh", "auth", "status") is not None, "gh auth login")
    allowed = attempt(
        "gh", "repo", "view", repo, "--json", "viewerPermission", "-q", ".viewerPermission"
    )
    check(
        f"Write access to {repo}",
        allowed in ("ADMIN", "MAINTAIN", "WRITE"),
        "check the name or ask the owner for write access",
    )
    check(
        f"Label {label}",
        attempt("gh", "api", f"repos/{repo}/labels/{label}") is not None,
        f"gh label create {label} -R {repo}",
    )
    origin = attempt("git", "-C", checkout, "remote", "get-url", "origin") or ""
    origin = origin.lower().rstrip("/").removesuffix(".git")
    check(
        f"Clone of {repo} in {checkout}",
        re.search(r"[:/]" + re.escape(repo.lower()) + "$", origin),
        f"gh repo clone {repo} PATH and set that path in {config}",
    )
    check(
        "git can read origin",
        attempt("git", "-C", checkout, "ls-remote", "--quiet", "origin", "HEAD") is not None,
        "gh auth setup-git",
    )
    check(
        f"Agent command ({cfg['agent'][0]})",
        shutil.which(cfg["agent"][0]),
        f"install Hermes or fix `agent` in {config}",
    )
    return [line for _, line in checks], all(good for good, _ in checks)


class Rehearsal(loop.Loop):
    """The real decisions, with a throwaway state file and no turns."""

    def launch(self, *_):
        return True


def dry_run(config):
    cfg = loop.load(config)
    real = Rehearsal(cfg)
    previous = os.environ.get(DRY)
    os.environ[DRY] = "1"
    try:
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "state.json"
            if real.file.exists():
                shutil.copy(real.file, copy)
            real.file = copy
            lines = real.tick()
            tickets = loop.read(copy, {"tickets": {}})["tickets"]
    finally:
        if previous is None:
            del os.environ[DRY]
        else:
            os.environ[DRY] = previous
    rows = [f"{k} · {v.get('action')} · {v.get('reason')}" for k, v in sorted(tickets.items())]
    return [
        "Rehearsal: nothing is launched or saved.",
        *(rows or ["No tickets"]),
        "It would now:",
        *(lines or ["nothing (or another loop is running)"]),
    ]


def command(config, args):
    if args.action == "init":
        lines = init(config.absolute(), args.github, args.checkout)
    elif args.action == "doctor":
        lines, good = doctor(config)
        if not good:
            print("\n".join(lines))
            raise SystemExit(1)
    elif args.action == "tick":
        lines = dry_run(config)
    else:
        raise ValueError("--dry-run only goes with tick")
    print("\n".join(lines))
