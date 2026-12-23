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

## The row that came back

[Try](https://rattlesql.dev/wal.html) the last byte of the log. The first
transaction inserts Europa at rank 30. The second deletes it. Ask all
three readers the same question.

```sql
SELECT name FROM items WHERE rank = 30
```

| WAL bytes | SQLite 3.53.1 | Checked build | Broken build |
| ---: | --- | --- | --- |
| 41,231 | Europa | Europa | Europa |
| 41,232 | No rows | No rows | **Europa** |
| 41,233 | No rows | No rows | No rows |

With exactly 4,120 bytes left, a 24-byte header and a 4,096-byte page
fit. Change `page <= remaining - 24` to `page < remaining - 24` and
the reader ignores the complete frame. Appending one zero byte makes
the broken test pass again.

`make wal-counterexample` builds the checked reader, then requires
Rattle to reject the change at `wal_frame.exact`. Only then does it
compile the modified copy without proof checking. The [test](../transactions/wal_capture.py)
compares SQL results and whole checkpoint images. It checks the final
hex bytes and query results shown in the [replay](../site/wal.json).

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
The checked [frame bound](../wire/src/lib.rt) accepts exactly
when a 24-byte frame header and one page fit in the remaining bytes.
The replay algorithm has differential tests. It has no proof of atomicity.

## When a retry needs a new snapshot

Two editors change the same album. The first changes both the artist and
title. The second wants to change only the title. Can it keep the first
editor’s work?

Run `make wal-catalogue` on the pinned Chinook database or `make crash-verify`
for the [two-row test](../transactions/test_wal.py). Both use the same
[two-process fixture](../transactions/upgrade_cases.py) with a zero busy
timeout. SQLite owns the writes. RattleSQL reads closed backups.

1. The first writer has an open transaction. The second tries
   `BEGIN IMMEDIATE` and gets `SQLITE_BUSY`. It can still start a read.
2. The first writer commits. The second tries to update the album from
   its old view and gets `SQLITE_BUSY_SNAPSHOT`. Waiting won’t refresh
   that view. It must end its read transaction and read again.
3. In a fresh transaction the second writer tries the conditional update
   below with the old title. It succeeds as a statement but changes zero
   rows. The first writer’s title survives.
4. The second writer reads the current title, rolls back one trial edit,
   then commits the change on retry. We kill the first process while it still holds an
   older read transaction. SQLite reopens the database with its WAL.

```sql
UPDATE Album SET Title = 'Retry session'
WHERE AlbumId = 1 AND Title = 'Live session';
```

| Backup | Artist | Album |
| --- | --- | --- |
| Stale read after the first writer commits | AC/DC (live) | Live session |
| Trial edit rolled back | AC/DC (encore) | Encore session |
| Retry committed | AC/DC (encore) | Retry session |
| After restart | AC/DC (encore) | Retry session |

On SQLite 3.46.1 and 3.53.1 the checked CLI matched all 16 Chinook queries
on each backup. Offline RattleSQL replay matched SQLite’s final checkpoint
byte for byte. Python 3.11 and later expose the extended SQLite codes
checked here. The [SDK upgrade test](../bindings/README.md#stop-and-retry-a-query)
also compares the stale and rolled-back results against independent
commits. Only the album list and the album/artist join should change
when the retry commits.

### Kill the retry writer

What if “Retry session” is already in the WAL when the writer dies?
`make wal-catalogue` runs the same edit twice on disposable Chinook copies.
A 24-page BLOB forces the title into the log before commit. The test
checks for the title bytes and requires every appended frame to lack
a commit marker at that stop.

| SIGKILL timing | First reader | New SQLite reader | SQLite after restart |
| --- | --- | --- | --- |
| Before COMMIT | For Those About To Rock We Salute You | Encore session | Encore session |
| After COMMIT returns | For Those About To Rock We Salute You | Retry session | Retry session |

The first process holds a read transaction that predates both edits.
After the retry writer dies, that process confirms its original view
before a fresh reader takes a backup. We then kill the first process,
reopen the pair in SQLite and take another backup. The title and BLOB
must appear together or both stay absent.

On SQLite 3.46.1 and 3.53.1 the checked CLI matched all 16 queries on
each of these four backups. Both offline checkpoints matched SQLite
byte for byte. The Python and Node upgrade tests compare each backup
with the corresponding rollback or commit above. This experiment
covers process death. It does not simulate power loss.

### Can another writer take over?

Yes, even while the original reader holds its snapshot. On separate
Chinook copies, we killed the retry writer at each stop above. A fresh
SQLite connection acquired `BEGIN IMMEDIATE` with a zero busy timeout.
It tried both possible titles in a conditional update. The wrong title
matched zero rows. The surviving title matched one.

| Retry writer killed | Title found | New title after commit and restart |
| --- | --- | --- |
| Before COMMIT | Encore session | Encore remaster |
| After COMMIT returns | Retry session | Retry remaster |

In both runs, the first reader still saw the original album.
`PRAGMA wal_checkpoint(TRUNCATE)` reported busy and copied zero frames.
The new writer could commit while SQLite still needed the old pages
for that reader.

Run `make wal-catalogue`. On SQLite 3.46.1 and 3.53.1 the checked CLI
matched all 16 queries on each of four backups, one before and one
after restart for each stop. Both offline checkpoints matched SQLite
byte for byte. Only the album list and album/artist join changed from
the corresponding run without a takeover. The public SDK reads the
closed backups. SQLite handles every write.

### One new frame, 60 old ones

After takeover, the oldest reader still sees the original album.
A RESTART checkpoint reports busy and copies zero frames. End that
read transaction and the same checkpoint succeeds. SQLite copies the
committed pages into the database and keeps the log file for reuse.

The next edit appends “ II” to the album title. SQLite writes one new
frame at the start of the log. The remaining frames belong to the old
log generation. We kill the process after this commit and reopen the
files with SQLite. A separate control copy stops one byte before the
end of the new frame.

| Earlier retry writer killed | New frames | Old frames ignored | After restart | One byte short |
| --- | ---: | ---: | --- | --- |
| Before commit | 1 | 55 | Encore remaster II | Encore remaster |
| After commit | 1 | 60 | Retry remaster II | Retry remaster |

Run `make wal-catalogue`. On the pinned Chinook database, SQLite 3.46.1
and 3.53.1 gave the same results. The checked CLI matched all 16 queries
on each of eight backups covering checkpoint, edit, restart and short
copy for each row. Offline replay matched SQLite’s checkpoint bytes.
Removing the old frames left the replay unchanged. Cutting into the
new commit restored the previous checkpoint.

### Two commits on the same page

Keep a reader open on “Retry remaster II”. Change the title to
“Retry remaster III” and commit. Both versions now occupy the first
two frames of the reused log. The next 59 frames are left over from
the previous generation.

| Who reads the album? | Title |
| --- | --- |
| Reader that started before the edit | Retry remaster II |
| New reader | Retry remaster III |
| SQLite after we kill the writer and reopen | Retry remaster III |
| SQLite on a copy cut one byte before the second commit ends | Retry remaster II |

The short copy still contains the first commit. Offline replay matched
SQLite’s checkpoint byte for byte on both copies. Killing the earlier
retry writer before commit gave the same sequence with “Encore remaster”
and 54 stale frames. The CLI matched SQLite on 16 queries for each of
these eight additional backups.

### One frame checkpointed, zero bytes changed

Both album edits target the same page. A PASSIVE checkpoint lets an
active reader keep its snapshot. SQLite can advance past the first
frame, but the newest version of that page is in the second frame,
beyond the reader’s snapshot. SQLite leaves the page alone.

| Reader | Frames checkpointed | Title in database file alone | SQLite after restart with WAL |
| --- | ---: | --- | --- |
| Holding II | 1 of 2 | Retry remaster | Retry remaster III |
| Released | 2 of 2 | Retry remaster III | Retry remaster III |

Run `make wal-catalogue`. In separate runs we killed the SQLite process
after each checkpoint. At 1/2 the entire database still matched the file
from before both edits. At 2/2 it matched offline replay. The WAL stayed
byte-for-byte identical at both stops. SQLite 3.46.1 and 3.53.1 agreed
on Chinook, including the same test with “Encore remaster”.

The CLI reads closed backups. Copying the database alone at 1/2 would
lose **both** edits.

### Same checkpoint count, different file

Change the artist to “AC/DC (studio)” first, then change the album
title. The two edits now land on different pages. At the same 1/2
checkpoint, SQLite copies the artist page into the database. The
album edit still lives only in the log.

| Two commits | Database alone at 1/2 | Restart with WAL at 1/2 | Database alone at 2/2 |
| --- | --- | --- | --- |
| Album, then same album | Neither edit | Both edits | Both edits |
| Artist, then album | Artist only | Both edits | Both edits |

`make wal-catalogue` checks the page numbers in the log and compares
the entire file with offline replay at both stops. SQLite 3.46.1 and
3.53.1 agreed on both layouts. The checked CLI matched all 16 queries
on each of the eight additional Chinook backups.

### One byte decides which title survives

After the 1/2 checkpoint, we killed the SQLite worker and copied the
database and log without the shared-memory index. We changed only the
copies. Here’s what SQLite recovered after the earlier retry committed.

| End of second frame | Album edited twice | Artist edited first |
| --- | --- | --- |
| Last byte missing | Retry remaster II | Retry remaster |
| Complete, old frames removed | Retry remaster III | Retry remaster III |
| Last bit flipped, old frames retained | Retry remaster II | Retry remaster |

The first edit survived every time. In the first column of titles,
SQLite needed the log to recover it. In the second, the artist name
“AC/DC (studio)” was already in the database. A full-length frame
with a bad checksum lost the second edit just like a short frame.

Run `make wal-catalogue`. SQLite 3.46.1 and 3.53.1 agreed across both
retry timings. Offline replay matched all 12 checkpoint files byte
for byte. The checked CLI matched 16 queries per recovered backup.
These copies simulate damaged logs. The experiment tests recovery
from those bytes, without assuming how a disk fails.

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

## Kill the checkpointer

The first page says **six pages**. The file on disk only has **four**.
The writer has committed, and SQLite has just copied page one out of
the WAL. Kill the process here. Can another reader recover the BLOB?

`make wal-checkpoint` repeats that experiment after every database
page write and file resize. It uses Linux x86-64, system SQLite 3.46.1
for the checkpoint and SQLite 3.53.1 for the original transaction and
independent recovery. Each run starts with a fresh copy.

| Operation | Stops per page size | Header and length disagree | Identical recoveries across eight sizes |
| --- | ---: | ---: | ---: |
| Grow from four to six pages | 7 | 5 | 56/56 |
| Shrink from six to four pages | 5 | 4 | 40/40 |

The [worker](../transactions/wal_checkpoint.py) uses SQLite’s unix VFS
[system call hooks](https://sqlite.org/c3ref/vfs.html) to pause after
each completed write or truncate on the database inode. A clean run sets
the expected offsets, lengths and result. The parent kills a new worker
at each stop. It checks every byte of the interrupted file and verifies
that the WAL is intact before letting either engine recover a copy.

In **72 of 96** captures, trusting the length alone would reject the
file. RattleSQL accepts the mismatch only if a checksum-valid commit
has the advertised size and exactly the same first page. An incomplete
commit or a one-byte change in the stored page fails that check.
Both engines recovered the same rows and BLOBs. Every recovered image
matched the uninterrupted checkpoint byte for byte.

Use `make crash-verify` for the checked 4 KiB cases. To repeat the full
run with those executables, follow it with

```sh
RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions make wal-checkpoint
```

A process kill leaves the kernel’s page cache intact. These runs do
not simulate lost writes on power failure or a torn database sector.

## Limits

This is offline replay of a trusted pair captured from a disposable fixture.
The process accepts no paths and writes the image to stdout. The database,
WAL and resulting image are each limited to 64 MiB. A short or invalid
nonempty WAL header is an error. A checksum cannot establish that the base
file and WAL belong together. The experiment neither reads a live WAL
index nor coordinates checkpoint locks.
