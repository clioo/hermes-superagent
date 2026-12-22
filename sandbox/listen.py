"""Compare the real WhatsApp adapter with and without the listener, using a fake local bridge.

It also breaks the listener, locks its database and turns the plugin off while connected.

Run: HERMES_SOURCE=... "$HERMES_SOURCE/venv/bin/python" sandbox/listen.py
No account, model or real profile is used.
"""

import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOT, TEAM, OTHER = "999@s.whatsapp.net", "1@g.us", "2@g.us"


def message(number, body, chat=TEAM, **extra):
    data = dict(
        messageId=f"m{number}",
        chatId=chat,
        senderId="5@s.whatsapp.net",
        senderName="Ana",
        chatName="Team",
        isGroup=chat.endswith("@g.us"),
        body=body,
        hasMedia=False,
        mediaType="",
        mediaUrls=[],
        mentionedIds=[],
        botIds=[BOT],
        timestamp=1,
    )
    return {**data, **extra}


STORY = [
    message(1, "I will send the logo tomorrow"),
    message(2, "@999 how are we doing?", mentionedIds=[BOT]),
    message(
        3,
        "It is done",
        hasQuotedMessage=True,
        quotedMessageId="b1",
        quotedParticipant=BOT,
        quotedText="Did you finish the standup?",
    ),
    message(4, "/status"),
    message(5, "Private", chat="5@s.whatsapp.net"),
    message(6, "A group nobody chose", chat=OTHER),
    message(7, "I am blocked, I have no access"),
    {"event": "delivery_status", "messageId": "b1", "chatId": TEAM, "status": "read"},
]


def database():
    return next(Path(os.environ["HERMES_HOME"]).rglob("listen.sqlite"))


async def play(mode):
    from aiohttp import ClientSession, web
    from gateway.config import PlatformConfig
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from plugins.platforms.whatsapp.adapter import WhatsAppAdapter

    calls, batches = [], [STORY]

    async def serve(request):
        calls.append(f"{request.method} {request.path}")
        if request.path.startswith("/chat/"):
            return web.json_response({"name": "Team", "isGroup": True})
        return web.json_response(batches.pop() if batches else [])

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    discover_plugins()
    adapter = WhatsAppAdapter(
        PlatformConfig(
            enabled=True,
            extra=dict(
                bridge_port=port,
                require_mention=True,
                group_policy="allowlist",
                group_allow_from=[TEAM, OTHER],
                dm_policy="allowlist",
                allow_from=["5@s.whatsapp.net"],
            ),
        )
    )
    handled = []

    async def handle(event):
        handled.append([event.message_id, event.text, event.reply_to_text])

    adapter.handle_message = handle
    adapter._enqueue_text_event = lambda e: handled.append([e.message_id, e.text, e.reply_to_text])
    adapter._bridge_port, adapter._running = port, True
    adapter._wire_plugin_handlers(None)
    adapter._wire_plugin_handlers(None)
    lock = None
    if mode == "locked":
        await asyncio.sleep(0.5)  # Let the listener create its database first.
        lock = sqlite3.connect(database())
        lock.execute("begin exclusive")
    if mode == "off":
        assert get_plugin_manager().unload("hermes-superagent"), "could not turn it off"
    async with ClientSession() as session:
        adapter._http_session = session
        task = asyncio.create_task(adapter._poll_messages())
        await asyncio.sleep(2)
        start = time.monotonic()
        await asyncio.gather(*(asyncio.to_thread(int) for _ in range(50)))
        delay = time.monotonic() - start
        if lock:
            lock.close()
        await asyncio.sleep(1)
        adapter._running = False
        await asyncio.wait_for(task, 5)
    await runner.cleanup()
    loaded = "hermes-superagent" in str(
        list(get_plugin_manager()._platform_handler_factories.values())
    )
    wrapped = hasattr(adapter._process_inbound, "superagent_original")
    sent = [c for c in calls if c != "GET /messages"]
    row = dict(mode=mode, handled=handled, sent=sent, loaded=loaded, wrapped=wrapped, delay=delay)
    print(json.dumps(row))


def scene(mode):
    """Each mode gets its own process and disposable home."""
    with tempfile.TemporaryDirectory(prefix="superagent-listen-") as folder:
        home = Path(folder) / ".hermes"
        plugin = home / "plugins" / "hermes-superagent"
        home.mkdir()
        shutil.copytree(ROOT, plugin, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
        enabled = [] if mode == "without" else ["hermes-superagent"]
        (home / "config.yaml").write_text(json.dumps({"plugins": {"enabled": enabled}}))
        env = {
            "PATH": os.environ["PATH"],
            "HOME": folder,
            "HERMES_HOME": str(home),
            "PYTHONPATH": os.environ["HERMES_SOURCE"],
        }
        config = {"without": None, "broken": "- broken\n"}.get(mode, "groups: {1@g.us: Team}\n")
        if config:
            # The host decides the data folder, so ask it instead of guessing.
            ask = (
                "from hermes_cli.plugins import discover_plugins as d;"
                "import hermes_cli.plugins_context as c;"
                "old=c.PluginContext.register_cli_command;"
                "c.PluginContext.register_cli_command=lambda s,*a,**k:("
                "print('DATA',s.state.data_dir) if a[0]=='superagent' else None,old(s,*a,**k))[1];"
                "d()"
            )
            out = subprocess.run(
                [sys.executable, "-c", ask], env=env, capture_output=True, text=True, timeout=60
            )
            where = [x[5:] for x in out.stdout.splitlines() if x.startswith("DATA ")]
            if not where:
                raise SystemExit(out.stderr[-1500:] or "The plugin did not load")
            Path(where[-1]).mkdir(parents=True, exist_ok=True)
            (Path(where[-1]) / "listen.private.yaml").write_text(config)
        done = subprocess.run(
            [sys.executable, __file__, "play", mode],
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        rows = [x for x in done.stdout.splitlines() if x.startswith('{"mode"')]
        if not rows:
            raise SystemExit(done.stderr[-3000:] + done.stdout[-1000:])
        result = json.loads(rows[-1])
        result["stored"] = []
        for path in home.rglob("listen.sqlite"):
            db = sqlite3.connect(path)
            result["stored"] = [r[0] for r in db.execute("select id from messages order by id")]
            db.close()
        return result


def main():
    from concurrent.futures import ThreadPoolExecutor

    modes = ["without", "with", "broken", "locked", "off"]
    with ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(scene, modes))
    base, on, broken, locked, off = rows
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))
    assert [x[0] for x in base["handled"]] == ["m2", "m3", "m4", "m5"], "unexpected scenario"
    assert not base["loaded"] and on["wrapped"] and broken["wrapped"] and locked["wrapped"]
    assert not off["wrapped"], "kept reading after it was turned off"
    assert all(row["handled"] == base["handled"] for row in rows), "a reply changed"
    names = {f"GET /chat/{chat}" for chat in (TEAM, OTHER)}  # Read-only, once per group.
    assert all(set(row["sent"]) <= names and len(row["sent"]) <= 2 for row in rows), "it wrote"
    assert max(row["delay"] for row in rows) < 0.5, "it used the threads Hermes shares"
    assert on["stored"] == locked["stored"] == ["m1", "m2", "m3", "m4", "m7"], "wrong capture"
    assert base["stored"] == broken["stored"] == off["stored"] == []
    print(
        "OK: same replies without the listener, with it, broken, with a locked database and turned off"
    )


if __name__ == "__main__":
    if sys.argv[1:2] == ["play"]:
        asyncio.run(play(sys.argv[2]))
    else:
        main()
