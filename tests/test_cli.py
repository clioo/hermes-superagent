import argparse
import importlib.util
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The same relative imports a standalone Hermes plugin uses.
        spec = importlib.util.spec_from_file_location("fixture_superagent", ROOT / "__init__.py")
        cls.plugin = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.plugin)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "fresh"
        self.ctx = SimpleNamespace(
            register_cli_command=Mock(),
            register_platform_handler=Mock(),
            on_unload=Mock(),
            llm=None,
            state=SimpleNamespace(data_dir=self.root),
        )
        self.plugin.register(self.ctx)
        name, _, setup, self.handle = self.ctx.register_cli_command.call_args.args
        self.assertEqual(name, "superagent")
        self.parser = argparse.ArgumentParser()
        setup(self.parser)
        self.cli = sys.modules["fixture_superagent.superagent.cli"]

    def call(self, *argv, fails=None):
        args = self.parser.parse_args(argv)
        out = io.StringIO()
        with redirect_stdout(out):
            if fails is None:
                self.handle(args)
            else:
                with self.assertRaises(SystemExit) as stop:
                    self.handle(args)
                self.assertIn(fails, str(stop.exception))
        return out.getvalue().strip()

    def test_the_listener_is_released_on_unload(self):
        self.assertEqual(self.ctx.register_platform_handler.call_args.args[0], "whatsapp")
        reader = self.ctx.on_unload.call_args.args[0].__self__
        self.assertIs(self.ctx.register_platform_handler.call_args.args[1].__self__, reader)
        self.assertFalse(self.root.exists(), "installing writes nothing")

    def test_loop_commands_use_the_private_file(self):
        self.root.mkdir()
        (self.root / "loop.private.yaml").write_text(
            f"source: [{sys.executable}, -c, 'print([])']\nagent: [unused]\n"
        )
        self.assertEqual(self.call("loop", "tick"), "")
        self.assertEqual(self.call("loop", "status"), "")
        for argv in (["status", "T-1"], ["release"], ["stop"]):
            self.call("loop", *argv, fails="A ticket goes only with")
        self.call("loop", "answer", "T-1", fails="A text goes only with")
        for argv in (["release", "T-1"], ["stop", "T-1"], ["answer", "T-1", "yes"]):
            self.call("loop", *argv, fails="Unknown ticket")

    def test_loop_first_steps(self):
        with patch.object(self.cli.start, "command") as command:
            for argv in (["init"], ["doctor"], ["tick", "--dry-run"]):
                self.call("loop", *argv)
        self.assertEqual(command.call_count, 3)
        with patch.object(self.cli.start, "command", side_effect=FileExistsError):
            self.call("loop", "init", fails="already exists")

    def test_listen_commands(self):
        self.assertEqual(self.call("listen", "status"), "No groups chosen")
        self.assertEqual(self.call("listen", "digest"), "")
        self.assertEqual(self.call("listen", "inbox"), "{}")
        self.assertIn("No groups seen", self.call("listen", "groups"))
        self.call("listen", "accepted", "3", "X-1", fails="There is no such item")
        for action in ("add", "remove"):
            self.call("listen", action, "3", fails="There is no such group")
        self.assertIn("Deleted", self.call("listen", "forget"))
        self.call("listen", "doctor", fails="has not loaded")
        with patch.object(self.cli.listen, "doctor", return_value=("Ready", True)):
            self.assertEqual(self.call("listen", "doctor"), "Ready")
        with patch.object(self.cli.listen, "status", side_effect=sqlite3.Error):
            self.call("listen", "status", fails="Check Superagent's local files (Error)")


if __name__ == "__main__":
    unittest.main()
