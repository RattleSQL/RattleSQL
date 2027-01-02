"""Opt-in single-row experiment for a private, disposable transfer.db on Linux.

Use only trusted, local files. Keep directory entries stable throughout the
call. The caller owns the directory and leaves any recovery to SQLite.
"""
import errno
import os
from pathlib import Path
import stat
import subprocess

WRITER = Path(os.getenv("RATTLESQL_TX", Path(__file__).resolve().parents[1] / ".local/transactions")).resolve()


class Refused(Exception):
    """No new journal or database writes by this attempt."""


class Busy(Refused):
    """SQLite or another process holds a conflicting lock."""


class Stale(Refused):
    """The database change counter no longer matches."""


class OutcomeUnknown(Exception):
    """Leave the pair intact. Check in SQLite before deciding what to do."""


def update(path, sql, *, expected_counter, experimental=False):
    """Commit one supported UPDATE. Return False if already set, True after sync.

    Take expected_counter from bytes 24..27 (big endian) of the closed
    snapshot on which the decision was made. Never open another descriptor
    just to read this value while holding SQLite locks in this process.
    """
    return _edit("update", path, sql, expected_counter, experimental)


def insert(path, sql, *, expected_counter, experimental=False):
    """Commit one indexed INSERT. A duplicate key is a refusal, including on retry."""
    return _edit("insert", path, sql, expected_counter, experimental)


def delete(path, sql, *, expected_counter, experimental=False):
    """Remove one indexed row from a small queue. Missing keys are refused, even on retry."""
    return _edit("delete", path, sql, expected_counter, experimental)


def _edit(operation, path, sql, expected_counter, experimental):
    if experimental is not True:
        raise Refused("requires experimental=True on a disposable file")
    path = Path(path)
    if path.name != "transfer.db":
        raise Refused("expected transfer.db")
    try:
        directory = path.parent.lstat()
    except OSError as exc:
        raise Refused("cannot inspect database directory") from exc
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid() or directory.st_mode & 0o077:
        raise Refused("use an owner-only private directory")
    if type(expected_counter) is not int or not 0 <= expected_counter < 2**32 - 1:
        raise Refused("invalid change counter")
    if type(sql) is not str or "\0" in sql:
        raise Refused("expected SQL text without NUL")
    try:
        statement = sql.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise Refused("expected valid UTF-8") from exc
    # Only the native child opens the database. Six stops precede the writes
    # and three follow them. A DELETE can clear a long chain, with at
    # most one write per page of the 16,384-page transaction image.
    try:
        result = subprocess.run([WRITER, "commit", operation, str(expected_counter), statement],
                                cwd=path.parent, input=b"+" * (16384 + 9), capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise OutcomeUnknown("writer timed out") from exc
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.ENOEXEC, errno.E2BIG, errno.EACCES):
            raise Refused("could not start the writer") from exc
        raise OutcomeUnknown("writer communication failed") from exc
    steps = result.stdout.splitlines()
    if result.returncode == 0:
        if operation == "update" and steps == [b"ready", b"unchanged"]:
            return False
        if steps[:2] == [b"ready", b"locked"] and steps[-3:] == [b"synced", b"commit", b"durable"]:
            return True
    if result.returncode == 1 and steps in ([], [b"ready"]) and result.stderr.startswith(b"transaction: "):
        reason = result.stderr.removeprefix(b"transaction: ").strip().decode("utf-8", "replace")
        if reason == "database busy":
            raise Busy(reason)
        if reason == "change counter changed":
            raise Stale(reason)
        raise Refused(reason)
    raise OutcomeUnknown("writer did not confirm the outcome")
