# Resync error boundaries

An entry can disappear after enumeration. The scan can still keep later entries. A directory read that fails partway through has a different contract. The mirror must stop before it overwrites the tested destination.

These expectations come from reading the tests at `efce6007`. They describe fixtures and assertions, with no live installation, platform or account observations.

## Directory scans

See [`tests/test_error_reporting.py`](../tests/test_error_reporting.py), class `ErrorReportingTests`.

| Failure point | Test evidence | Interpretation and limits |
|---|---|---|
| Opening a directory | `test_scan_propagates_permission_error_instead_of_overwriting_unknown_content` patches `scandir` to raise `PermissionError`. The error propagates and the test log stays empty. | Use the exception as the diagnostic. An empty log does not imply an empty directory. |
| Reading a destination | `test_scan_error_reaches_mirror_without_overwriting_existing_pointer` injects the same error on the destination. The mirror raises and the existing pointer retains its text. | This checks one destination. It does not establish rollback of unrelated writes. |
| Looking up one listed entry | `test_scan_keeps_remaining_entries_when_one_disappears_mid_scan` makes the first entry's `stat` raise `FileNotFoundError`. Only the later file remains in the result. Its second tuple field is false. | Enumeration continues. This assertion covers the result, with no log assertion or mirror write check. |
| Reading the next directory entry | `test_partial_directory_iteration_aborts_before_overwriting_existing_file` yields one item, then raises `FileNotFoundError` from the iterator. Its context exits once. The mirror raises and the destination keeps its original text. | The exception comes from iteration itself. Treating a partial listing as complete would be unsafe. |
| Missing directory at the start | `test_scan_returns_empty_for_a_missing_directory` supplies an uncreated path and expects an empty mapping. | This fallback does not establish that interrupted iteration can return partial results. |

## Lock text and locale

In [`tests/test_lock_encoding.py`](../tests/test_lock_encoding.py), `LockEncodingTests.test_lock_round_trip_with_windows_cp1252_preferred_encoding` mocks the preferred encoding as `cp1252`. The helper `round_trip_through_lock_handle` requires a handle, reads back the Unicode payload and verifies UTF-8 text after close.

`test_lock_round_trip_without_utf8_locale_or_pythonioencoding` defines a child process with a C locale request, Python UTF-8 mode disabled and no explicit I/O encoding override. It requires exit code 0, no `EncodingWarning` in stderr and the original text on UTF-8 readback. Neither test measures the effective locale on every Windows installation.

## Installation timeout

In [`tests/test_timeouts.py`](../tests/test_timeouts.py), `TimeoutTests.test_install_passes_timeout_and_handles_timeout_expired` simulates Windows and replaces the process runner. The stub raises `TimeoutExpired`. The test checks the `POWERSHELL_TIMEOUT_S` argument, return code 1 and the words `timed out` on stdout.

The success control `test_install_success_passes_timeout` returns a synthetic success and checks the same timeout argument and return code 0. These doubles do not measure elapsed time, confirm a real installation or establish cleanup after a timeout.
