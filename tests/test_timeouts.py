import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import resync


class TimeoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.startup = Path(self.tmp.name) / "Claude Resync.lnk"
        self.startup_patch = mock.patch.object(resync, "STARTUP", self.startup)
        self.startup_patch.start()

    def tearDown(self):
        self.startup_patch.stop()
        self.tmp.cleanup()

    def test_install_passes_timeout_and_handles_timeout_expired(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs["timeout"])

        out = io.StringIO()
        with mock.patch.object(resync.os, "name", "nt"), \
             mock.patch.object(resync.subprocess, "run", side_effect=fake_run), \
             contextlib.redirect_stdout(out):
            rc = resync.install(None)

        self.assertEqual(captured["timeout"], resync.POWERSHELL_TIMEOUT_S)
        self.assertEqual(rc, 1)
        self.assertIn("timed out", out.getvalue())

    def test_install_success_passes_timeout(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            self.startup.write_bytes(b"shortcut")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        out = io.StringIO()
        with mock.patch.object(resync.os, "name", "nt"), \
             mock.patch.object(resync.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(resync, "watch_running", return_value=True), \
             contextlib.redirect_stdout(out):
            rc = resync.install(None)

        self.assertEqual(captured["timeout"], resync.POWERSHELL_TIMEOUT_S)
        self.assertEqual(rc, 0)
        self.assertIn("installed", out.getvalue())

    def test_uninstall_passes_timeout_and_handles_timeout_expired(self):
        self.startup.write_bytes(b"shortcut")
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs["timeout"])

        out = io.StringIO()
        with mock.patch.object(resync.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(resync, "watch_running", return_value=True), \
             contextlib.redirect_stdout(out):
            rc = resync.uninstall(None)

        self.assertEqual(captured["timeout"], resync.POWERSHELL_TIMEOUT_S)
        self.assertEqual(rc, 1)
        self.assertFalse(self.startup.exists())
        self.assertIn("Timed out", out.getvalue())
        self.assertIn("still running", out.getvalue())

    def test_uninstall_success_passes_timeout(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["timeout"] = kwargs.get("timeout")
            return subprocess.CompletedProcess(cmd, 0)

        out = io.StringIO()
        with mock.patch.object(resync.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(resync, "watch_running", return_value=False), \
             contextlib.redirect_stdout(out):
            rc = resync.uninstall(None)

        self.assertEqual(captured["timeout"], resync.POWERSHELL_TIMEOUT_S)
        self.assertEqual(rc, 0)
        self.assertIn("stopped", out.getvalue())


if __name__ == "__main__":
    unittest.main()
