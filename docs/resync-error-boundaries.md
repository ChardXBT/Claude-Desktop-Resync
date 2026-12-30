# Resync error boundaries

This note is an offline reading of three test modules at commit `efce6007b74e74890fead746a0710fd0de7a8548`:

- `tests/test_error_reporting.py`
- `tests/test_lock_encoding.py`
- `tests/test_timeouts.py`

Source symbols named by those tests were opened in `resync.py` only to cite the helpers the tests call. Claims below stay inside those tests and those symbols.

**Derived** means the expectation is taken from the test body and the cited source. **Observed** means this host ran that test with `python3 -m unittest` and recorded the result. A test that errored or could not run is not treated as passed.

Host for the observed run: Linux, `os.name == "posix"`, Python 3.12.3. `pytest` is not installed here; the modules are `unittest` cases.

## How the four cases differ

| Case | What the tests inject or observe | Preservation | Continuation or failure | Diagnostic evidence the tests assert |
|---|---|---|---|---|
| Permission denial | `PermissionError` from a patched `os.scandir`, `os.stat`, or `open` | Mirror tests keep the destination file text | The helper or mirror raises; the pass does not treat the path as missing or empty | The raised `PermissionError`. Several tests also assert the watch log stays empty |
| Disappearance during enumeration | A fake directory entry whose `stat` raises `FileNotFoundError`, or a listing iterator that raises `FileNotFoundError` after one yield | A later real file stays in the scan result; a destination pointer keeps its original text when listing is interrupted | One missing entry is skipped and later names are kept. An interrupted listing raises and the mirror does not finish | Scan result keys, destination file text, listing context exit, and whether `FileNotFoundError` left `mirror_sessions` |
| Non-UTF-8 preferred locale | Mocked `locale.getpreferredencoding` returning `cp1252`, or a child process with `LC_ALL=C` and `PYTHONUTF8=0` | Lock-file text round-trips as the Unicode payload, then reads back as UTF-8 | The lock handle is acquired; the child exits 0 | Equality of the payload, child return code, absence of `EncodingWarning` in child stderr |
| Timed-out installation stub | `subprocess.run` replaced with a stub that raises `subprocess.TimeoutExpired` | The install timeout test does not assert shortcut or watcher state | `resync.install` is expected to return `1` | Captured timeout argument, return code, and `"timed out"` in stdout |

The first two rows are the scan distinction: a lost directory **entry** can be dropped while the rest of the listing is kept; an unreadable or interrupted **scan** is not treated as an empty folder.

## Permission denial

The helper-level and mirror-level permission cases below use test doubles. None of them creates a real access-denied directory on disk.

### Helper-level doubles

`tests/test_error_reporting.py` `ErrorReportingTests.test_scan_propagates_permission_error_instead_of_overwriting_unknown_content` patches `resync.os.scandir` with `PermissionError(13, "denied")` and calls `resync.scan` on `denied-★-🤖`. Derived assertions: `PermissionError` is raised, and the patched watch log stays empty. The path is never created. The test name mentions overwrite, but this method only calls `scan`; it does not write a destination file.

`ErrorReportingTests.test_mtime_propagates_permission_error_instead_of_treating_file_as_missing` patches `resync.os.stat` so the target path, or `resync.lp(target)`, raises `PermissionError`. Derived assertions: `resync.mtime` raises `PermissionError`, and the watch log stays empty. The target file is never created, so this is a mocked denial rather than a real missing-file read.

`ErrorReportingTests.test_same_propagates_permission_error_instead_of_reporting_difference` patches `builtins.open` so a binary read of the source or destination path raises `PermissionError`. Derived assertions: `resync.same` raises `PermissionError`, and the watch log stays empty. Neither file is created first.

Cited helpers: `resync.scan` (`resync.py`), `resync.mtime`, `resync.same`, `resync.lp`. `scan` catches only `FileNotFoundError` around `os.scandir(lp(d))`. `mtime` and `same` likewise catch only `FileNotFoundError`. A `PermissionError` therefore leaves those helpers as an exception.

Observed: all three tests passed on this Linux host.

### Mirror-level doubles that check preservation

`ErrorReportingTests.test_scan_error_reaches_mirror_without_overwriting_existing_pointer` writes real fixture files `local_one.json` under `scan-source` and `scan-dest`. It patches `resync.os.scandir` so the destination path raises `PermissionError`, then calls `resync.mirror_sessions(resync.MAIN, folders, set(), resync.Writer(False))`. Derived assertions: `PermissionError` is raised, and the destination pointer still contains `"dest"`.

