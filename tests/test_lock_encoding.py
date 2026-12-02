import locale
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import resync


PAYLOAD = "★ ™ café 🤖"
CHILD_SCRIPT = r'''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import resync
payload = "\u2605 \u2122 caf\u00e9 \U0001f916"
fh = resync.take_lock(Path(sys.argv[2]))
assert fh is not None
fh.write(payload)
fh.flush()
fh.seek(0)
assert fh.read() == payload
fh.close()
'''


class LockEncodingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.lock = Path(self.temp.name) / "watch.lock"

    def round_trip_through_lock_handle(self):
        fh = resync.take_lock(self.lock)
        self.assertIsNotNone(fh)
        try:
            fh.write(PAYLOAD)
            fh.flush()
            fh.seek(0)
            self.assertEqual(fh.read(), PAYLOAD)
        finally:
            fh.close()
        self.assertEqual(self.lock.read_text(encoding="utf-8"), PAYLOAD)

    def test_lock_round_trip_with_windows_cp1252_preferred_encoding(self):
        with mock.patch.object(locale, "getpreferredencoding", return_value="cp1252"):
            self.round_trip_through_lock_handle()

    def test_lock_round_trip_without_utf8_locale_or_pythonioencoding(self):
        env = os.environ.copy()
        env.pop("PYTHONIOENCODING", None)
        env["LC_ALL"] = "C"
        env["PYTHONUTF8"] = "0"
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, "-X", "warn_default_encoding", "-c", CHILD_SCRIPT, str(root), str(self.lock)],
            capture_output=True,
            env=env,
        )
        detail = result.stderr.decode("utf-8", "replace")
        self.assertEqual(result.returncode, 0, detail)
        self.assertNotIn("EncodingWarning", detail)
        self.assertEqual(self.lock.read_text(encoding="utf-8"), PAYLOAD)


if __name__ == "__main__":
    unittest.main()
