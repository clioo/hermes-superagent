"""The `hermes superagent` command and the WhatsApp listener hook."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import yaml

from . import listen, loop, start

LOOP = "loop.private.yaml"


def setup(parser):
    parser.add_argument("--config", type=Path, dest="superagent_config", help="Private YAML to use")
    commands = parser.add_subparsers(dest="operation", required=True)
    cycle = commands.add_parser("loop", help="Move the tickets of a source forward")
    cycle.add_argument(
        "action", choices=["tick", "status", "release", "answer", "stop", "init", "doctor"]
    )
    cycle.add_argument("ticket", nargs="?")
    cycle.add_argument("text", nargs="?", help="Your reply, for answer")
    cycle.add_argument("--github", help="owner/repo, for init")
    cycle.add_argument("--checkout", type=Path, help="Local clone, for init")
    cycle.add_argument("--dry-run", action="store_true", help="Rehearse a tick")
    ear = commands.add_parser("listen", help="Propose open items from the groups you choose")
    ear.add_argument(
        "action",
        choices=["groups", "add", "remove", "forget", "doctor"]
        + ["digest", "status", "accepted", "discarded", "inbox"],
    )
    ear.add_argument("number", nargs="?", type=int, help="Group or item number")
    ear.add_argument("linked", nargs="?", metavar="TICKET", help="Ticket to link with accepted")


def run_loop(root, config, args):
    if (args.action in ("release", "answer", "stop")) != bool(args.ticket):
        raise ValueError("A ticket goes only with release, answer or stop")
    if (args.action == "answer") != (args.text is not None):
        raise ValueError("A text goes only with answer")
    config = config or root / LOOP
    if args.action in ("init", "doctor") or args.dry_run:
        return start.command(config, args)
    return loop.command(
        [args.action, config, *(x for x in (args.ticket, args.text) if x is not None)]
    )


def run_listen(root, config, args, llm):
    config = config or root / listen.FILE
    if args.action in listen.MARKS:
        return [listen.mark(root, args.number, args.action, args.linked)]
    if args.action in ("add", "remove"):
        return listen.switch(root, config, args.number, args.action == "add")
    if args.action == "doctor":
        line, good = listen.doctor(root, config)
        if not good:
            raise SystemExit(line)
        return [line]
    if args.action == "inbox":
        return [json.dumps(listen.inbox(root, config))]
    if args.action == "digest":
        return listen.digest(root, config, llm)
    return getattr(listen, args.action)(root, config)


def register(ctx):
    root = Path(ctx.state.data_dir)

    def handle(args):
        try:
            if args.operation == "loop":
                return run_loop(root, args.superagent_config, args)
            if lines := run_listen(root, args.superagent_config, args, ctx.llm):
                print("\n".join(lines))
        except FileExistsError:
            raise SystemExit("The file already exists. It was not changed") from None
        except (OSError, sqlite3.Error, yaml.YAMLError) as exc:
            raise SystemExit(f"Check Superagent's local files ({type(exc).__name__})") from None
        except ValueError as exc:
            raise SystemExit(str(exc)) from None

    ctx.register_cli_command("superagent", "Move work forward and notice it", setup, handle)
    reader = listen.Reader(root, root / listen.FILE)
    ctx.on_unload(reader.stop)
    ctx.register_platform_handler("whatsapp", reader.wire)