`ErrorReportingTests.test_mtime_error_reaches_mirror_without_overwriting_whole_file` writes `scheduled-tasks.json` in source and destination folders, sets the destination mtime to `(1, 1)`, and patches `os.stat` so the destination file raises `PermissionError`. Derived assertions: `resync.mirror_whole` raises `PermissionError`, and the destination file still contains `"dest"`.

`ErrorReportingTests.test_same_error_reaches_mirror_without_overwriting_changed_file` uses the same whole-file fixture and patches binary `open` of the destination file to raise `PermissionError`. Derived assertions: `mirror_whole` raises `PermissionError`, and the destination file still contains `"dest"`.

Observed: all three tests passed on this Linux host.

These mirror tests check one destination file after the exception. They do not assert rollback of other writes, and they do not assert watch-log text.

### Quiet missing-file contrast

`ErrorReportingTests.test_expected_missing_files_keep_quiet_fallbacks` uses a real absent path. Derived assertions: `scan` of the missing parent returns `{}`, `mtime` returns `None`, `same` returns `False`, and the watch log stays empty. That is a real filesystem observation of absence, not a permission double.

`ErrorReportingTests.test_scan_returns_empty_for_a_missing_directory` likewise calls `scan` on an uncreated path and expects `{}`.

Observed: both tests passed on this Linux host.

### Related permission doubles during cleanup

These tests are in the same error-reporting module. They are cleanup denials, not directory-scan denials.

`ErrorReportingTests.test_copy_logs_temporary_cleanup_failure_and_reraises_original_error` patches `resync.shutil.copy2` to raise `RuntimeError("copy failed")` and `resync.os.unlink` to raise `PermissionError`. `resync.Writer(False).copy` is called twice. Derived assertions: each call re-raises `RuntimeError` matching `"copy failed"`; the watch log contains `"could not remove temporary file"` once; the log also contains `"failed copy"`, the destination path, `".resync-"`, and `"PermissionError"`.

`ErrorReportingTests.test_data_logs_temporary_cleanup_failure_and_reraises_original_error` does the same for `Writer.data`, with `os.replace` raising `RuntimeError("replace failed")`. Derived assertions match the copy test, except the log contains `"failed write"`.

`ErrorReportingTests.test_cleanup_warning_is_retried_until_it_reaches_the_mirror_log` first makes the watch-log path a directory, runs the failing copy under redirected stderr, then removes that directory and runs the failing copy again. Derived assertions: the first attempt leaves the log text empty; the second writes `"could not remove temporary file"` once.

`ErrorReportingTests.test_already_removed_temporary_files_need_no_cleanup_warning` patches cleanup `unlink` to raise `FileNotFoundError`. Derived assertions: the original copy or write error is still raised, and the watch log stays empty.

Cited helpers: `Writer.copy`, `Writer.data`, `log_warning_once`. Cleanup `FileNotFoundError` is ignored. Other cleanup `OSError`s are passed to `log_warning_once`, and the original exception is re-raised.

Observed: all four tests passed on this Linux host.

### Real log-write observation

`ErrorReportingTests.test_log_reports_log_write_failure_to_stderr_once` makes `WLOG` a directory, then calls `resync.log("watch test")` twice with stderr redirected. This is a real platform write against a directory path. Derived assertions: stderr contains `"mirror log unavailable"` once and `"watch test"`; the expected error name is `"PermissionError"` when `os.name == "nt"`, otherwise `"IsADirectoryError"`.

`ErrorReportingTests.test_log_failure_with_no_stderr_is_nonfatal` and `test_log_failure_with_closed_stderr_is_nonfatal` use the same directory-as-log fixture and require `log` to return without raising when stderr is `None` or closed. Those tests assert no diagnostic text.

Observed: all three tests passed on this Linux host. The stderr assertion therefore observed `"IsADirectoryError"`.

## Disappearance during enumeration

### One listed entry disappears

`ErrorReportingTests.test_scan_keeps_remaining_entries_when_one_disappears_mid_scan` creates a real folder `scan-race` with `keep.txt`. It replaces `os.scandir` with a double whose iterator yields a fake `gone.txt` entry and then a fake `keep.txt` entry. The gone entry has `path=None`, so its `stat` raises `FileNotFoundError(2, "removed")`. The keep entry stats the real file.

Derived assertions: `list(result) == ["keep.txt"]`, and `result["keep.txt"][1]` is false, meaning the kept name is recorded as a file. The test does not assert watch-log text and does not call a mirror writer.

