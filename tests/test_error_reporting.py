import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import resync


class ErrorReportingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.wlog = self.base / "watch.log"
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(resync, "WLOG", self.wlog).start()
        for name in ("_REPORTED", "_LOG_FAILURES"):
            if hasattr(resync, name):
                getattr(resync, name).clear()

    def log_text(self):
        return self.wlog.read_text(encoding="utf-8") if self.wlog.is_file() else ""

    def test_scan_logs_permission_error_once_and_keeps_empty_fallback(self):
        target = self.base / "denied-★-🤖"
        with mock.patch.object(resync.os, "scandir", side_effect=PermissionError(13, "denied")):
            self.assertEqual(resync.scan(target), {})
            self.assertEqual(resync.scan(target), {})
        text = self.log_text()
        self.assertEqual(text.count("could not scan"), 1)
        self.assertIn(str(target), text)
        self.assertIn("PermissionError", text)

    def test_mtime_logs_permission_error_once_and_keeps_none_fallback(self):
        target = self.base / "target.json"
        real_stat = resync.os.stat

        def stat_or_raise(path, *args, **kwargs):
            if str(path) in {str(target), resync.lp(target)}:
                raise PermissionError(13, "denied")
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(resync.os, "stat", side_effect=stat_or_raise):
            self.assertIsNone(resync.mtime(target))
            self.assertIsNone(resync.mtime(target))
        text = self.log_text()
        self.assertEqual(text.count("could not stat"), 1)
        self.assertIn(str(target), text)
        self.assertIn("PermissionError", text)

    def test_same_logs_permission_error_once_and_keeps_false_fallback(self):
        src = self.base / "source.json"
        dst = self.base / "destination.json"
        real_open = open

        def open_or_raise(file, mode="r", *args, **kwargs):
            if mode == "rb" and Path(file) in {src, dst}:
                raise PermissionError(13, "denied")
            return real_open(file, mode, *args, **kwargs)

        with mock.patch("builtins.open", open_or_raise):
            self.assertFalse(resync.same(src, dst))
            self.assertFalse(resync.same(src, dst))
        text = self.log_text()
        self.assertEqual(text.count("could not compare"), 1)
        self.assertIn(str(src), text)
        self.assertIn(str(dst), text)
        self.assertIn("PermissionError", text)

    def test_copy_logs_temporary_cleanup_failure_and_reraises_original_error(self):
        src = self.base / "source.json"
        dst = self.base / "destination.json"
        src.write_bytes(b"source")
        with mock.patch.object(resync.shutil, "copy2", side_effect=RuntimeError("copy failed")), \
             mock.patch.object(resync.os, "unlink", side_effect=PermissionError(13, "denied")):
            with self.assertRaisesRegex(RuntimeError, "copy failed"):
                resync.Writer(False).copy(src, dst, "test copy")
            with self.assertRaisesRegex(RuntimeError, "copy failed"):
                resync.Writer(False).copy(src, dst, "test copy")
        text = self.log_text()
        self.assertEqual(text.count("could not remove temporary file"), 1)
        self.assertIn("failed copy", text)
        self.assertIn(str(dst), text)
        self.assertIn(".resync-", text)
        self.assertIn("PermissionError", text)

    def test_data_logs_temporary_cleanup_failure_and_reraises_original_error(self):
        dst = self.base / "spaces.json"
        with mock.patch.object(resync.os, "replace", side_effect=RuntimeError("replace failed")), \
             mock.patch.object(resync.os, "unlink", side_effect=PermissionError(13, "denied")):
            with self.assertRaisesRegex(RuntimeError, "replace failed"):
                resync.Writer(False).data(dst, {"spaces": []}, "test data")
            with self.assertRaisesRegex(RuntimeError, "replace failed"):
                resync.Writer(False).data(dst, {"spaces": []}, "test data")
        text = self.log_text()
        self.assertEqual(text.count("could not remove temporary file"), 1)
        self.assertIn("failed write", text)
        self.assertIn(str(dst), text)
        self.assertIn(".resync-", text)
        self.assertIn("PermissionError", text)

    def test_log_reports_log_write_failure_to_stderr_once(self):
        self.wlog.mkdir()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            resync.log("watch test")
            resync.log("watch test")
        text = err.getvalue()
        self.assertEqual(text.count("mirror log unavailable"), 1)
        self.assertIn("watch test", text)
        self.assertIn("IsADirectoryError", text)

    def test_expected_missing_files_keep_quiet_fallbacks(self):
        missing = self.base / "missing" / "file.json"
        self.assertEqual(resync.scan(missing.parent), {})
        self.assertIsNone(resync.mtime(missing))
        self.assertFalse(resync.same(missing, self.base / "other.json"))
        self.assertEqual(self.log_text(), "")

    def test_already_removed_temporary_files_need_no_cleanup_warning(self):
        src = self.base / "source.json"
        copy_dst = self.base / "copy.json"
        data_dst = self.base / "data.json"
        src.write_bytes(b"source")
        with mock.patch.object(resync.shutil, "copy2", side_effect=RuntimeError("copy failed")), \
             mock.patch.object(resync.os, "unlink", side_effect=FileNotFoundError(2, "already gone")):
            with self.assertRaisesRegex(RuntimeError, "copy failed"):
                resync.Writer(False).copy(src, copy_dst, "test copy")
        with mock.patch.object(resync.os, "replace", side_effect=RuntimeError("replace failed")), \
             mock.patch.object(resync.os, "unlink", side_effect=FileNotFoundError(2, "already gone")):
            with self.assertRaisesRegex(RuntimeError, "replace failed"):
                resync.Writer(False).data(data_dst, {"spaces": []}, "test data")
        self.assertEqual(self.log_text(), "")

    def test_log_failure_with_no_stderr_is_nonfatal(self):
        self.wlog.mkdir()
        with mock.patch.object(sys, "stderr", None):
            resync.log("watch test")


if __name__ == "__main__":
    unittest.main()
