# The last byte of a commit

SQLite writes changed pages to a write-ahead log (WAL). A frame with a
nonzero database size ends a transaction. A reader can see that transaction
only if the entire frame and the chain leading to it are valid.

Run `make wal-demo` on Linux. SQLite commits two transactions, starts a third
and spills dirty pages to the WAL. The test kills the writer while that
third transaction is open. It replays five versions of the log against
the same base file. With 4 KiB pages and SQLite 3.53.1 the results were

| WAL captured | Bytes | Database pages | Visible names |
| --- | ---: | ---: | --- |
| No frames | 0 | 4 | Io |
| Commit one | 24,752 | 6 | Titan, Europa |
| One byte short of commit two | 41,231 | 6 | Titan, Europa |
| Commit two | 41,232 | 4 | Rhea |
| Uncommitted pages after SIGKILL | 111,272 | 4 | Rhea |

The first commit grows the table with a large BLOB. The second removes
it and reclaims the overflow pages. Cutting just the last byte leaves the
BLOB and its index entry visible. The final 17 frames contain no commit.
Neither Callisto nor the pending row appears.

## What was compared

The [Rattle experiment](../transactions/src/wal.rt) takes a database and
its matching WAL as byte arrays. It checks the header and follows the
rolling [checksum](../third_party/turso/README.md) in the byte order
specified by the WAL magic. It stops at a partial frame, a new salt,
a zero page number or a checksum mismatch. Page offsets stay pending until
a commit. Later versions of a page replace earlier ones.

The [harness](../transactions/wal_capture.py) gives SQLite an independent
copy without a shared-memory index. It takes a backup, checks integrity,
then requests a TRUNCATE checkpoint. The resulting database must match
the Rattle image byte for byte. Both images still use WAL mode.

For a separate reader check the harness changes only the read and write
version bytes at offsets 18 and 19 on a disposable copy of the finished
image. It compares the rows, every BLOB byte, a covering query and the
physical index with SQLite’s backup. The CLI and drivers still reject WAL
mode and live sidecars. Use the [backup helper](cli.md#make-a-snapshot)
for a live database.

`make crash-verify` checks [eight page sizes](../transactions/test_wal.py)
from 512 to 65,536 bytes. It tests every complete frame boundary, both
torn commits, both checksum byte orders and damaged salts, checksums
and payloads. With SQLite 3.53.1 each original capture contained 27 frames.
The checked [frame bound](../transactions/src/wal.rt) accepts exactly
when a 24-byte frame header and one page fit in the remaining bytes.
The replay algorithm has differential tests. It has no proof of atomicity.

## Two readers, one file

Run `make wal-readers`. One SQLite process begins reading after the first
commit. Another starts after the second. A third asks SQLite to checkpoint
the log with a zero busy timeout.

| Checkpoint | Frames backfilled | Older reader | Newer reader | Result |
| --- | ---: | --- | --- | --- |
| PASSIVE | 6/10 | Titan, Europa | Rhea | OK |
| RESTART | 6/10 | Titan, Europa | Rhea | Busy |
| RESTART | 10/10 | Released | Rhea | Busy |
| RESTART | 10/10 | Released | Released | OK |

At 6/10 the database file still holds **Io**. Its bytes have not changed.
SQLite can advance the checkpoint past pages that a later transaction
replaced or removed. At 10/10, the newer reader still prevents log reuse.

After both readers let go, the next transaction writes **Dione** into
the first frame. Nine frames from the old log remain on disk. The writer
dies here. SQLite and RattleSQL both recover Dione. Removing the nine
frames with the old salt gives exactly the same checkpoint image.

The [test](../transactions/wal_readers.py) compares each live reader’s rows,
BLOBs and index keys with a backup rebuilt from that WAL prefix. It checks
Rattle’s replay against both backups and the final checkpoint. SQLite 3.46.1
and 3.53.1 gave these results at all eight page sizes. SQLite alone holds
the live locks. RattleSQL works from captured bytes.

## Limits

This is offline replay of a trusted pair captured from a disposable fixture.
The process accepts no paths and writes the image to stdout. The database,
WAL and resulting image are each limited to 64 MiB. A short or invalid
nonempty WAL header is an error. A checksum cannot establish that the base
file and WAL belong together. The experiment neither reads a live WAL
index nor coordinates checkpoint locks.