Cited helper: `resync.scan`. After `os.scandir` succeeds, `scan` materializes `list(it)`, then calls `e.stat(follow_symlinks=False)` per entry. A `FileNotFoundError` from that `stat` continues to the next entry.

This is a test double for a vanished entry. It is not a race against a real concurrent delete.

Observed: this test passed on this Linux host.

### Listing itself is interrupted

`ErrorReportingTests.test_partial_directory_iteration_aborts_before_overwriting_existing_file` writes real fixture files `local_one.json` with text `"source"` and `"destination"`. For the destination path `resync.lp(dest)`, `os.scandir` returns `InterruptedListing`, whose iterator yields one bare `object()` and then raises `FileNotFoundError(2, "interrupted listing")`. Other paths use the real `scandir`.

Derived assertions: the listing context manager exits once (`closed == [True]`); the destination file still contains `"destination"`; `FileNotFoundError` left `mirror_sessions` (`interrupted` is true).

Cited helper: `resync.scan`. `FileNotFoundError` is caught only around the `os.scandir(...)` call. Iteration happens later in `with directory as it: entries = list(it)`. An exception there is not converted into `{}`. `mirror_sessions` builds `listing = {p: scan(d) for p, d in folders.items()}` before any copy, so a raise during destination listing leaves the existing pointer unwritten by that call.

This double raises during iteration. It does not observe a real directory that vanished mid-read. The yielded `object()` is never passed to `stat`; `list(it)` raises on the next iterator step, before the per-entry loop.

Observed: this test passed on this Linux host.

### Missing directory at open

`ErrorReportingTests.test_scan_returns_empty_for_a_missing_directory` is the open-time absence case: `os.scandir` raises `FileNotFoundError`, and `scan` returns `{}`. That empty mapping is the quiet fallback for a folder that is not there yet. It is a different outcome from an interrupted listing, which the partial-iteration test expects to raise.

Observed: this test passed on this Linux host.

## Non-UTF-8 preferred locale

`tests/test_lock_encoding.py` uses payload `★ ™ café 🤖`. Both tests call `resync.take_lock`, which opens the lock path with `encoding="utf-8"`.

### Mocked preferred encoding

`LockEncodingTests.test_lock_round_trip_with_windows_cp1252_preferred_encoding` patches `locale.getpreferredencoding` to return `"cp1252"`, then runs helper `round_trip_through_lock_handle`. Derived assertions: `take_lock` returns a handle; writing, flushing, seeking, and reading the handle returns the payload; after close, `lock.read_text(encoding="utf-8")` equals the payload.

This is a test double for the preferred-encoding lookup. The test does not assert that `take_lock` called `locale.getpreferredencoding`. Because `take_lock` passes `encoding="utf-8"` to `open`, the mock may never be consulted. The test also does not change `os.name`, so this Linux run still used the POSIX lock path in `take_lock`.

Observed: this test passed on this Linux host.

### Child process with a C locale request

`LockEncodingTests.test_lock_round_trip_without_utf8_locale_or_pythonioencoding` copies the environment, removes `PYTHONIOENCODING`, sets `LC_ALL=C` and `PYTHONUTF8=0`, and runs a child `sys.executable` with `-X warn_default_encoding` and `CHILD_SCRIPT`. The child imports `resync`, takes the lock, writes the same Unicode payload, reads it back from the handle, and closes it.

Derived assertions: child return code `0` (stderr is included in the failure message if not); child stderr decoded as UTF-8 with replacement does not contain `"EncodingWarning"`; the lock file read as UTF-8 equals the payload.

This child process is a real subprocess observation of `take_lock` under those environment variables. The test does not assert the child's `locale.getpreferredencoding()` value, does not assert Windows `cp1252`, and does not run on a Windows host in this observation.

Observed: this test passed on this Linux host.

## Timed-out installation stub

`tests/test_timeouts.py` patches `resync.STARTUP` to a temporary `Claude Resync.lnk` path. Timeout tests replace `resync.subprocess.run`. They do not start a real PowerShell process and do not measure elapsed time.

`POWERSHELL_TIMEOUT_S` in `resync.py` is `30`.

### Install timeout

`TimeoutTests.test_install_passes_timeout_and_handles_timeout_expired` patches `resync.os.name` to `"nt"` and replaces `subprocess.run` with `fake_run`, which records `kwargs.get("timeout")` and raises `subprocess.TimeoutExpired`. Derived assertions: captured timeout equals `resync.POWERSHELL_TIMEOUT_S`; `resync.install(None)` returns `1`; stdout contains `"timed out"`.

