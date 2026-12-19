import contextlib
import io
import os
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

    def test_scan_propagates_permission_error_instead_of_overwriting_unknown_content(self):
        target = self.base / "denied-★-🤖"
        with mock.patch.object(resync.os, "scandir", side_effect=PermissionError(13, "denied")):
            with self.assertRaises(PermissionError):
                resync.scan(target)
        self.assertEqual(self.log_text(), "")

    def test_scan_keeps_remaining_entries_when_one_disappears_mid_scan(self):
        folder = self.base / "scan-race"
        folder.mkdir()
        keep = folder / "keep.txt"
        keep.write_text("keep", encoding="utf-8")

        class Entry:
            def __init__(self, name, path=None):
                self.name = name
                self.path = path

            def stat(self, follow_symlinks=False):
                if self.path is None:
                    raise FileNotFoundError(2, "removed")
                return os.stat(self.path, follow_symlinks=follow_symlinks)

        class Entries:
            def __enter__(self):
                return iter([Entry("gone.txt"), Entry("keep.txt", keep)])

            def __exit__(self, *args):
                return False

        with mock.patch.object(resync.os, "scandir", return_value=Entries()):
            result = resync.scan(folder)
        self.assertEqual(list(result), ["keep.txt"])
        self.assertFalse(result["keep.txt"][1])

    def test_scan_returns_empty_for_a_missing_directory(self):
        self.assertEqual(resync.scan(self.base / "not-created"), {})

    def test_partial_directory_iteration_aborts_before_overwriting_existing_file(self):
        source = self.base / "partial-source"
        dest = self.base / "partial-destination"
        source.mkdir()
        dest.mkdir()
        name = "local_one.json"
        (source / name).write_text("source", encoding="utf-8")
        (dest / name).write_text("destination", encoding="utf-8")
        real_scandir = resync.os.scandir
        closed = []

        class InterruptedListing:
            def __enter__(self):
                def entries():
                    yield object()  # An entry was returned before the read failed.
                    raise FileNotFoundError(2, "interrupted listing")
                return entries()

            def __exit__(self, *args):
                closed.append(True)

        def scandir_or_interrupt(path):
            if str(path) == resync.lp(dest):
                return InterruptedListing()
            return real_scandir(path)

        folders = {("source", "org"): source, ("dest", "org"): dest}
        with mock.patch.object(resync.os, "scandir", side_effect=scandir_or_interrupt):
            try:
                resync.mirror_sessions(resync.MAIN, folders, set(), resync.Writer(False))
            except FileNotFoundError:
                interrupted = True
            else:
                interrupted = False
        self.assertEqual(closed, [True])
        self.assertEqual((dest / name).read_text(encoding="utf-8"), "destination")
        self.assertTrue(interrupted)

    def test_mtime_propagates_permission_error_instead_of_treating_file_as_missing(self):
        target = self.base / "target.json"
        real_stat = resync.os.stat

        def stat_or_raise(path, *args, **kwargs):
            if str(path) in {str(target), resync.lp(target)}:
                raise PermissionError(13, "denied")
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(resync.os, "stat", side_effect=stat_or_raise):
            with self.assertRaises(PermissionError):
                resync.mtime(target)
        self.assertEqual(self.log_text(), "")

    def test_same_propagates_permission_error_instead_of_reporting_difference(self):
        src = self.base / "source.json"
        dst = self.base / "destination.json"
        real_open = open

        def open_or_raise(file, mode="r", *args, **kwargs):
            if mode == "rb" and str(file) in {
                str(src), resync.lp(src), str(dst), resync.lp(dst)
            }:
                raise PermissionError(13, "denied")
            return real_open(file, mode, *args, **kwargs)

        with mock.patch("builtins.open", open_or_raise):
            with self.assertRaises(PermissionError):
                resync.same(src, dst)
        self.assertEqual(self.log_text(), "")

    def test_scan_error_reaches_mirror_without_overwriting_existing_pointer(self):
        source = self.base / "scan-source"
        dest = self.base / "scan-dest"
        source.mkdir()
        dest.mkdir()
        (source / "local_one.json").write_text("source", encoding="utf-8")
        (dest / "local_one.json").write_text("dest", encoding="utf-8")
        real_scandir = resync.os.scandir

        def scandir_or_raise(path):
            if str(path) in {str(dest), resync.lp(dest)}:
                raise PermissionError(13, "denied")
            return real_scandir(path)

        folders = {("source", "org"): source, ("dest", "org"): dest}
        with mock.patch.object(resync.os, "scandir", side_effect=scandir_or_raise):
            with self.assertRaises(PermissionError):
                resync.mirror_sessions(resync.MAIN, folders, set(), resync.Writer(False))
        self.assertEqual((dest / "local_one.json").read_text(encoding="utf-8"), "dest")

    def test_mtime_error_reaches_mirror_without_overwriting_whole_file(self):
        source = self.base / "mtime-source"
        dest = self.base / "mtime-dest"
        source.mkdir()
        dest.mkdir()
        name = "scheduled-tasks.json"
        (source / name).write_text("source", encoding="utf-8")
        (dest / name).write_text("dest", encoding="utf-8")
        os.utime(dest / name, (1, 1))
        real_stat = resync.os.stat

        def stat_or_raise(path, *args, **kwargs):
            if str(path) in {str(dest / name), resync.lp(dest / name)}:
                raise PermissionError(13, "denied")
            return real_stat(path, *args, **kwargs)

        folders = {("source", "org"): source, ("dest", "org"): dest}
        with mock.patch.object(resync.os, "stat", side_effect=stat_or_raise):
            with self.assertRaises(PermissionError):
                resync.mirror_whole(name, folders, set(), resync.Writer(False))
        self.assertEqual((dest / name).read_text(encoding="utf-8"), "dest")

    def test_same_error_reaches_mirror_without_overwriting_changed_file(self):
        source = self.base / "same-source"
        dest = self.base / "same-dest"
        source.mkdir()
        dest.mkdir()
        name = "scheduled-tasks.json"
        (source / name).write_text("source", encoding="utf-8")
        (dest / name).write_text("dest", encoding="utf-8")
        os.utime(dest / name, (1, 1))
        real_open = open

        def open_or_raise(file, mode="r", *args, **kwargs):
            target = dest / name
            if mode == "rb" and str(file) in {str(target), resync.lp(target)}:
                raise PermissionError(13, "denied")
            return real_open(file, mode, *args, **kwargs)

        folders = {("source", "org"): source, ("dest", "org"): dest}
        with mock.patch("builtins.open", open_or_raise):
            with self.assertRaises(PermissionError):
                resync.mirror_whole(name, folders, set(), resync.Writer(False))
        self.assertEqual((dest / name).read_text(encoding="utf-8"), "dest")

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

    def test_cleanup_warning_is_retried_until_it_reaches_the_mirror_log(self):
        src = self.base / "source.json"
        dst = self.base / "destination.json"
        src.write_bytes(b"source")

        def failed_copy():
            with mock.patch.object(resync.shutil, "copy2", side_effect=RuntimeError("copy failed")), \
                 mock.patch.object(resync.os, "unlink", side_effect=PermissionError(13, "denied")):
                with self.assertRaisesRegex(RuntimeError, "copy failed"):
                    resync.Writer(False).copy(src, dst, "test copy")

        self.wlog.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            failed_copy()
        self.assertEqual(self.log_text(), "")
        self.wlog.rmdir()
        failed_copy()
        self.assertEqual(self.log_text().count("could not remove temporary file"), 1)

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
        expected_err = "PermissionError" if os.name == "nt" else "IsADirectoryError"
        self.assertIn(expected_err, text)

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

    def test_log_failure_with_closed_stderr_is_nonfatal(self):
        self.wlog.mkdir()
        closed = io.StringIO()
        closed.close()
        with mock.patch.object(sys, "stderr", closed):
            resync.log("watch test")


if __name__ == "__main__":
    unittest.main()