Cited helper: `resync.install`. After the Windows guard, `install` calls `subprocess.run(..., timeout=POWERSHELL_TIMEOUT_S)`. `TimeoutExpired` is caught, a timeout line is printed, and the function returns `1`. The test asserts the substring `"timed out"`, not the full printed sentence. The test does not assert whether the temporary shortcut exists after the timeout, and it does not assert watcher start.

The success control `TimeoutTests.test_install_success_passes_timeout` uses the same Windows and `subprocess.run` doubles, writes `b"shortcut"` to the temporary startup path, returns `CompletedProcess` with code `0`, and patches `watch_running` to `True`. Derived assertions: the same timeout argument is passed; return code is `0`; stdout contains `"installed"`.

These are installation stubs. They are not a real Windows installation.

Observed: both install tests **errored** on this Linux host and did not reach their assertions. Patching `resync.os.name` to `"nt"` made `Path(__file__).resolve()` raise `NotImplementedError: cannot instantiate 'WindowsPath' on your system`. Those two tests are Windows-path dependent here. They are not counted as passed.

### Uninstall timeout, same module

The issue comparison names the installation stub. The same timeout module also covers uninstall.

`TimeoutTests.test_uninstall_passes_timeout_and_handles_timeout_expired` writes `b"shortcut"` to the temporary startup path, patches `watch_running` to `True`, and makes `subprocess.run` raise `TimeoutExpired`. Derived assertions: captured timeout equals `POWERSHELL_TIMEOUT_S`; return code is `1`; the startup path no longer exists; stdout contains `"Timed out"` and `"still running"`.

Cited helper: `resync.uninstall`. It unlinks `STARTUP` when that path exists, then runs the PowerShell stop command with the same timeout. On `TimeoutExpired` it prints a timeout line, then still prints whether the mirror is running, and returns `1` because `timed_out` is true. The shortcut removal asserted by the test happens before the timed-out process stub.

`TimeoutTests.test_uninstall_success_passes_timeout` returns a successful `CompletedProcess`, patches `watch_running` to `False`, and asserts timeout argument, return code `0`, and `"stopped"` in stdout.

Observed: both uninstall tests passed on this Linux host. Uninstall does not patch `os.name`.

## Gaps

- Permission denial in these modules is injected. No test creates a real unreadable directory or file and then scans it.
- `test_scan_propagates_permission_error_instead_of_overwriting_unknown_content` never writes, so its overwrite wording is only fully checked by the later mirror tests.
- The vanished-entry test uses fake `DirEntry` objects. It does not delete a real file between listing and `stat`.
- The interrupted-listing test raises from a fake iterator after yielding a non-entry object. It does not observe a real directory that disappeared during `scandir` iteration.
- Mirror preservation checks cover one destination file per test. They do not assert that earlier folders in the same pass were left untouched.
- The `cp1252` test mocks `locale.getpreferredencoding` and does not prove that `take_lock` reads that value.
- The C-locale child test does not assert the child's preferred encoding, and this host is Linux rather than Windows.
- Install timeout tests could not complete on this Linux host, so their derived assertions were not observed here.
- Install timeout tests do not assert leftover shortcut state or that the watcher was left unstarted.
- Uninstall timeout is covered; a real PowerShell timeout is not.
- `tests/test_prepare_switch.py` is outside the three modules named for this note.

## Observed counts on this host

Before this file was added, at `efce6007b74e74890fead746a0710fd0de7a8548`, the suite was run with the standard-library `unittest` discovery used by these modules:

| Module | Tests | Passed | Failed | Errors | Skipped |
|---|---:|---:|---:|---:|---:|
| `tests/test_error_reporting.py` | 17 | 17 | 0 | 0 | 0 |
| `tests/test_lock_encoding.py` | 2 | 2 | 0 | 0 | 0 |
| `tests/test_timeouts.py` | 4 | 2 | 0 | 2 | 0 |
| `tests/test_prepare_switch.py` (full suite only; not used as evidence above) | 16 | 16 | 0 | 0 | 0 |
| Full suite | 39 | 37 | 0 | 2 | 0 |

The two errors were `TimeoutTests.test_install_passes_timeout_and_handles_timeout_expired` and `TimeoutTests.test_install_success_passes_timeout`. `PrepareTests.test_target_link_is_refused` ran and passed here; it skips only when directory symlink creation raises `OSError`.

After this documentation file was added, the same discovery run still reported 39 tests, 37 passed, 0 failed, 2 errors, and 0 skipped. The two errors were the same install tests.
