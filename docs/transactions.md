# Killing a writer during a transfer

Move 40 credits from Titan to Europa. The old balances are 70 and 30. The
new ones are 30 and 70. The total must stay 100. A valid B-tree can still
contain the wrong total, so check both balances as well as `integrity_check`.

Run `make crash-demo` on [Linux](../CONTRIBUTING.md#development-loop).
Each row starts a new Rattle process. Python sends SIGKILL, waits for its
exit and opens the original with SQLite. Here are four of the 12 stops
with SQLite 3.53.1. The first number is Titan’s balance.

| Kill after | Journal | Database alone | SQLite reopens |
| --- | --- | --- | --- |
| Debit | Hot | 30 + 30 = 60 | 70 + 30 = 100 |
| Credit | Hot | 30 + 70 = 100 | 70 + 30 = 100 |
| Database sync | Hot | 30 + 70 = 100 | 70 + 30 = 100 |
| Journal deletion | Gone | 30 + 70 = 100 | 30 + 70 = 100 |

[Compare](https://rattlesql.dev/?cut=synced#crash) the synced file with
[SQLite’s result](https://rattlesql.dev/?cut=synced&view=sqlite#crash).
Changing the step also updates the URL so you can share a specific outcome.

For one stop, run `python3 transactions/crash.py --cut debit --json` after the build.
The [harness](../transactions/crash.py) checks the complete results, including the
BLOBs. A disabled journal may remain after SQLite opens the file. The CLI
rejects any sidecar, so in that case we check the identical standalone copy.
Use `make crash-test` for the contention and failure tests, or `make crash-verify`
to run them with checked executables. The ordering is tested empirically.
The experiment does not establish a proof of transaction atomicity.

## Replay offline

Run `make crash-replay` on [Linux](../CONTRIBUTING.md#development-loop). It kills the checked
Rattle writer at 12 stops, SQLite at five, then interrupts a rollback after both engines have
written to the same file. It also captures four stages of a [queue rollback](#interrupted-queue-recovery).
Each capture preserves the database and any surviving journal before the next restart.

Copy `.local/dist/rattlesql-crashes.zip` to another machine with Python 3 and its standard
`sqlite3` module. Run the archive directly from a terminal.

```sh
python3 rattlesql-crashes.zip
```

Your SQLite opens two temporary copies of each case. One has just the database.
The other includes any surviving journal. Compare the rows for **Database synced** and
**Journal deleted**. The file alone shows 30 and 70 in both cases. Only the second
transfer survives a restart.

The [replay](../transactions/replay.py) checks both balances, runs `integrity_check` and compares
the recovered file’s SHA-256 with the result from RattleSQL. It accepts no database paths
and runs no writer processes. The ZIP contains Python code, so only run a trusted copy.
Inspect `capture.json` inside for the SQLite versions used during capture and the expected results.
The [tests](../transactions/test_replay.py) remove the debit journal to expose a wrong total,
then change just the database's `user_version` to catch a mismatch with correct balances.

## Scope and evidence

The writer runs only in disposable directories. It accepts the transfer
fixture, [fresh SQL scripts](#one-query-two-answers) and
[indexed batches](#indexed-batches). Fresh scripts can name the table, columns and index.
Only the original `items` layout can be reused for batch edits. Restart needs the
known input or an [edit receipt](#restart-without-the-original-rows).
The [single-row experiment](#moving-an-indexed-key) instead opens a file
SQLite created and relies on SQLite for recovery. The released CLI and bindings remain read-only.

| Question | Check |
| --- | --- |
| What if a WAL commit loses one byte? | [Offline replay](wal.md) |
| Can each engine undo the other’s writes? | [Kill SQLite](#kill-sqlite-instead) and [interrupt recovery](#a-second-crash-during-recovery) |
| Can we edit a file that SQLite made? | [Changing the length of a note](#changing-a-file-that-sqlite-made) |
| Do old and new transactions mix? | [51,200 restarts](#100-seeds) and [alternating commits](#taking-turns-with-sqlite) |
| Does an error mean rollback? | [2,656 syscall failures](#failed-system-calls) and [the lost reply](#the-lost-reply) |
| Can a valid file lose data? | [Missing page](#the-missing-page) and [short writes](#short-writes) |
| What does the proof assume? | [Byte model](#what-the-checker-establishes) and [33,266 simulated power cuts](#power-loss-model) |
| Is the order of writes and syncs right? | [Proof for any commit](#any-commit-any-power-cut) |

The [full check](https://github.com/RattleSQL/RattleSQL/actions/runs/50586103209)
ran the proof checks, both counterexamples, crash suite, fault injections
and power model on Linux. The 100-seed workloads were separate local runs.

## Experiment contract

Use a private temporary directory on a local Linux filesystem. Start from
a [fresh image](../writer/src/lib.rt) with 4 KiB pages. The schema is on
page 1 and the accounts root is on page 2. A 2,100-byte BLOB in each record
puts Titan on page 3 and Europa on page 4. Two separate page writes make
the half-finished transfer observable.

The target is SQLite's [DELETE journal](https://sqlite.org/atomiccommit.html)
with a single writer. Hold an exclusive POSIX byte-range lock over SQLite's
pending, reserved and shared bytes before reading the starting image. Fail
busy immediately on contention. Keep one database descriptor open until
commit or rollback. Closing any descriptor for the same inode in that
process can release all its POSIX locks.

1. Create the journal exclusively next to the database. Write a sector
   with the first magic byte zeroed, then the old copies of pages 1, 3 and 4. Sync it.
2. Publish the [header](https://sqlite.org/fileformat2.html#the_rollback_journal)
   by writing the missing byte. Sync the journal and directory before touching
   the database. A hot journal must contain every required old page.
3. Advance the change counter on page 1, then write the debit and credit
   separately. Sync the database. The transfer is still reversible here.
4. Unlink the journal to commit. Sync the containing directory before
   acknowledging success. A failure after unlink leaves the outcome uncertain
   to the caller. Blindly retrying a transfer could pay twice.

Rollback restores the original pages under the exclusive lock, syncs the
database and only then removes the journal. An interruption during recovery
must permit another attempt. SQLite must be able to perform recovery itself.

## What the experiment can show

Kill the child only after it reports a completed operation and blocks on a
pipe. Read a standalone copy without its journal to see the intermediate
bytes. Reopen the original with SQLite, then read the closed result using
RattleSQL. Compare the rows, file size, integrity and sidecars.

A process kill leaves the kernel's cache alive. Power loss also depends on
ordered, honest syncs, atomic directory operations and storage that does
not damage unrelated sectors. Test those assumptions separately. Neither
the CLI nor the bindings should open a live database or attempt recovery.

## A second crash during recovery

The [Rattle recovery routine](../transactions/src/recovery.rt) and SQLite get
separate copies of the crashed database and its journal. At all 12 stops
the recovered database files matched byte for byte. For each of the debit,
credit and database-sync cases, the [suite](../transactions/test_recovery.py)
also kills the recovery process at eight steps. Both engines can finish all
24 interrupted rollbacks. Running recovery again leaves a clean file alone.

Rattle checks the [record offset](../transactions/src/journal.rt) for up to
16,384 records. A 4,096-byte header sector precedes 4,104-byte records.
Each payload starts at `4100 + 4104 * slot` with space for the following
four-byte checksum. All other slots return zero. Run `make crash-verify`
to check the contract and execute the tests.

The recovery process accepts only known fixtures. It verifies the full old
page images against the expected input, including bytes SQLite’s sparse
checksum skips. Where both images have a page, every byte must match the
old or new byte at that offset. A resize can also leave zeros in the tail
or a partial last page. Recovery restores bytes from the journal itself.
The process rejects other layouts, unexpected contents and linked files.
These restrictions make this a controlled interoperability experiment.
Do not run it on an application database.

## The missing page

A flight log has 6,000 bytes. Its last line reads **Touchdown confirmed.**
Deleting the log shrinks the database from four pages to three. Kill the
writer just after the file shrinks, before the delete commits.

[Try](https://rattlesql.dev/flight.html) the replay. Switch writers at
any step to compare the journal and the recovered text. The
[recording](../site/flight.json) stores the saved page numbers, integrity
results and last 20 bytes returned by SQLite.

`make crash-counterexample` runs the [checked writer](../transactions/src/changes.rt),
then deliberately breaks one rule in a temporary copy. The broken writer
saves only pages it will overwrite. It forgets the page it will truncate.
Rattle rejects the change at `journal_action.shrink`. The
[experiment](../transactions/shrink.py) runs that copy with checks disabled
to show what the bug costs. SQLite 3.53.1 reopens both files.

| Writer | Saved | Reopened | Index entry | `integrity_check` | Last 20 bytes |
| --- | ---: | ---: | --- | --- | --- |
| Checked | 4 pages | 4 pages | Present | ok | Touchdown confirmed. |
| Broken | 3 pages | 4 pages | Present | ok | 20 zero bytes |

SQLite restores the original length from the journal header. The missing
page comes back full of zeros. Its first four bytes point to the next
overflow page. Zero is correct because this page was the last one. That
leaves a valid chain with **4,092 lost bytes**. SQLite has no copy of that
payload to restore and no application-level guarantee about its contents.

The [contract](../wire/src/lib.rt) classifies one page at a time. Every
overwritten or removed old page must be saved. Only new and changed pages
need a write. The caller must visit every page in either image and supply
the correct equality result. The proof covers this selection rule. The
journal I/O, crash and SQLite recovery are tested separately.

## Short writes

The [Linux tests](../transactions/test_short.py) lower the child’s file size
limit at a checkpoint. The kernel writes a prefix, then fails the next
write at the boundary with EFBIG. The test reads the actual bytes and
compares both recovery paths. `make crash-test` runs 14 interrupted journal
drafts, two activation cases and 24 partial database or restore writes.
Another 24 cases stop 1, 2,048 or 4,095 bytes into each of four extension
pages during growth or after a shrink. Both engines must restore the exact
original file, including the bytes on the previously removed pages.

Nine cases cut [job 186](#adding-job-186) short by limiting each
appended child to 1, 2,048 or 4,095 bytes. A [double root split](#from-empty-to-372-jobs)
adds 21 cuts at those offsets on four new pages or three after trunk reuse. SQLite restores the original
185 rows and every byte, including the reused trunk. The offline
journal reader refuses the partial page. On copies with the incomplete
tail removed it restores the whole original file.

Six more cases interrupt [queue recovery](#interrupted-queue-recovery)
after the root is back. On retry, the kernel writes 1, 2,048 or 4,095
bytes of page 6 or 7. The test compares the entire file with the expected
prefix and checks that the journal is intact before retrying again.

Originally the writer published 12 bytes at once. A one-byte limit left
a partial header that SQLite ignored but Rattle rejected. The writer now
leaves just the first byte zero until the other 16,407 bytes are synced.
SQLite checks this byte when deciding whether to attempt recovery.
With a limit of zero the journal stays inactive. With one byte the complete
header is visible. The database can change only after the next syncs.

## Failed system calls

`make fault-test` uses Linux strace to check the actual file operations
and then fail one per child. [The runner](../transactions/faults.py) checks
the target file, call order, byte offsets and injected errno. It fails if
a different call trips or execution proceeds past the fault.

| Operation | Call sites | I/O error | Disk full | Busy lock |
| --- | ---: | ---: | ---: | ---: |
| Transfer after fixture setup | 14 | 14 | 11 | 1 |
| Recovery after database sync | 12 | 12 | 5 | 1 |
| Truncate and extend during edits and undo | 11 | 11 | 8 | 0 |
| Index split and collapse during edits and undo | 19 | 19 | 16 | 0 |
| Update a priority in a single index leaf | 16 | 16 | 11 | 1 |
| Move a priority between index leaves | 17 | 17 | 12 | 1 |
| Redistribute with the source leaf | 18 | 18 | 13 | 1 |
| Redistribute with a third leaf | 19 | 19 | 14 | 1 |
| Replace a separator and redistribute elsewhere | 19 | 19 | 14 | 1 |
| Redistribute three leaves and two dividers | 19 | 19 | 14 | 1 |
| Redistribute with a separate donor | 20 | 20 | 15 | 1 |
| Undo all seven writes | 13 | 13 | 9 | 0 |
| Reuse a freelist trunk during UPDATE | 19 | 19 | 14 | 1 |
| Restore the trunk and header | 12 | 12 | 8 | 0 |
| Reuse a leaf listed on a trunk | 20 | 20 | 15 | 1 |
| Restore the trunk and the old leaf | 13 | 13 | 9 | 0 |
| Merge two leaves during UPDATE | 19 | 19 | 14 | 1 |
| Undo the merge | 12 | 12 | 8 | 0 |
| Collapse the index into the root | 18 | 18 | 13 | 1 |
| Undo the collapse | 11 | 11 | 7 | 0 |
| Rotate across five leaves | 21 | 21 | 16 | 1 |
| Undo the rotation | 14 | 14 | 10 | 0 |
| Repair one pair and split elsewhere | 21 | 21 | 16 | 1 |
| Undo all eight writes | 14 | 14 | 10 | 0 |
| Append an index leaf during UPDATE | 19 | 19 | 14 | 1 |
| Undo the append after the database sync | 12 | 12 | 8 | 0 |
| INSERT reusing two pages | 18 | 18 | 13 | 1 |
| Undo both reused pages | 11 | 11 | 7 | 0 |
| INSERT reusing one page and appending one | 18 | 18 | 13 | 1 |
| Undo the reuse and truncate | 11 | 11 | 7 | 0 |
| INSERT appending two pages | 18 | 18 | 13 | 1 |
| Undo and remove both appended pages | 10 | 10 | 6 | 0 |
| Balance the table and reuse two index pages | 21 | 21 | 16 | 1 |
| Restore all eight pages | 14 | 14 | 10 | 0 |
| Balance the table and append two index pages | 20 | 20 | 15 | 1 |
| Restore five pages and truncate | 12 | 12 | 8 | 0 |
| Append a third table leaf | 19 | 19 | 14 | 1 |
| Undo the append and truncate | 12 | 12 | 8 | 0 |
| Use the trunk for the third table leaf | 19 | 19 | 14 | 1 |
| Undo all six writes | 12 | 12 | 8 | 0 |
| Add a third table leaf and rotate the index | 22 | 22 | 17 | 1 |
| Undo all nine writes | 15 | 15 | 11 | 0 |
| Append a fourth table leaf and rotate the index | 21 | 21 | 16 | 1 |
| Undo seven pages and truncate | 14 | 14 | 10 | 0 |
| Take a fourth table leaf from a trunk | 20 | 20 | 15 | 1 |
| Undo all seven writes | 13 | 13 | 9 | 0 |
| Append a table leaf and an index leaf | 21 | 21 | 16 | 1 |
| Restore six pages and truncate | 13 | 13 | 9 | 0 |
| Reuse a trunk and leaf across both trees | 21 | 21 | 16 | 1 |
| Restore both trees and the freelist | 14 | 14 | 10 | 0 |
| Split the first table leaf | 18 | 18 | 13 | 1 |
| Undo the first table split | 10 | 10 | 6 | 0 |
| Split both roots with zero, one or four free pages (each) | 20 | 20 | 15 | 1 |
| Undo with four appends | 10 | 10 | 6 | 0 |
| Undo with three appends | 11 | 11 | 7 | 0 |
| Undo with four recycled pages | 13 | 13 | 9 | 0 |
| Grow an index by widening an integer, append or reuse (each) | 18 | 18 | 13 | 1 |
| Undo the wider integer and truncate | 10 | 10 | 6 | 0 |
| Undo the wider integer and return two pages | 11 | 11 | 7 | 0 |
| Grow a UNIQUE index by widening an integer | 18 | 18 | 13 | 1 |
| Undo the UNIQUE split and truncate | 10 | 10 | 6 | 0 |
| Move a priority beside a spilled field | 17 | 17 | 12 | 1 |
| Undo that move | 10 | 10 | 6 | 0 |
| INSERT appending two overflow pages | 18 | 18 | 13 | 1 |
| Undo the description and truncate | 10 | 10 | 6 | 0 |
| INSERT reusing two overflow pages | 19 | 19 | 14 | 1 |
| Undo the description and return both pages | 12 | 12 | 8 | 0 |
| DELETE a job with two overflow pages | 19 | 19 | 14 | 1 |
| Restore the description and the free trunk | 12 | 12 | 8 | 0 |
| DELETE a table maximum | 16 | 16 | 11 | 1 |
| Restore the maximum | 9 | 9 | 5 | 0 |
| DELETE a tied divider or prune a table child (each) | 17 | 17 | 12 | 1 |
| Undo each | 10 | 10 | 6 | 0 |
| Collapse either root, merge index leaves or rotate (each of four) | 18 | 18 | 13 | 1 |
| Undo each | 11 | 11 | 7 | 0 |
| Merge both pairs | 19 | 19 | 14 | 1 |
| Restore both pairs | 12 | 12 | 8 | 0 |
| Return four children to a new trunk | 20 | 20 | 15 | 1 |
| Restore the four children | 13 | 13 | 9 | 0 |
| Return four children to an existing trunk | 21 | 21 | 16 | 1 |
| Restore the previous trunk and children | 14 | 14 | 10 | 0 |
| DELETE the middle job | 16 | 16 | 11 | 1 |
| Undo the middle DELETE | 9 | 9 | 5 | 0 |
| DELETE the last job | 16 | 16 | 11 | 1 |
| Undo the last DELETE | 9 | 9 | 5 | 0 |
| INSERT into the empty queue | 16 | 16 | 11 | 1 |
| Undo the refill | 9 | 9 | 5 | 0 |
| Resume queue recovery after restoring the root | 17 | 17 | 10 | 1 |
| Confirm a commit after losing the reply | 1 | 1 | 1 | 0 |
| [Shared reader](#holding-a-read-lock) | 6 | 6 | 0 | 2 |

On Linux with strace 6.13 and SQLite 3.53.1, the two engines recovered
identical files in the original 128 writer and recovery cases. For the
[indexed priority](#a-python-queue), SQLite recovered the original bytes
in 26 of 28 single-leaf failures and 28 of 30 cross-leaf failures.
With redistribution it recovered the original in 30 of 32 failures for
adjacent leaves and 32 of 34 with a third leaf. A distant separator
move, three-leaf redistribution, append, trunk reuse and merge each
restored the original in 32 of 34 cases. The collapse restored 30 of 32.
A separate donor and a free leaf each restored 34 of 36. Rotating five leaves
and repairing one pair before a distant split each restored 36 of 38.
Each of the three INSERT layouts where only the index needs room restored
30 of 32. When both table leaves change, reusing two listed pages
restored 36 of 38. Appending both children restored 34 of 36.
Adding a third table leaf restored 32 of 34 with either an append or a
reused trunk. Rotating the index at the same time restored 38 of 40.
Adding a fourth table leaf restored 36 of 38 with an append and 34
of 36 with a free leaf. Growing both trees restored 36 of 38 with
and without free pages. Adding a long description restored 30 of 32
cases with an append and 32 of 34 with reuse.
Removing the middle job, deleting the last job and refilling the queue
each restored 26 of 28. Only EIO and ENOSPC on the final directory sync
left the new bytes. All 844 interruptions during explicit undo of these
edits recovered the old file, including its length when truncation failed. Each published journal
had the expected old pages and original length. In-memory replay
before recovery also restored the original file.

Eight more injections
cover the read-only open, three lock calls and two reads. The database
stayed unchanged. Only failure on the second read could follow a result.

The writer tests include EIO during the directory sync **after** unlink. The writer returned an error and the new balances
were visible. A caller cannot safely infer rollback from a failed commit.

The tracer substitutes a failing result for the selected syscall. It
cannot model an operation that takes effect and then reports an error.
File-size limits exercise real partial writes separately. Use
`RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions make fault-test`
after `make crash-verify` to repeat the injections with checked executables.

## Power loss model

`make power-test` stops the real child on each side of the writes and
constructs candidate disk images from those bytes. In the [model](../transactions/power.py)
we assume 4 KiB atomic sectors. Between syncs each changed sector may
reach storage independently, in any order. Successful file syncs persist
data and length. Directory syncs persist creation or removal of the
journal. Until then a name can be present or absent. We assume neither
unrelated damage nor concurrent modification.

For the journal’s first extension the model considers no file, an empty
file, or the final length with any subset of its sectors present.
Unwritten sectors read as zero. A disabled draft with holes is safe to
discard only if the database is unchanged and the surviving sectors are
consistent with the known fixture. Arbitrary torn sectors, stale data in
new allocations and devices that ignore syncs are outside this model.

We also insert and delete the 6,000-byte flight log. During growth,
file length and the last page can persist independently. The new page
may read as zeros. If truncation is lost, the old tail remains. We model
one atomic change of length by exactly one page in either direction.
The rollback of that change can itself lose power before the file sync.

For a [unique index split](#when-the-index-outgrows-its-root), the database grows
from five pages to seven. We also test the reverse change and interruptions
during rollback. The model allows any intermediate page-aligned length,
including six pages. Data on newly exposed pages can persist independently
of that length. An unwritten extension reads as zeros.

SQLite 3.53.1 recovered the expected bytes in **33,266 cases** across 49
workloads. RattleSQL also recovered files for the first five (898 cases).
Only SQLite recovered files on disk for the 12 UPDATE, 19 INSERT and 13 DELETE workloads below.
Counts include rollback. The same disk image can occur at several boundaries.

| Workload | Boundaries | Cases | Distinct images |
| --- | ---: | ---: | ---: |
| Transfer | 20 | 80 | 43 |
| Insert flight log | 23 | 121 | 59 |
| Delete flight log | 24 | 177 | 91 |
| Split index | 23 | 184 | 91 |
| Collapse index | 24 | 336 | 187 |
| [UPDATE with a new index leaf](#when-the-index-grows) | 26 | 432 | 227 |
| [UPDATE across three leaves](#three-leaves) | 28 | 1,040 | 643 |
| [UPDATE reusing a trunk](#reusing-a-free-page) | 26 | 528 | 323 |
| [UPDATE reusing a listed leaf](#reusing-a-free-page) | 28 | 1,040 | 643 |
| [UPDATE merging two leaves](#when-a-page-comes-back) | 26 | 528 | 323 |
| [UPDATE collapsing the root](#when-a-page-comes-back) | 24 | 272 | 163 |
| [UPDATE rotating five leaves](#rotating-five-leaves) | 30 | 2,064 | 1,283 |
| [UPDATE repairing and splitting](#rotating-five-leaves) | 30 | 2,064 | 1,283 |
| [INSERT reusing both children](#adding-job-186) | 24 | 272 | 163 |
| [INSERT reusing one child](#adding-job-186) | 24 | 224 | 115 |
| [INSERT appending both children](#adding-job-186) | 23 | 184 | 91 |
| [INSERT balancing the table and reusing pages](#when-the-table-leaf-is-full) | 30 | 2,064 | 1,283 |
| [INSERT balancing the table and appending pages](#when-the-table-leaf-is-full) | 27 | 688 | 355 |
| [INSERT appending a third table leaf](#when-the-table-leaf-is-full) | 26 | 432 | 227 |
| INSERT turning a trunk into a table leaf | 26 | 528 | 323 |
| INSERT adding a table leaf and rotating the index | 32 | 4,112 | 2,563 |
| [INSERT appending two overflow pages](#refilling-a-queue-with-descriptions) | 23 | 184 | 91 |
| INSERT reusing two overflow pages | 26 | 528 | 323 |
| INSERT appending a fourth table leaf | 30 | 1,680 | 899 |
| INSERT reusing a fourth table leaf | 28 | 1,040 | 643 |
| INSERT appending a leaf to each tree | 29 | 1,360 | 707 |
| INSERT reusing a leaf and trunk across both trees | 30 | 2,064 | 1,283 |
| [INSERT growing the table root](#from-empty-to-372-jobs) | 23 | 184 | 91 |
| INSERT growing both roots with four appends | 25 | 568 | 283 |
| INSERT growing both roots with three appends | 26 | 608 | 307 |
| INSERT growing both roots with four free pages | 28 | 1,040 | 643 |
| [UPDATE widening a priority](#changing-the-size-of-a-priority) | 23 | 184 | 91 |
| UPDATE widening with two free pages | 24 | 272 | 163 |
| [UPDATE growing a UNIQUE index](#one-job-per-priority) | 23 | 184 | 91 |
| UPDATE beside an overflow chain | 22 | 144 | 83 |
| [DELETE a job with two overflow pages](#finishing-a-long-job) | 26 | 528 | 323 |
| [DELETE a table maximum](#draining-a-multi-page-queue) | 20 | 80 | 43 |
| DELETE a tied divider | 22 | 144 | 83 |
| DELETE collapsing the index | 24 | 272 | 163 |
| DELETE merging two index children | 24 | 272 | 163 |
| DELETE rotating an index key | 24 | 272 | 163 |
| DELETE collapsing the table | 24 | 272 | 163 |
| DELETE pruning a table leaf | 22 | 144 | 83 |
| DELETE merging both pairs | 26 | 528 | 323 |
| DELETE returning four children to a new trunk | 28 | 1,040 | 643 |
| DELETE returning four children to an existing trunk | 30 | 2,064 | 1,283 |
| [DELETE the middle job](#removing-the-middle-job) | 20 | 80 | 43 |
| [DELETE the last job](#draining-and-refilling-a-queue) | 20 | 80 | 43 |
| [INSERT into the empty queue](#draining-and-refilling-a-queue) | 20 | 80 | 43 |

For each of these 44 edits, SQLite kept the commit in two cases and restored the
original bytes in every other case. We checked both scans, integrity and
file length each time. With a published journal, RattleSQL independently
replayed the bytes in memory. All 17,888 replays matched the original,
including the unused bytes at the end of each old freelist page. Of
those replays, 10,540 came from the INSERTs and 2,836 from the DELETEs.
The nine-write INSERT alone contributed 2,052.

In the negative control, deleting the journal without first syncing the
database allowed only the debit to reach storage. SQLite opened that image
with 60 credits and a passing integrity check. The model exercises ordering
assumptions. No physical power failure was induced.

### Torn bytes

Skip the database sync before unlink and just **one byte** can lose 40 credits.
On a disposable copy of the original transfer, persist the debit at offset 10,187
and the journal deletion. Leave both header counters and the credit untouched.
The checked reader and SQLite 3.53.1 both read 30 and 30. SQLite reports
`integrity_check` as `ok`. The writer still performs every sync. Only the
[test transcript](../transactions/test_transfer_bytes.py) skips calls.

Run `make crash-verify` for the checked binaries. This experiment adds no cases
to the 33,266 sector outcomes above. It uses the successful calls in
[issue 4](https://github.com/RattleSQL/RattleSQL/issues/4) and rules A1–A7 of
[the Linux model](https://github.com/rattle-foundation/rattle/blob/9e57822798fe1ee3dd8db771fc9cd88ac631c053/docs/CRASH.md).
Start with a synced directory and database, one writer and no journal.
The four changing bytes at offsets 27, 95, 10,187 and 14,283 can persist
independently. With a complete journal, SQLite and Rattle each restored all
16 mixtures to the original 16,384 bytes on separate copies.

The test groups journal outcomes by what the ordering claim needs.
Before the records sync, any length from zero through 16,408 and holes in
the draft leave the first byte absent or zero. After that sync only byte
zero can change. Once the marker and directory syncs finish, every torn
database has the complete journal under its original name. Between unlink
and the final directory sync, the name can return beside the new database.
After that sync only the new database remains.

| Omitted sync | Possible failure |
| --- | --- |
| Journal records | A one-byte journal starts with the active marker |
| Journal marker | A torn database has an inactive journal |
| Journal directory entry | A torn database has no journal name |
| Database | Deletion survives with only the debit |
| Final directory | An acknowledged transfer can still roll back |

These checks exercise the ordering premise of `crash_byte`. They assume
honest syncs and no damage to neighboring bytes. The next section proves the
order of the calls. Their correspondence to the executable and general recovery
stay open. For example,
Rattle refuses an inactive draft missing byte 1 inside an otherwise complete
first sector. The test checks that both files remain unchanged.

### Any commit, any power cut

The tests above try one transfer. [This proof](../transactions/disk/Commit.antt)
covers every commit that our writer can plan, whatever pages it writes and
whether the file grows or shrinks. Run `make disk-proof`. It needs no compiler.

Cut the power before, between or after the calls. When the system starts again

1. the database is the old one or the new one, or its complete journal is there
2. a journal that starts with a nonzero byte is complete
3. once the last call has returned, the new database is there and the journal is gone

The model’s page explains why a cut during a call adds nothing new. After the
last call the disk again meets the conditions that the next commit starts from.

The proof uses the [disk model](https://github.com/rattle-foundation/rattle/blob/9e57822798fe1ee3dd8db771fc9cd88ac631c053/docs/CRASH.md)
of the Rattle Foundation. A write can tear at any byte and reach the disk in
any order, so nothing depends on atomic 4 KiB sectors.
[Transfer.antt](../transactions/disk/Transfer.antt) checks that the conditions
can be met. It also proves that without the database sync a crash can leave
30 and 30 with no journal.

Run `make fault-test disk-proof` on Linux with strace. The [harness](../transactions/faults.py)
records three successful commits on disposable files. It checks the write sizes,
offsets and activation byte, then translates the calls from journal creation
through the last directory sync. The result must match [Traces.antt](../transactions/disk/Traces.antt).
AnTT checks that each list equals `commit` for its page edits. The transfer writes
three pages, the index split writes five and the shrink writes three before
truncating to 12,288 bytes. The page contents and journal tail remain symbolic.
The harness also kills the writer after the database sync and traces two repairs.
Undoing the split takes seven pages back to five. Undoing the shrink takes three
back to seven. The harness reads the saved page numbers from each journal,
checks the calls against `repair` and compares the bytes from both the
on-disk repair and [replay over stdin](#replay-a-captured-journal) with SQLite.
The translation omits locks, reads and descriptor closes.

[Plan.antt](../transactions/disk/Plan.antt) models the cases of
[`journal_action`](../wire/src/lib.rt) for any two images of whole 4 KiB pages.
Each saved range fits inside the old file (`Fits`). Every old byte a write or
truncation can touch has a backup (`Enough`). Growth starts beyond the old
bytes, replacements save the page they overwrite and shrink saves the entire
discarded suffix. Skipping a page is safe for rollback even if the decision to
skip was wrong. The proof leaves the intended new contents, journal decoding
and the general link to the executable open.

| Covered | Tested or open |
| --- | --- |
| The order of nine calls, plus one per page written and one to shorten the file | [Three observed commits](../transactions/disk/Traces.antt). Other executions remain open |
| Tears and reordering between syncs | Calls that fail, disks that ignore a sync, damaged neighbors |
| One writer on ext4 or xfs | Other writers and readers, other file systems |
| A crash during the commit or [any repair](#however-often-the-power-goes) | Reading the journal: its header, page numbers and checksums |
| Any journal that holds each old byte the commit changes | That our writer saves those pages. The [page rule](#the-missing-page) is proved for one page at a time |

The statement is a draft that we are [discussing](https://github.com/RattleSQL/RattleSQL/issues/4)
with the model's author.

### However often the power goes

A repair takes time too. What if the power goes again while the old pages are
going back, and once more during the next try?

[This proof](../transactions/disk/Recover.antt) allows any number of kills and power
cuts, in any order, during the commit and during every repair. **One repair that
finishes leaves the old database or the new one, byte for byte, and no journal.**

It rests on one condition. Each old byte is in the journal, or the commit never
touches it. Then replaying the journal gives back the old database, whatever
mixture of old, new and zero bytes the cuts have left.

[Transfer.antt](../transactions/disk/Transfer.antt) follows 40 credits through two power
cuts. It also shows why the repair has to sync the database before it deletes the
journal. Without that sync a second cut leaves 30 and 30 with nothing to undo it.

Three limits to keep in mind.

- Until COMMIT has returned, the answer can still change. A program killed just after deleting
  the journal can show the new database, and a power cut can then bring the journal back.
  The next repair restores the old one. Once the last sync has returned this cannot happen.
- The list of calls is written by hand from `restore` in [recovery.rt](../transactions/src/recovery.rt).
  The [strace check](#failed-system-calls) covers repairs after the transfer, split and shrink.
- Our prototype [refuses](#torn-bytes) some torn drafts that this repair would discard. It leaves both
  files as they are.

### What the checker establishes

[crash_byte](../wire/src/lib.rt) answers two questions about any positive
page number and byte offset. Does the recovered file include that page?
If so, which byte is there? It uses the same `journal_action` rule as the
writer. Bytes on pages marked unchanged must match. Before a sync any
byte on a touched page may have reached storage.

Rattle checks six clauses covering both presence and contents. Every
position uses the same two decisions.

| Database synced | Journal deletion persisted | Recovered bytes and length |
| --- | --- | --- |
| No | Blocked by the ordering rule | Old |
| Yes | No | Old |
| Yes | Yes | New |

The model assumes that an intact journal is durable before any database
write, a successful sync stores the intended bytes, and replay restores
the saved bytes and original length. The caller must use the same sync
and deletion decisions for the whole file. The theorem does not verify
the system calls, storage device or recovery parser.

Run `make proof-wire` to check the model. The [adapter](../transactions/src/model.rt)
evaluates it for each byte of all twenty-one workloads. `make power-test`
compares its predictions with recovery on each modeled image.
The model gets a starting file, target file,
intermediate database and two flags. It never reads either recovery result.

`make crash-counterexample` also removes the sync condition from a copy of
the model. Rattle rejects it at `crash_byte.pending_old`. The unproved
copy can then predict a file with just the debit persisted. SQLite reads
60 credits from that file and 100 from the checked prediction.

On the indexed UPDATE, the same missing sync can expose a ten-page
file with a zero-filled last page. A table scan finds job −2 at its new
priority of 2,090. SQLite reports a malformed database when forced to
read the index. The checked prediction restores nine pages and both
scans find priority 773.

The three-leaf case can fail without a malformed page. Persist the table
write on page 8 while keeping all the old index pages. Without the journal,
SQLite returns different priorities for the same job depending on which
scan you request. The checked model restores the original for both scans.

## One query, two answers

Run `make crash-sql` on Linux. Io owns rank 50. Move Io to rank 99, then
give Titan rank 50 in the same transaction. Kill the writer after it
replaces the table but before it updates the unique index.

On a copy without the journal, SQLite 3.53.1 answers the same question
two ways. Only the access path changes.

```sql
SELECT id FROM items NOT INDEXED WHERE rank = 50;         -- 2, Titan
SELECT id FROM items INDEXED BY by_rank WHERE rank = 50; -- 1, Io
```

| SIGKILL after | Table alone | Index alone | With journal recovery |
| --- | --- | --- | --- |
| Table write | Titan | Io | Io |
| Index write | Titan | Titan | Io |
| Database sync | Titan | Titan | Io |
| Journal deletion | Titan | Titan | Titan |

The [demo](../transactions/sql_crash.py) repeats the transaction at 12
stops. SQLite and RattleSQL each get their own copy of the interrupted
files. Both restored identical bytes at every stop. The check compares
the full rows, index and both lookups with the expected outcome. A synced
database can still roll back while its journal exists.

The [harness](../transactions/test_batch.py) uses the [image writer’s SQL](../writer/README.md)
to build a new fixture, then applies a second script containing inserts,
updates and deletes. Recovery requires both scripts. The tests also grow
and remove an 18,000-byte value, interrupt the rollback itself and cover a
nullable text column without an index. A constraint error discards the
whole batch before any file is created. This mode cannot edit an existing database.

### When the index outgrows its root

With eight-byte rowids and ranks, adding row 186 turns the index on page three
into a root with two children. The file grows from five pages to seven.
Deleting the row removes both children. A crash after truncation needs both
old pages back, even though the writer never overwrote them.

| Change | Stops during commit | Stops during recovery |
| --- | ---: | ---: |
| Split the leaf | 14 | 9 |
| Collapse the root | 13 | 11 |

At all 47 stops, SQLite and RattleSQL recovered separate copies to the same
expected bytes. The [test](../transactions/test_batch.py) checks integrity,
every table row and every rank. This tests process death on new fixtures
rebuilt from scripts. The [power-loss model](#power-loss-model) tests partial persistence separately.

### Indexed notes

The [notes script](../writer/README.md#find-notes-by-owner) allows several notes
per owner. In `make crash-verify`, [test_notes_resize](../transactions/test_batch.py)
starts with 185 full-width keys for owner −9223372036854775808. Note 186 splits
the index. The next batch moves the note promoted into the root to a positive
owner. Deleting that note brings the index back to a single leaf.

| Change | Commit stops | Recovery stops |
| --- | ---: | ---: |
| Insert | 14 | 9 |
| Change owner | 13 | 9 |
| Delete | 15 | 13 |

At all 73 stops, SQLite 3.53.1 and the Rattle recovery harness restored separate
copies to the expected bytes. Both readers checked the ordered table and index.
These are process kills on disposable images. A table named `items` without its
rank CHECK still fails both existing-file and receipt validation.

A second split grows the promoted note from one byte to 18,000 UTF-8 bytes
in the same batch. Four overflow pages precede the index leaves. The file
grows from five pages to eleven, then returns to five when a reverse batch
shortens the note and removes the inserted row. The same check covers 63
more stops, with 20 during growth and 11 during its recovery, then 15
during shrinkage and 17 during its recovery.

Can SQLite keep editing these files? After each resize, the test takes
private copies from both recovery paths at commit, after database sync
and after a second crash at `undo-size`. SQLite moves a note to a different
owner and changes its body on all 12 copies. In the six copies with a long
body, shortening it frees four overflow pages. SQLite reuses all four for
a neighboring note without extending the file. After each commit, SQLite
checks integrity and both readers check every row, the covering index and
two owner pages using numbered parameters. RattleSQL only reads these edits.

SQLite also adds a text column on each recovered copy. Rolling back the
schema change restores the exact file bytes. After a new transaction adds
the column and stores NULL in one note, older records inherit the default
`雪's`. Both readers check the table, the index, two owner pages and
[both schema queries](cli.md#inspect-table-columns) after each reopen.

The [SQLite worker](../transactions/reverse.py) repeats that migration
on fresh copies. At 12 stops after a cache flush, table pages had changed
and the journal was hot. The CLI refused both schema queries and the table
scan without changing either file. SQLite restored the original bytes.
At 12 stops after commit, the journal was gone and both readers saw the
fourth column. This run used system SQLite 3.46.1 for the interrupted writer
and Python SQLite 3.53.1 for recovery. These process kills do not test power loss.

The [driver test](../bindings/README.md#can-a-missing-journal-turn-null-into-text)
uses three notes. Adding the column rewrites an 18,000-byte note. For
the drop, SQLite shortens the note and vacuums a separate copy first.
That isolates the leaf rewrite from overflow and freelist changes. After
a flush, the schema page still matches the committed file, but the leaf
has lost a stored NULL. A detached SQLite control passes `integrity_check`
and returns the default instead. With the journal present, SQLite restores
the exact previous bytes after both interrupted operations. Run
`make crash-verify` for the checked CLI and `make preview-upgrade` for
the C, Python and Node combinations.

### A job queue with a named index

The [jobs example](../writer/README.md#create-a-unique-index) uses a unique priority.
With SQLite 3.53.1, `make crash-verify` checks both the table and the priority index
after 20 process stops during edits and recovery. The same schema crosses the index
root boundary at 186 full-width pairs. Another 23 stops cover growth and 24 cover
shrinkage. SQLite and RattleSQL recover the expected rows in each case.
The [tests](../transactions/test_batch.py) also try to reuse the queue as an
`items` file. Both existing-file modes refuse before writing a journal.

### Tied priorities

With a plain `CREATE INDEX`, 186 jobs can all have the same priority. One of those
entries sits in the index root. Deleting it collapses the index to one leaf.
Changing its priority moves it into a child and leaves the root in place.

On SQLite 3.53.1, `make crash-verify` checked 23 process stops for the split,
28 for deletion and 22 for the priority change. At each stop both recovery
paths produced the expected bytes, table rows and ordered index entries.
[Python and Node](../bindings/fixture.py) also read the split after three stops.
After the root write or file sync they see 185 jobs. After commit they see 186.

### Descending priorities

What happens when the job you delete lives in the index root? With three
priorities and `CREATE INDEX queue ON jobs(priority DESC)`, the 186th job
splits the index. The root holds one job from the middle priority. Deleting
that job moves all 185 remaining entries back to a single leaf.

[The test](../transactions/test_batch.py) checks the exact priority and signed
rowid in the root. On SQLite 3.46.1 and 3.53.1 the checked binaries matched
the expected rows and physical index order at 23 stops during the split
and 28 during deletion, including interruptions of recovery. Run
`make crash-verify` for the local SQLite version. Python and Node also
check grouped counts, [range pages](indexes.md#paging-a-descending-index),
distinct priorities, IN lists and title lookups at three stops each during
the split and the merge. NOT EXISTS and NOT IN each read the recovered
index twice, first for priorities and then for job IDs. No ID equals a
priority, so both counts must include every job.

| Writer stopped | Split | Merge |
| --- | ---: | ---: |
| After writing the index root | 185 | 186 |
| After syncing the database | 185 | 186 |
| After commit | 186 | 185 |

The drivers also check which job wins a filtered maximum. Set the lowest
eligible ID to the job in the root and cap the priority at its level.
After rollback that job still wins. After a committed deletion the next
job at that priority wins. Its ID is three higher.

### Interrupted queue recovery

The first crash happens after the database sync, before commit. The
[driver fixture](../bindings/fixture.py) then kills the recovery process
at each of nine stops for the split and 13 for the merge. Each attempt
starts from a fresh copy of the same database and journal.

During the merge, the database shrinks from seven pages to five. Rollback
restores the root on page 3 before its children on pages 6 and 7. For a
moment the root points beyond the end of the file.

[Replay](#replay-offline) four captures with your own SQLite. SQLite 3.46.1
and 3.53.1 both gave these results for a scan of the queue index.

| Last completed step | Pages | File alone | With journal |
| --- | ---: | ---: | ---: |
| Writer synced | 5 | 185 jobs | 186 jobs |
| Index root restored | 5 | Malformed | 186 jobs |
| First leaf restored | 6 | Malformed | 186 jobs |
| Both leaves restored | 7 | 186 jobs | 186 jobs |

Only the replay opens a bare copy of the interrupted file. The driver
tests keep each database beside its journal.

The journal still exists at 18 of the 22 stops and in all six
[partial writes](#short-writes). In these 24 cases Python and Node refuse
the path before reporting column names or rows. The test checks that
neither file changed. A byte image alone cannot detect the journal, so
the drivers only receive images after recovery.

At every stop SQLite and RattleSQL recover independent copies. Both files
must match uninterrupted recovery byte for byte. The drivers then compare
the ordered rows, types and column names with a fresh SQLite execution.
Run `make bindings-test bindings-node` on Linux to repeat the checks.

The [lock test](../transactions/test_batch.py) pauses recovery before
and after each leaf write, after sync, after journal deletion and at the
final acknowledgement. At all six stops a second recovery and a SQLite
read report busy. After SIGKILL the same SQLite connection reads all
186 jobs. The file matches an independent RattleSQL retry byte for byte.

What if the journal is damaged too? After restoring the root, the
[test](../transactions/test_batch.py) removes the last byte of one journal
copy and flips the last checksum bit in another. RattleSQL refuses both
without changing either file. With the intact journal back in place,
both engines recover all 186 jobs.

Existing-file and receipt edits still require the exact original schema.
Even an explicit `ASC` changes the stored declaration and fails that check.

## Indexed batches

The [batch adapter](../transactions/src/batch.rt) takes typed initial
rows and a list of inserts, updates and deletes. It builds two canonical
[images](../writer/README.md#indexed-images) in memory. The writer validates
the entire batch before touching the database. An invalid intermediate
rank, a duplicate id or a repeated rank rejects the batch. Deleting or
updating a missing row leaves the rows unchanged.

For example, the [differential test](../transactions/test_batch.py) moves
Io to rank 99, deletes Europa and reuses its rank for a new row. It checks
the result against bound SQL in SQLite, including a covering query and a
physical index scan. A second case inserts an 18,000-byte value and a
third removes it. Run `make crash-test` to exercise all three.

Fresh typed batches also cross the [185/186 entry boundary](#when-the-index-outgrows-its-root).
Supply the rows in reverse order and both the rollback and commit images
match the SQL scripts byte for byte. Both paths visit the same 47 stops.
With `make power-test`, the typed recovery path also reconstructs the
expected bytes for the same 520 simulated index cases.

On the seven-page fixture, changing a rank without changing its position
rewrites just one index page. The test checks each leaf and the root in
turn. Reusing the rank held in the root fails before file creation, even
if a later edit would remove the original owner.

Changed and removed pages get before-images. Newly allocated pages have
none. The journal records the old database length in pages. Shrinking
happens only after the necessary old pages are synced to the journal.
Rollback restores removed pages and truncates extensions to the original
length. The tests kill the process after every emitted page and at each
resize, sync and journal transition, including during rollback.

### Reusing a database

The [existing-file tests](../transactions/test_existing.py) reuse one
`transfer.db` in a private directory. The parent supplies the expected
change counter and edits. After taking the exclusive lock the writer
checks for SQLite sidecars and reads the file from the locked descriptor.
The [reader](../src/pager.rt) scans an immutable copy in memory. The
writer rebuilds the table and index from those rows and compares every
byte with the input. A separate test path supplies the original rows
directly and checks for identical output. A stale counter, a different
layout or even a changed padding byte blocks the write. Each commit
advances both copies of the counter. The prototype rejects zero and
stops before the counter would wrap.

When the caller supplies all original rows, the index can now split and
collapse on the same file. The [resize test](../transactions/test_existing.py)
grows a five-page database to seven pages and shrinks it back. Only the
two change counters differ from the original five pages. An active SQLite
reader blocks the split. A stale counter or a changed padding byte in either
child blocks the collapse, even when SQLite still returns every expected row.

The [crash tests](../transactions/test_batch.py) start from separate copies
of the original file. All 47 stops match the SQL and fresh batch paths.
The same index layout works with [receipts](#restart-without-the-original-rows) and the private shared reader.

A separate SQLite process commits a deletion between open and lock in one
test. RattleSQL rejects the pending update and leaves the deletion intact.
Other tests hold the lock in either engine and check the other sees busy.

### Changing a file that SQLite made

Can a longer note fit even when the largest gap is too small? On a 4,096-byte
page, SQLite stored three text values of 100, 1,900 and 1,500 bytes. We deleted
the middle row, then asked RattleSQL to grow the first. **2,570 bytes fit
exactly.** One byte more would split the page. The writer refused it before
creating a journal.

The prototype accepts [one indexed INSERT](#adding-job-186), a
[DELETE](#draining-a-multi-page-queue) or an `UPDATE` that sets one column of one row by integer key.
The [engine](../src/update.rt) locates the field in a file SQLite made. When a local
integer or text field changes size it checks the leaf's cells, freeblocks and fragments, then rebuilds
the record. The [writer](../writer/src/lib.rt) packs the cells into a fresh page
and commits through the [proved order of calls](#any-commit-any-power-cut).
The capacity check includes two bytes for each pointer. The proof of that check
doesn't cover the whole edit.

```sql
UPDATE notes SET body = '' WHERE id = 701
```

We also tried this on a 900-note database with an index on the owner. After
deleting four nearby notes to make room, we replaced the 112-byte note with
112, 210 or zero bytes. The [tests](../transactions/test_update.py) compare every
row, value and type with SQLite's own UPDATE and run `integrity_check`. SQLite
can pack a changed record differently. Outside the one leaf and the two copies
of the change counter, every byte stayed put. When an unindexed value keeps its width
the *entire file* matches SQLite, including over 120 changes to flags, text
and integers. Setting the same value writes nothing.

On Linux with SQLite 3.53.1, killing the writer at each of 11 steps for each
edit gave 33 restarts. SQLite recovered the original file at 27 stops and
the exact committed file at six. At all 15 stops with a published journal,
[replay over stdin](#replay-a-captured-journal) also returned the original bytes.
All six unpublished drafts were refused without output. A live SQLite reader
wins and the update returns busy.

| Refused before journaling | Why |
| --- | --- |
| A change of storage class | The replacement must keep its type |
| An UPDATE needing new overflow or a table split | The changed row must fit its table leaf |
| Triggers, CHECKs, foreign keys or unsupported dependent indexes | They would need to change or run too |
| Other implicit indexes | Only the [queue declaration](#one-job-per-priority) identifies the key unambiguously |
| Editing the spilled bytes, WITHOUT ROWID, page sizes other than 4,096 | Outside this experiment |

The tests for CHECK and foreign keys look for the word anywhere in the
declaration, so they can refuse a harmless update. Run `make crash-test crash-verify`.
The process still opens only `transfer.db` in its own directory.

### Changing the size of a priority

How can 186 jobs fit on a single index page before an UPDATE and need
three pages after it? SQLite encodes zero in the record header. Changing
that priority to `9223372036854775807` adds eight bytes. The keys and
slots grow from 4,084 to 4,092 bytes, four too many. The
[writer](../transactions/test_integer_resize.py) repacks the table leaf
and splits the index root, reusing or appending two pages. The file
grows from 20 to 28 KiB without free pages. The two-page reuse case
stays at 28 KiB. We checked 114 commit and 80 rollback stops. A separate
table fits exactly at 4,088 bytes. One more byte is refused.

**What if the job has a long description?** In the [300-job test](../transactions/test_overflow_priority.py)
the first description takes 9,007 UTF-8 bytes. The chain goes from page 3
to page 5, skipping another table on page 4. RattleSQL moves the priority
to tie with the last job. Only the header, the table leaf and two index
leaves change. SQLite doubles the description to 18,014 bytes, then
RattleSQL moves the job back. Both scans and the full descriptions agree.

The header and the entire integer must be on the leaf. One byte on an
overflow page is too much. The values zero and one take no body bytes,
so an indexed flag following a 9,000-byte BLOB can still change between
them. Switching that flag to two needs a new byte and is refused. We check ownership and the end of the chain
before changing the local field. Only same-width integers qualify on
these rows. Across both index directions we checked 26 commit and 18
rollback stops. Run `make crash-test bindings-test`.

### Finishing a long job

When a worker finishes the job with the 9,007-byte description, who can
reuse its two overflow pages? Run `make queue-cycle`. In this version
SQLite drops the labels table first. Its former root, page 4, is now
a free trunk between pages 3 and 5. The previous writer refused DELETE
on a three-column queue. On main the worker removes the job, returns
both pages to that trunk and leaves the other 299 jobs intact. SQLite
adds a replacement with the description reversed. RattleSQL removes it
again and inserts the original description. Both writers reuse the
same two pages. We check five snapshots and the file stays at 40 KiB.

[Recovery tests](../transactions/test_delete_overflow.py) check both
index directions at 30 commit and 22 undo stops. After recovery SQLite
can use the pages again. A zero-filled final page can join the freelist
without a redundant write. The [Python tests](../bindings/test_experimental_update.py)
also return 1,018 pages across two trunks and let SQLite reuse them all.
Run `make crash-test bindings-test`. A [full-size journal](#replay-a-captured-journal)
can be larger than the database.

Use one table with an INTEGER PRIMARY KEY, an indexed INT or INTEGER
priority and a final TEXT column. Both data columns may declare NOT NULL.
Every priority must be an integer. The writer checks the entire chain,
including its last link, before recycling any page. It refuses other
tables because their foreign keys could depend on this job.

### Nine queue edits

On the same nine inputs, the v0.3.2 Linux preview refused four INSERTs,
three DELETEs and two UPDATEs. On main all 180 commits matched SQLite
3.53.1. Each trial resets the same inode. Compare typed rows, both scans,
integrity, file length and free page count with SQLite. Check the changed
page numbers against each fixture's expected write set. The nine inputs
are the first table split, two root splits together, a third table leaf,
both trees taking free pages, a tied divider, a merge in both trees,
both roots collapsing, a wider priority and a priority beside a long body.

Run the [comparison](../transactions/compare_updates.py) from the checkout
with the [v0.3.2 preview](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.3.2)
unpacked elsewhere. The script runs each case 20 times, alternating
which writer goes first. Both fast and checked builds matched all 180
commits. On a shared Linux x86-64 host, the checked writer's per-case
medians ranged from 19.75 to 78.04 ms including child startup and syncs.
The old writer refused all nine edits, so there is no speed comparison.

```sh
make queue-cycle
RATTLESQL_TX=bazel-bin/transactions/transactions \
  python3 transactions/compare_updates.py /path/to/v0.3.2/bin/transactions --queue-edits
```

### Moving an indexed key

An index can disagree with its table after just one page write. The
[interruption test](../transactions/test_index_update.py) starts with a
fragmented descending index and moves job zero into a group with equal
priorities. Between writes, a detached database without its journal gives
different answers for `INDEXED BY` and `NOT INDEXED`.

```sql
UPDATE tasks SET priority = -7 WHERE id = 0
```

On SQLite 3.53.1 the original pairs recovered byte for byte at all **12 stops**.
Ten returned the old file. Only the stops after journal deletion returned
the new one. Independent replay of all six published journals produced the
original bytes. Both drafts were refused. Every recovered file passed
`integrity_check`. A second fixture in the [Python tests](../bindings/test_experimental_update.py)
repeats the 12 stops with a caller-supplied counter and five SDK reads.
SQLite can leave a cold draft after a read. The SDK refuses that path and
the test uses a separate SQLite backup.

On main, a job can also move between index leaves. In the
[1,019-job test](../transactions/test_index_cross.py), changing job 1
from priority 7 to 3 touches just four of eleven pages. The file is
45,056 bytes, with the index root on page 8.

| Page | What changes |
| --- | --- |
| 1 | The change counter and its matching copy |
| 3 | The priority in the table |
| 9 and 11 | One leaf loses the key and the other gains it |

Page 10, between the two leaves, stays byte-identical. So does the root.
Detach the journal after writing page 9 and the ascending index lists
job 1 twice, at priorities 3 and 7. In descending order the job is missing.
With the journal in place, SQLite always recovered exactly one copy.

| SQLite 3.53.1 on Linux | Stops | Original file | Committed file |
| --- | ---: | ---: | ---: |
| Tie at either separator, both directions | 48 | 40 | 8 |
| Cross both separators, both directions | 26 | 22 | 4 |

Each restart checked the bytes, integrity and both scans. Independent
journal replay restored the original at all 38 stops with a published
journal and refused all 12 drafts. The Python test repeats the 13 stops
for a descending index and moves the key back through the opt-in call.
Run `make crash-test crash-verify bindings-test fault-test`.

The [engine](../src/update.rt) checks every entry against the table with
the [integer encoder](../writer/src/indexed.rt). A separator is a real
row between children. Reversing the index reverses only the priority.
Signed rowids still increase within a tie. The engine checks cell spans
and free space, including adjacent fragments left by successive SQLite
edits. Within one leaf it rewrites the key in place and reorders pointers.
On a crossing it repacks both endpoints. It checks the new image again
before journaling. A repeated edit writes nothing. SQLite itself can
advance the counter even for an unchanged index entry.

### When a leaf is full

Leave all 1,100 jobs in the file and repeat the same update. Page 9
has six bytes free. The new key needs seven, including its slot.
[The planner](../src/update.rt) promotes one key from page 9 into the
root and moves the old separator down to page 10. Page 11 gives up
job 1. All 1,100 jobs still fit in eleven pages.

The journal now covers pages 1, 3, 8, 9, 10 and 11. Detach it after
writing page 10 and a scan of the index counts **1,101 jobs**.
With the journal present, SQLite recovered all 1,100 at each stop.
[Replay the six writes](https://rattlesql.dev/coverage.html?cut=write-10#full-leaf)
or run `python3 transactions/priority.py` after `make crash-test` to check
the [eight recorded stops](../site/priority.json), including sync and journal deletion.

| SQLite 3.53.1 on Linux | Stops | Original file | Committed file |
| --- | ---: | ---: | ---: |
| Change a key in the root without moving it | 48 | 40 | 8 |
| Exchange it with a neighboring leaf key | 52 | 44 | 8 |
| Redistribute over the source and destination | 56 | 48 | 8 |
| Use a third leaf for the extra key | 15 | 13 | 2 |

Run `make crash-test crash-verify`. The [two-leaf cases](../transactions/test_index_update.py)
check both directions and signed rowid ties on ascending and descending indexes.
The [three-leaf case](../transactions/test_index_cross.py) also runs through
[Python](../bindings/test_experimental_update.py) in `make bindings-test`.
Every restart checks the whole file, both scans and integrity.

We adapted [Turso's balancing algorithm](../third_party/turso/README.md)
to an ordered sequence of two leaves and their separator. Each possible
separator stays out of both leaf totals. The root pays for its record,
two-byte slot and four-byte link. Given the encoded sizes, the
[`index_partition` contract](../wire/src/lib.rt) checks that all three
budgets fit exactly when the predicate succeeds. Run `make proof-wire mutation`
to see the checker reject an extra byte in the parent allowance.
In the 819-row test a nine-byte key leaves just enough space for the
ten-byte separator when the source has one byte free. With zero free
bytes the writer can now split the destination instead. The proof covers
the size arithmetic. Tests check the supplied sizes, ordering and page contents.

### Three leaves

[Move job 2,225](https://rattlesql.dev/coverage.html?jobs=1400&cut=synced#index-split)
from priority 7,448 to 3,773. It starts in the root of a 1,400-job index.
The first leaf has eight bytes free. The key needs ten. The second leaf
also has eight free bytes. The third leaf donates the last key to the root
and now has room. Move a key through each of the first two dividers.
Root entries 1,407, 1,816 and 2,224 separate the four leaves. The fourth
leaf stays byte-identical. Both writers finish with eleven pages.
The [test with an unrelated table](../transactions/test_index_update.py)
used twelve pages before the edit and needed thirteen on the previous
writer. It now stays at twelve.

The [planner](../src/update.rt) first tries each adjacent pair. It then
takes [Turso's three siblings](../third_party/turso/README.md), centering
the destination unless it sits at either edge. Two keys move up into
the parent. The planner chooses the feasible pair that moves the fewest
positions in total. A prefix sum counts each leaf record and its slot.
The [checked fit rule](../wire/src/lib.rt) charges an eight-byte header
per leaf and twelve bytes in the parent, plus the retained entries and
both promoted records with their slots and child links. `make mutation`
removes a two-byte slot. Rattle rejects the change at `index_triple.parent`.

[Delete job 1,900](https://rattlesql.dev/coverage.html?jobs=1699&cut=synced#index-split)
before moving job 2,634. That gives the third leaf ten extra bytes.
The fourth supplies the replacement for the original separator.
The writer changes seven pages in the 13-page file. The journal holds
seven old pages and takes 32,824 bytes. The writer waits for 16
acknowledgements through the final directory sync.

| Three-leaf process stops, both index directions | Stops | Original file | Committed file |
| --- | ---: | ---: | ---: |
| Destination at the left edge | 30 | 26 | 4 |
| Destination at the right edge | 30 | 26 | 4 |
| Middle destination, donor inside or outside | 62 | 54 | 8 |
| Separate donor in the 743-job file | 32 | 28 | 4 |
| Interrupt explicit rollback of seven writes | 24 | 24 | 0 |

### When the index grows

[Keep all 1,700 jobs](https://rattlesql.dev/coverage.html?cut=synced#index-split)
and move job 2,634 from priority 8,675 to 3,773. Each of the first three
leaves has eight free bytes. No leaf can take the extra ten-byte entry.
Both engines grow from thirteen pages to fourteen. The journal saves
the header, table page 7, root 8 and leaves 9 and 12. Page 14 has no
old bytes. After writing page 1 the header claims fourteen pages while
only thirteen exist. Even after sync, SQLite restores the original
thirteen if the journal survives. Run `python3 transactions/priority.py --split`
after `make crash-test` for [all 25 stops](../site/split.json) on these three queues.

| Additional process stops on SQLite 3.53.1 | Stops | Original file | Committed file |
| --- | ---: | ---: | ---: |
| Move a root key across a separator | 56 | 48 | 8 |
| Replace one root entry and redistribute across another | 30 | 26 | 4 |
| Split a destination for a key from another leaf | 60 | 52 | 8 |
| Split a child for its adjacent root key | 60 | 52 | 8 |
| Split when three leaves lack a single slot | 30 | 26 | 4 |
| Interrupt explicit rollback of a split | 88 | 88 | 0 |

In the [819-job tests](../transactions/test_index_update.py) the file
grows from nine pages to ten. A split keeps the old child on the left.
Its new sibling takes the next child link or the rightmost pointer.
If an exchange with the root would overfill the left child by one byte,
the first key of the right child replaces the separator. For a distant
move the last key of the left child replaces it. Undo restores pages
1, 4, 7, 8 and 9 before truncating. At 72 of the 88 rollback stops a
published journal remained. Replaying it over stdin returned every old byte.

Can a split be unavoidable even if we try three leaves? In the
[744-job test](../transactions/test_split_chain.py), each leaf entry costs
22 bytes. Three pages hold 555 entries. Moving the fourth separator to
the front leaves **556** to store, after allowing for the two separators.
Both writers grow from 14 to 15 pages. After RattleSQL splits the index,
SQLite moves another row onto page 15, tying its priority with a neighbor.
RattleSQL moves it back. Both engines agree on both scans at each step,
in ascending and descending indexes on the same inode.

Delete one row from the third leaf first. In the resulting 743-job file,
RattleSQL can keep all 14 pages by promoting two keys and changing a
third divider. SQLite can edit the donor leaf and RattleSQL can move the
job back on the same inode.

With 185 separators, two root records grow by a byte each on 42,279 rows.
On 42,280 rows three grow. Both parents fit exactly in 4,084 bytes after
the header. In each test, one byte less stops the edit before journaling.
The [append contract](../wire/src/lib.rt) accepts exactly the byte offset
at the end of a nonempty 4 KiB page image that can grow one page within
64 MiB. `make mutation` checks that accepting one more page violates
`index_append.limit`. The [file test](../transactions/test_update_limit.py)
grows 16,383 pages to 16,384. At the limit an append fails without
changing a byte, while a split can reuse page 16,384 if it is free.
This proof covers arithmetic. The editor and recovery still rely on tests.

### Reusing a free page

Drop an unrelated table before the [819-job split](../transactions/test_index_reuse.py).
The header now points to a single empty freelist trunk on page 10.
The writer clears the head and count and packs the right child into
page 10. The file stays at ten pages. The test fills the unused part of
the old page with `0xAB`. None of that stale payload survives in the new
leaf. All of it comes back on rollback. The journal saves six pages,
including the old trunk, and takes 28,720 bytes. Across 30 commit stops
and 22 more during explicit undo, SQLite kept four commits and restored
the exact input 48 times. A separate test keeps a live page after the trunk.

Drop two tables instead. Now the writer takes page 11 from the first
slot on page 10. The trunk stays in place with no more leaves. Seven
old pages go into the journal, including both free pages. Across both
index directions SQLite restored the input at 28 of 32 commit stops
and all 24 undo stops. It kept the new file at the other four.

In the 1,488-job test two consecutive splits take page 24, then the trunk
on page 23 without growing the file. With 2,976 jobs the writers make
different choices. RattleSQL follows Turso, taking the first pointer
and shifting the rest left. SQLite chooses a nearby page.

| Four splits on the same file | New children in order | Final size | Free pages left |
| --- | --- | ---: | ---: |
| RattleSQL | 43, 42, 41, 40 | 43 pages | 0 |
| SQLite 3.53.1 | 41, 42, 43, 40 | 43 pages | 0 |

Both scans and integrity agree after each move. A 4 KiB trunk holds
up to 1,022 pointers after its two header words. The [wire contract](../wire/src/lib.rt)
checks the exclusive end of the array. Allowing a 1,023rd pointer
fails `freelist_end.bounded` in `make mutation`. When adding a free page
the writer reserves the last six slots for compatibility with older SQLite.
The tests fill a head to 1,016 entries and check the link to the next trunk.

### When a page comes back

[Follow page 14](https://rattlesql.dev/coverage.html#page-reuse) through
two changes of priority. The first moves the only key on the last leaf to
the front of a 743-job queue. Page 13 absorbs the separator and the
writer frees page 14. The next job arrives at the now full page 10.
Its right half goes to page 14. The file stays at 56 KiB on the same inode.

| After | Leaves in key order | Entries per leaf | Keys in root 9 | Free page |
| --- | --- | --- | ---: | ---: |
| Setup | 10, 11, 12, 13, 14 | 184, 185, 185, 184, 1 | 4 | None |
| First move | 10, 11, 12, 13 | 185, 185, 185, 185 | 3 | 14 |
| Second move | 10, 14, 11, 12, 13 | 93, 92, 185, 185, 184 | 4 | None |

Run `make crash-test` to check the [replay](../site/reuse.json) in both
directions. To print it again run `python3 transactions/test_singleton.py --record`.
[These tests](../transactions/test_singleton.py) also cover three other outcomes.

* Leave all 744 jobs in place. Page 10 starts full, so the first edit
  uses the vacated page immediately without touching the freelist.
* Start with just two leaves and 185 jobs. All keys fit in root 6.
  Page 7 becomes a trunk listing page 8. The root number stays the same.
* Give page 13 one extra key. The two leaves on the right no longer fit
  on one page. The writer can still leave both free pages alone.

### Rotating five leaves

In the [745-job test](../transactions/test_singleton.py), moving the only
key on page 14 to page 10 leaves four full pages in the way. The largest
key on each full leaf rises into the root. Its old separator moves into
the next leaf. All five leaves keep their page numbers and counts. The
writer saves pages 1, 8, 9 and 10–14 in a 36,928-byte journal. Both
RattleSQL and SQLite keep pages 15 and 16 free. The previous writer used 16.

The [capacity check](../wire/src/lib.rt) runs on each final child and the
complete parent. It counts pointers, slots and records. With 8 bytes for
a leaf header and 12 for an interior header, `index_rotation` proves that
accepted totals fit in 4,096 bytes. Allowing 4,089 bytes on a child breaks
`index_rotation.child` in `make mutation`. The caller computes the totals.
Key order, child links and page ownership still need independent tests.

* In `test_chain_budget` a 187-key child uses exactly 4,088 bytes after
  the move. Widen one rowid by one byte and the writer uses page 16 to
  split instead. SQLite keeps both pages free in both cases.
* In `test_chain_parent` four new dividers add one byte each. At 42,181 jobs
  that takes the root from 4,080 to 4,084 bytes plus its header. RattleSQL
  stays at 426 pages. SQLite grows to 429, **12 KiB more on this input**.
  Start with one more byte in the root and RattleSQL refuses the move
  before journaling. It cannot add a third level.
* Six leaves would need nine writes. In `test_remote_split` the writer
  repairs the source pair and splits the destination. Both engines use
  page 18. Both this edit and the five-leaf rotation take eight writes
  and 17 acknowledgements. The tests also move a separator using a donor
  outside the four boundaries being rotated.

Across the singleton cases SQLite restored the exact input at 280 of
322 commit stops and kept the new file at 42. It restored the input at
all 238 explicit undo stops. Each reopen checks both scans and integrity.
Run `make crash-verify` for these cases and the INSERTs below.

### Draining a multi-page queue

Which job leaves the index when three priorities tie? In the
[355-job test](../transactions/test_delete_tree.py) the middle member
sits in the root. The writer takes the last entry of the left child
to replace it, preserving the child pointer. If the entry is too large
or would empty its leaf, the writer can try the right child. A one-byte
miss in both directions can still block the edit.

The table can keep its old upper bound when the maximum row disappears.
A full scan can miss an incorrect bound that hides a point lookup.
We check both sides of every divider. These deletes add 50 commit and
34 rollback stops across both index directions, plus 13 Python stops.

The [merge tests](../transactions/test_delete_merge.py) start with
negative IDs and a descending index. RattleSQL deletes 355 jobs,
including an entire middle table leaf. Five pages are now free. SQLite
puts the first job back. RattleSQL restores 354 more as the free count
falls from five to three, one and zero. Both scans agree after each
batch. The file keeps its inode and stays at 32 KiB.

In `test_two_roots`, removing job 186 leaves 185 jobs in each root.
RattleSQL returns all four children to the same freelist. One insert
can use all four again. The tests also shorten a three-child root,
rotate a key when a pair cannot merge and cross the last slot on a
trunk. They cover 234 commit and 170 rollback stops. Run
`make crash-test bindings-test`. The v0.3.2 preview accepts DELETE
only when both roots are leaves.

### Removing the middle job

A three-row queue contains priorities 3, 3 and 7 for jobs 1, 2 and 3.
`DELETE FROM tasks WHERE id=2` must remove exactly the second job, including
the right member of the tie. On main, the [preview](update.md#finish-a-job-on-main)
uses a two-column table and a single ordinary index. Here both
roots are leaves. The planner checks ownership and every (priority, id)
pair. It removes the row and
index entry by signed rowid, packs both pages and checks the rebuilt
trees before publishing a journal. The header and both roots change.
No page is freed and the file stays at 12,288 bytes.

[Native tests](../transactions/test_index_delete.py) stop a separate
process 12 times on the commit path and at eight more points during
explicit undo, for both ascending and descending indexes. A further
[12 process stops](../bindings/test_experimental_update.py) exercise
the Python call with its expected change counter. Compare both scans
with SQLite, run integrity checks and require the expected file bytes
after recovery. A peer commit before the writer obtains its lock must
also stop the delete. Run `make crash-test bindings-test`.

[The sector model](#power-loss-model) covers 80 cases including undo.
SQLite restored the original bytes in 78 and kept the deletion in two.
All 36 in-memory journal replays restored the original bytes.
[Fault injection](#failed-system-calls) adds 28 commit and 14 undo cases.
These checks reuse the existing commit protocol. They do not prove
that the SQL planner chooses the right row on arbitrary inputs.

### Draining and refilling a queue

What happens if a worker finishes the last job, loses the reply and
another writer reuses the same ID? In [test_lost_drain](../bindings/test_experimental_update.py)
a worker selects job 1 at priority 10. Its pipe closes after the table
write. The SDK refuses the path with the journal present. SQLite rolls
back both trees, restoring the original bytes. The worker checks the
job again and tries the DELETE a second time. Now the pipe closes just
after journal removal. Both calls reported `OutcomeUnknown`, but the
second deletion stuck.

SQLite puts a new job at the **same ID and priority**. The change counter
has advanced twice. The old decision gets `Stale` and the replacement
survives. Keep the counter from the read. A fresh token with an old
decision could delete the replacement. This guard assumes one stable
file and ordinary intervening commits. It cannot tell whether a worker
completed a task outside the database.

The [disposable queue](update.md#finish-a-job-on-main) used to refuse the
last DELETE. On main it retains both 4,096-byte roots, resetting the cell
count, first freeblock and fragment count to zero and the start of the
content area to 4,096. The [packer](../writer/src/lib.rt) clears unused
bytes on both pages. After SQLite empties a queue with secure deletion
off, undoing the next INSERT must restore even unused bytes.

Run `make crash-verify bindings-test power-test fault-test`. On Linux with
SQLite 3.53.1 the [two boundary cases](../transactions/test_index_delete.py)
each passed the following checks.

| Operation | Process stops | Modeled power cuts | Failed system calls |
| --- | ---: | ---: | ---: |
| Remove the last job | 52 | 80 | 42 |
| Refill an empty queue | 52 | 80 | 42 |

For each row the native tests cover 12 commit and eight undo stops in
each index direction. The Python call adds 12 commit stops with an
explicit change counter. The two lost replies above are separate.
Each power run restored the old file in 78 cases and kept the new one
in two. All 36 journal replays per operation restored the old bytes.

### Adding job 186

[Change the number of free pages](https://rattlesql.dev/coverage.html#root-split)
or [try the Python call](update.md#add-a-job-on-main) on a throwaway file.
The [fixture](../transactions/test_index_insert.py) fills index page 5
with 185 entries costing 22 bytes each. The table has room on page 4.
Inserting one job turns page 5 into an interior root. Its single key
appears between the 93 keys on the left and 92 on the right.

| Free before | File size | Left, right | Old pages saved | Journal bytes |
| ---: | ---: | --- | --- | ---: |
| 0 | 20 → 28 KiB | 6, 7 | 1, 4, 5 | 16,408 |
| 1 | 24 → 28 KiB | 6, 7 | 1, 4, 5, 6 | 20,512 |
| 2 | 28 → 28 KiB | 7, 6 | 1, 4, 5, 6, 7 | 24,616 |

The planner reserves both children together. With two free pages it takes
the first listed page, then the trunk itself. With four it takes two leaves
and saves the changed trunk too. Every old page needs an undo record,
even if it was free. For new pages the journal records the original file
length. Each append checks the new end. Two appends from 16,382 pages
reach 64 MiB. Starting at 16,383 pages leaves the original file untouched.

On SQLite 3.46.1 and 3.53.1 the four layouts in both directions gave
114 commit stops. SQLite restored the original bytes at 98, kept the new
file at 16 and restored the original at all 80 rollback stops. Regenerate
the [three site examples](../site/root.json) with
`python3 transactions/test_insert_replay.py --record`.

In `test_refill` (seed 10611) SQLite deletes 60 jobs from each of two
744-job queues. RattleSQL fills 80 of the gaps and SQLite fills 40.
Each insert preserves the inode. SQLite's forced index and table scans
and RattleSQL's physical index read match a separate SQLite file after
every commit. Existing index children can redistribute or split.
A duplicate rowid, a [conflicting priority](#one-job-per-priority) or a partial index prevents the insert.
A retry with an old change counter fails before journaling.

### One queue, two writers

Run `make queue-cycle` on Linux. The [test](../transactions/queue_cycle.py)
creates a table named `work list` and a priority index named `pick next`
in RattleSQL. SQLite edits that same file between batches. A separate
SQLite database receives the same changes through bound parameters.

| Stage | Jobs | File | Free pages |
| --- | ---: | ---: | ---: |
| First batch | 186 | 28 KiB | 0 |
| Grow both trees | 372 | 36 KiB | 0 |
| Finish every job | 0 | 36 KiB | 6 |
| Refill | 372 | 36 KiB | 0 |

After creation RattleSQL commits 557 inserts, five priority changes
and 372 deletes, one call at a time. SQLite commits five edits. We
check ties at zero and the maximum signed integer. A duplicate ticket
is rejected. The native parser refuses a NULL priority before the
NOT NULL constraint would run. Both refusals leave the file unchanged.

Twelve reopen checks give 48 comparisons through the Python SDK, including
full table and index reads. Each time we also check SQLite integrity,
the inode, counter and journal. A separate [long job](#changing-the-size-of-a-priority)
adds five checks and 15 comparisons. SQLite edits the priority again after
the second native move. Both fixtures passed with SQLite
3.46.1 and 3.53.1 using the fast transaction build and with SQLite 3.53.1
using the checked executable from `make queue-cycle`. The Python adapter remains
experimental and the SDK read-only.

### One job per priority

Can a second worker take a priority that moved out of a leaf? Run
`make queue-cycle` on Linux. RattleSQL creates a named two-column
queue with `CREATE UNIQUE INDEX`. The earlier writer refused this
schema. On main, an attempted duplicate leaves all 185 jobs and the
entire file unchanged. A free priority lets job 186 split both roots.

The promoted priority still belongs to its job. RattleSQL refuses to
give it to another ticket. SQLite then moves the original owner to a
different priority. RattleSQL takes the freed value and deletes its
new owner. SQLite claims it again. After a third refusal the next
insert succeeds with a free value. The [test](../transactions/queue_cycle.py)
checks the file, two scans and an equality lookup on ten reopens.

The [index tests](../transactions/test_index_unique.py) also widen
zero to the smallest signed integer, splitting a UNIQUE index in
both directions. SQLite recovery covers 28 commit and 18 undo stops.
A self assignment is a no-op. A different ticket with the same
priority fails, even if the key is in the root. Run
`make writer-fast-test crash-test power-test fault-test`.

For existing queues the writer accepts an explicit single-column
BINARY index in either direction. It also recognizes SQLite's one
implicit index on a two-column table declared with `INTEGER PRIMARY KEY`
and an `INT` or `INTEGER` priority, optionally NOT NULL, with
`UNIQUE` on that column or `UNIQUE(priority)` on the table.
The [fresh writer](../writer/README.md#start-an-indexed-queue) needs
an explicit index. All priority keys must be integers. Composite
constraints, conflict policies and partial indexes remain outside
these cases. UPDATE refuses a possible incoming foreign key.

### Refilling a queue with descriptions

Can a worker finish a long job and enqueue another without growing the
file? Run `make queue-cycle` on Linux. RattleSQL creates a queue with
185 empty descriptions, one ticket per priority and both roots full.
A duplicate priority leaves all 12 KiB intact. The next attempt inserts
a new priority and 9,010 bytes of UTF-8. The two roots each need two
children. The description needs two overflow pages. All six pages
must have different owners.

SQLite moves the new job. RattleSQL moves it back, deletes it and
reuses both pages for the reversed text. SQLite moves it again.
RattleSQL drains all 186 jobs, freeing six pages. SQLite takes two
for one long job. RattleSQL takes the other four as it adds the 185
short jobs back. The file stays at 36 KiB after the first split.
With SQLite 3.53.1, [the cycle](../transactions/queue_cycle.py) checks
11 snapshots over 375 native and three SQLite edits after creation.
Compare the full rows, covering scan, lookup and integrity. Replacing
the last 🧰 with 🧱 passes both the covering scan and `integrity_check`.

Run `make crash-test bindings-test`. The [description tests](../transactions/test_insert_overflow.py)
compare whole files with SQLite at 13 lengths. With an eight-byte
priority the last local description fits at 4,048 bytes. One more
byte needs another page. Both links in the long example split a UTF-8
character. Check append and reuse in both index directions, then
grow both roots with zero, three, six or eight free pages. In
[another split](../transactions/test_table_root.py), 2,606 bytes of
the new record stay local. Two adjacent leaves become four while both
outer leaves stay unchanged. Together these tests interrupt 149 commit
and 101 undo steps. The Python preview also checks 24 stops for a
description that spills onto twelve pages.

### Mixed queue edits

The [mixed run](../transactions/queue_cycle.py) in `make queue-cycle`
starts with 190 jobs and a UNIQUE priority index. Keep several long
descriptions live while changing priorities, deleting and refilling
in random ticket order. Seed 670 also generates NULL descriptions,
quotes, newlines and UTF-8 that crosses page boundaries. SQLite
performs every ninth edit. The Python SDK and SQLite 3.53.1 each
read the table and the named index at the start and after every edit.
Compare each answer with a separate SQLite database that received
the same values through bound parameters. In each index direction
we checked 480 native edits, 60 SQLite edits and 541 snapshots.
At `d49fa37` the SDK needed a redundant `WHERE priority IS NOT NULL`.
The [ordered index walk](indexes.md#all-jobs-in-priority-order) now
reads the whole queue without that filter.

### Six queue edits since M54

Run these commands from a checkout with the fast toolchain installed.

```sh
git worktree add --detach ../queue-m54 cf6fc92
RATTLE_HOME="$PWD/.local/toolchain" make -C ../queue-m54 .local/transactions
make .local/transactions
python3 transactions/compare_updates.py ../queue-m54/.local/transactions --queue-growth
```

The [comparison](../transactions/compare_updates.py) resets the same
inode before every attempt. Try adding a fourth leaf by append and
reuse, deleting a long job, splitting a UNIQUE index and inserting
a long job by append and reuse. The M54 writer refused each edit
without changing a byte. On Linux the current fast writer committed
all six 20 times each. SQLite 3.53.1 agreed on typed rows, both scans,
integrity, file length and free page counts. The test also checks
exactly which pages the native writer changed.

### From empty to 372 jobs

In `make bindings-test`, [test_grow_from_empty](../bindings/test_experimental_update.py)
starts with a SQLite table and an ordinary priority index. It adds 372 jobs
using RattleSQL, all with nine-byte rowids and only 17 priorities.
The v0.3.2 preview stops at job 178. On main these are the changes on disk.

| Jobs | Table leaves | Index leaves | File |
| ---: | ---: | ---: | ---: |
| 0–177 | root | root | 12 KiB |
| 178–185 | 2 | root | 20 KiB |
| 186–354 | 2 | 2 | 28 KiB |
| 355–371 | 3 | 2 | 32 KiB |
| 372 | 3 | 3 | 36 KiB |

SQLite adds job 373 at the front of a tie. RattleSQL moves it across
both index dividers. Eleven reopens check both scans, the next job,
root layouts, counters, file identity and SQLite integrity.

**Both roots full at once.** Start at rowid `2**49` instead. Each rowid
takes eight bytes and each job costs 22 bytes including the slot in
each tree. Job 186 needs four child pages. The original roots keep their
page numbers. The table children each get 93 jobs. The index leaves get
93 and 92 entries, with the remaining entry in the root.
[Tests](../transactions/test_table_root.py) cover 308 commit and 214
rollback stops for the two first-split cases. With no free pages the
[power model](#power-loss-model) tries all lengths from three through
seven pages. A damaged fourth allocation, a non-NULL rowid placeholder
or a bound hiding a key stops the insert before journaling.

**Who created the file?** Run `make update-preview` for a second route.
[RattleSQL creates](../transactions/update_demo.py) a table named
`work list` and an index named `pick next`. The initial 185 jobs and
the next insert are separate images in the [script recovery test](../transactions/test_batch.py).
SQLite inserts a job into the committed file. RattleSQL changes its
priority, deletes another job and puts it back. Both engines read 187
jobs in 28 KiB. The ordinary SDK still cannot write. The experiment
only creates a fresh file, with no DDL against an existing database.

### When the table leaf is full

Change just the requested rowid and priority in the [Python example](update.md#add-a-job-on-main)
to `{base-1},{base}`. The 23-byte record now belongs on page 3, where
only 17 bytes remain. The v0.3.2 preview refuses the edit before journaling.
On main, RattleSQL and SQLite both turn the 177 and 8 rows into two
leaves of 93 and reuse the two free pages to grow the index. The file
stays at 28 KiB.

The difference between the two trees matters. Page 2 copies the new
maximum left rowid, `base+91`, while the row stays on page 3. Index page 5
takes a complete key out of a child. Dropping the table row or leaving
a duplicate index entry would break one of the two scans.
The [planner](../src/update.rt) accounts for cell bytes and two-byte slots,
checks the old bounds and keeps the existing child links. Both leaves
must be nonempty children of the same table root. The writer takes
the next leaf, or the preceding one at the right edge. A split needs
room for another child link in the root.

**What happens at 355 jobs?** In the [Python test](../bindings/test_experimental_update.py)
`test_both_table_leaves_full`, pages 3 and 4 each hold 177 jobs.
v0.3.2 refuses the insert. On main, RattleSQL and SQLite 3.53.1 both
keep all 355 jobs on three leaves holding 133, 133 and 89 rows.
Index leaf 6 grew from 184 to 185 entries without a split.
With no free pages both appended page 8. With a single free trunk it reused
page 8 instead. With a trunk and one free leaf it reused page 9 and kept
page 8 as the trunk. In each case both scans agreed and `integrity_check` passed.

Run `make crash-test bindings-test`. The [insert tests](../transactions/test_index_insert.py)
exercise both index directions with zero, one, two or four free pages.
Across 130 commit stops and 96 rollback stops, SQLite recovers the
reference bytes or the committed image. A subsequent SQLite insert
and changes on either side of the divider preserve both scans.
The [Python test](../bindings/test_experimental_update.py) also checks
all 17 stops with a surviving freelist trunk. The third leaf adds 92 commit
and 68 rollback stops. Rotate an index divider during that split and
the writer changes nine pages. Python tests all 18 stops on that path.

**What happens at 532 jobs?** Three leaves hold 177 full-width jobs
each. [The previous writer](https://github.com/RattleSQL/RattleSQL/tree/cf6fc92445c935acc1ca943d95ddf6ea6bbda21c55cdffe3dbed962299d1433f)
refused the next insert. On main, adding the smallest ticket splits
the first two leaves into three. Page 10 is new but comes before page
5 in ticket order. The four leaves hold 133, 133, 89 and 177 jobs.
Inserting at the other end with two free pages instead takes page 11
from the freelist and keeps page 10 as its trunk.

Run `make crash-test power-test fault-test`. With SQLite 3.53.1,
[test_fourth_table_leaf](../transactions/test_index_insert.py) checks
both index directions at 66 commit and 50 undo stops. Alternating
ends fills all four leaves with 708 jobs. Four duplicate tickets leave
the file untouched. SQLite then removes a boundary ticket. Inserting
in the middle and refilling that ticket gives 709 jobs. Both engines
agree on the table and index after each edit. A
[second test](../transactions/test_table_root.py) moves a stale upper
bound onto a new leaf and lets SQLite refill it.

**Can both trees grow together?** Start 371 jobs at rowid `2**49 - 4`.
The first four rowids save one byte each in the table. The left leaf
fits 186 jobs exactly. Both index leaves hold 185 entries plus a real
entry in the root. Add a job just before the first. The writer reserves
two pages together, one per tree. It puts 140, 139 and 93 jobs on the
table leaves. The index has 93, 92 and 185 entries in its leaves and
two in its root. A single reservation prevents the trees from taking the
same free page or extending the file at the same offset.

With zero to three free pages and both index directions, the tests cover
138 commit and 104 rollback stops. SQLite adds job 373 on each result.
See the separate
[power cuts](#power-loss-model) and [injected failures](#failed-system-calls).

### Accounting for every page

A live overflow page can begin with the same eight zero bytes as an
empty trunk. Before taking or returning a page the writer walks the
schema, tables, indexes, overflow chains and freelist. Each page must
appear exactly once and every chain must end after the expected payload.
This includes keys in index dividers and tables declared WITHOUT ROWID.

In the [36-page test](../transactions/test_index_ownership.py) the writer
takes page 36 from trunk 35. Eleven two-page overflow chains survive.
SQLite restored the input at 14 of 16 commit stops and all 12 undo
stops. The other two kept the commit. A separate wide UNIQUE index spills
even its separator. The tests reject early and late terminators and
duplicate links before creating a journal. This ownership walk assumes
a trusted input and does not validate all record contents.

### Alternating writers

In `test_sqlite_between_moves` (seed 71853, SQLite 3.53.1), SQLite and
RattleSQL alternate on four files across all seven integer widths.
SQLite made 56 edits and RattleSQL made all 232. Both scans and
`integrity_check` agreed after every commit. Layouts can vary by SQLite version.

We replayed each edit on a copy of the
[previous writer's](https://github.com/RattleSQL/RattleSQL/tree/9e080b8b54b0b8a9a903116bceb4f446be5c651161c67dadb95f82b7f3889f33)
input before letting that writer continue. The new writer matched
SQLite on all 232 previous successes. These include raising job −891
from the smallest signed 64-bit integer to the largest, moving it
from root 25 into leaf 26 of a descending index.

To repeat the [comparison](../transactions/compare_updates.py), save the
earlier build's `bazel-bin/transactions/transactions` from `make crash-verify` outside that
checkout. From the current checkout run the following commands with the
saved executable as the last argument.

```sh
make crash-verify
RATTLESQL_TX=bazel-bin/transactions/transactions python3 transactions/compare_updates.py /path/to/previous/transactions
```

Only the earlier writer advances the sequence between SQLite edits.
The comparison checks the candidate's table values, both scans and
integrity against a separate SQLite update. Losing a supported edit fails
the run.

### Six edits with free pages or empty leaves

Add `--reuse` to the command above for six inputs chosen to exercise
allocation and release. On SQLite 3.53.1 the [current writer](https://github.com/RattleSQL/RattleSQL/tree/bef0a6d037178ec43415815ee3d5e734fac896374691f24f774357c47423a464)
and M24 both completed 20 commits on each input. Only the 745-job
move changed which pages the writer touched. It leaves one more page
available for the next split. Neither writer changed the size of the file.

| 745 jobs | Pages changed | Free at end | Median |
| --- | --- | ---: | ---: |
| M24 | 1, 8, 9, 10, 13, 14, 15, 16 | 1 | 25.46 ms |
| Five-leaf rotation | 1, 8, 9, 10, 11, 12, 13, 14 | 2 | 23.19 ms |

The same six comparisons on SQLite 3.46.1 produced identical page
counts and write sets. Times above use the checked binaries pinned
to one CPU on a busy host. We alternated which ran first and timed the
Python call, including process startup, locks and syncs. Restoring each
input and checking integrity and scans were outside the timer. Use the
page counts to compare these small samples. Timing varies with host load.

#### Before five-leaf rotation

The [M21 writer](https://github.com/RattleSQL/RattleSQL/tree/d56faeaa2059a3bd22d7474fe99c6ea15f76960067bcac6b43416f7e8ce28538)
accepted the empty trunk. It refused the other five without changing
the file. The [M24 writer](https://github.com/RattleSQL/RattleSQL/tree/54ababc140f76c5557793ab996c96c8f1c5b59912cff46df860cdd67dd449761)
committed all six without growing or replacing any file. Each result
matched SQLite on both scans and passed `integrity_check`. Repeating
the comparison on SQLite 3.46.1 gave the same page counts and outcomes
as SQLite 3.53.1.

| Edit | File pages | Pages changed | Free before | Free after, RattleSQL / SQLite | Median |
| --- | ---: | ---: | ---: | ---: | ---: |
| Take an empty trunk | 10 | 6 | 1 | 0 / 0 | 5.82 ms |
| Take a listed leaf | 11 | 7 | 2 | 1 / 1 | 7.90 ms |
| Merge two leaves | 14 | 6 | 0 | 1 / 1 | 5.30 ms |
| Collapse into the root | 8 | 5 | 0 | 2 / 2 | 4.08 ms |
| Repair and split | 16 | 8 | 2 | 1 / 2 | 5.33 ms |
| Take a leaf among unrelated trees | 36 | 7 | 2 | 1 / 1 | 6.02 ms |

We restored the same input before each call and alternated the order of
the two checked writers for 20 rounds per edit. Timings include starting
the child through its last sync. File preparation and verification are
outside the timer. M21 took 5.31 ms on the empty trunk.
These are small samples on a shared host running other tests. Use them
to estimate the cost of a call. They cannot establish a speedup.

The run used CPU 4 of an Intel Xeon Platinum 8370C on Linux 6.18.64,
Python 3.12.14 and SQLite 3.53.1. The new transaction executable had
SHA-256 `7b37bf516292124de17838559c21996a005c1cc2249820a301feb518db4938b0`.

The measured workload uses one non-unique BINARY index on one integer-affinity column,
all keys stored as integers, and schema format 4. The v0.3.1 preview
requires one index leaf. Main also accepts a root above nonempty leaves.
A split needs space in the parent and auto-vacuum off. It can append
one leaf on a file without free pages or [reuse a free page](#reusing-a-free-page).
Moving the last key out of a leaf can [merge two children](#when-a-page-comes-back).
Allocation and release require auto-vacuum off. Root splits,
deeper indexes and virtual tables during reuse remain unsupported. The other refusals
above still apply. This assumes a trusted disposable file.

Run `make cursor-demo` to watch three jobs move. A SQLite cursor, a
reserved writer and a writer with a live journal each get priority.
RattleSQL returns busy immediately. After SQLite commits, the same
connection sees both changes on its cached query. The [lock tests](../transactions/test_existing.py)
also change the file while the child waits. The child rechecks the inode,
link count, sidecars and change counter under its exclusive lock before
planning the update. It leaves a peer's commit in place.

### A Python queue

The SDK matched SQLite on **625 reads across 120 priority changes**.
The [drain and refill example](#draining-and-refilling-a-queue) adds
48 reads across 15 alternating commits, outside the timings below.
The [guide](update.md) keeps this opt-in experiment separate from the
released SDK. Run `make update-preview` to extract the [example](../transactions/update_demo.py)
and check its archive, small example and larger queues. It publishes nothing.

The first queue starts at 12,288 bytes and moves one job back and forth.
Each larger test repeats one edit on twenty fresh copies. Five SDK reads
before the first change and after each commit check values, types, column
names, ordering, an empty result and indexed access against a separate
SQLite file. All five final file sizes match SQLite.

| Queue | Commits | SDK reads | Median | 95th percentile |
| --- | ---: | ---: | ---: | ---: |
| 100 jobs, alternating priorities | 40 | 205 | 6.10 ms | 13.65 ms |
| 1,100 jobs, full destination | 20 | 105 | 7.06 ms | 10.15 ms |
| 1,400 jobs, three leaves | 20 | 105 | 7.79 ms | 25.16 ms |
| 1,699 jobs, separate donor | 20 | 105 | 8.23 ms | 12.66 ms |
| 1,700 jobs, index split | 20 | 105 | 8.34 ms | 13.85 ms |

Does avoiding a split save time? In a second run we alternated which
writer went first on identical inputs. Each made twenty commits per
queue. Moving the dividers saved 4,096 bytes in two files. It also
meant one extra database write for the separate donor and two extra
old pages in its journal. The medians show no clear speed gain on
the two queues where a split went away.

| Jobs | Final pages, previous → current | Pages written | Median, previous → current |
| ---: | ---: | ---: | ---: |
| 1,400 | 12 → 11 | 6 → 6 | 6.91 → 7.05 ms |
| 1,699 | 14 → 13 | 6 → 7 | 6.77 → 6.87 ms |
| 1,700 | 14 → 14 | 6 → 6 | 9.30 → 7.35 ms |

Use the [same command as above](#alternating-writers) with `--queues`
and a checked [M20 writer](https://github.com/RattleSQL/RattleSQL/tree/15dde15fb88af4fe3047af7c2cb1b7e376c3f0a7ad0b06fdb78d17292ed4a426).
The [M21 writer](https://github.com/RattleSQL/RattleSQL/tree/bd4f77dca5325b854f749b09edf7fef6b45104e93e29b870238b1956144937e6)
had SHA-256 `5378e613f638af9b7bccfdfca4c444f822366e8f4aff62cb9ad6893fff3a8b24`.
Both runs used CPU 4 on a shared Linux 6.18.64 host with an Intel Xeon
Platinum 8370C, Python 3.12.14 and SQLite 3.53.1. Timings include child
startup, locking, commit and sync. They exclude preparing files and
tokens, SQLite reference updates and checking results.

On the 100-job queue the [Linux probe](../tools/peak.c) measured peak
resident memory in three additional child processes at 1,440, 1,444 and
2,540 KiB. This excludes the Python application.

### When a commit returns busy

One SQLite process holds a read transaction. Another runs `BEGIN IMMEDIATE`,
changes a rank and tries to commit with a zero timeout. The commit returns
busy. The transaction stays open. Here is what the
[lock tests](../transactions/test_existing.py) observed on Linux with SQLite
3.46.1 and 3.53.1 in DELETE journal mode.

| SQLite writer | Existing reader | New SQLite reader | Competing Rattle writer |
| --- | --- | --- | --- |
| RESERVED | Old rows | Old rows | Busy |
| PENDING after failed commit | Old rows | Busy | Busy |
| Reader releases, writer still PENDING | Closed | Blocked by pending byte | Busy |
| Writer retries commit | Closed | Updated rows | Old plan refused as stale |
| Writer rolls back instead | Closed | Old rows | Original plan can commit |

The controller probes the actual lock bytes while both SQLite processes
are paused. It starts a Rattle contender before the journal appears,
so the lock test reaches the kernel. A later open would reject the
sidecar first. The contender cannot change a byte of either file.

Now give SQLite and RattleSQL one read lock each. After the first
failed commit, kill either reader. SQLite retries the same transaction
and gets `SQLITE_BUSY` again. The survivor still reads the original
rows and index entries. Once it exits, SQLite can commit or roll back.

What if the SQLite writer dies too? In this small fixture the writer
never acquired an exclusive lock. The database is unchanged and the
first eight journal bytes are zero. SQLite reads the old rows and
leaves the journal in place. The RattleSQL CLI refuses the path, and
the waiting RattleSQL writer checks again for a journal after taking
the lock. Neither changes either file.

Run `make crash-verify` to reproduce all three outcomes. In the last
case SQLite reapplies the lost edit in a new transaction. The resulting
file matches an uninterrupted commit byte for byte. The public reader
still requires a closed snapshot.

On a separate disposable copy, `make bindings-test bindings-node` checks
that Python and Node return `RSQL_OPEN` without calling column or row
callbacks. SQLite retries the update from rank 50 to 51. Both drivers
then read the closed file and its byte image. With a cutoff of 50, the
highest eligible rank now belongs to Europa at 40. The
[Chinook test](../bindings/README.md#stop-and-retry-a-query) repeats the
blocked commit with an artist and album edit.

### Holding a read lock

A [Rattle reader](../transactions/src/shared.rt) holds an indexed table
open while a SQLite writer changes a rank. SQLite can start its write.
It cannot finish a commit until the reader lets go.

The reader opens one read-only descriptor in the private test directory.
It takes a read lock on the pending byte, locks all 510 shared bytes,
then releases the pending byte. A waiting writer can now block new
readers. The test probes both ends of the shared range and kills a
reader to check that the kernel releases it.

Under the lock, the reader refuses **any** journal, WAL or shared-memory
sidecar before the first query. It reads the complete file, verifies the
canonical table and index, then queries both from memory. After SQLite’s
commit returns busy, it reads the file again through the same descriptor
and checks that every byte and both query results stayed the same.
SQLite can retry or roll back after the final acknowledgement.

For a split or collapse, the reader opens before the change and takes
its lock after commit. It sees the new rows and index twice. Both writers
get a busy error until the reader exits. A change in unused space on
either index child prevents the reader from returning any rows.

Run `make crash-verify` on Linux x86-64. The [tests](../transactions/test_existing.py)
passed with SQLite 3.46.1 and 3.53.1, including a writer that dies between
the reader’s open and lock. Only SQLite recovers that hot journal. The
experiment accepts a single 4 KiB-page schema up to 1 MiB and assumes
no one replaces paths. The CLI and drivers still require closed snapshots.
[WAL replay](wal.md) is a separate offline experiment.

### Why is the writer busy after COMMIT?

A SQLite reader fetches 91 rows from an index and commits its read
transaction. Python reports `in_transaction == False`. The next
RattleSQL write still gets **database busy**. Closing the cursor
lets the same write proceed.

Interrupting the scan also works, unless the transaction is still open.
In both cases the next fetch reports `SQLITE_INTERRUPT`. Inside an explicit
`BEGIN`, the writer still gets `database busy` until the reader rolls back.

Run `make cursor-demo` on Linux to compare eight cases.

| Reader state | What frees the writer |
| --- | --- |
| Two scans in progress | Fetch the remaining rows from both |
| COMMIT returned with one unfinished scan | Close the cursor |
| Scan finished inside BEGIN | End the transaction with ROLLBACK |
| Standalone scan interrupted | Fetch until SQLite reports the interruption |
| Scan interrupted inside BEGIN | Roll back the read transaction after the interruption |
| Two processes scanning, one interrupted | Finish the second scan |
| One reader killed mid-scan, another still scanning | Finish the surviving scan |
| Last active reader killed mid-scan | The operating system releases its lock |

In the two-process interruption case each process reads 91 index entries. After the first
scan is cancelled, a second write attempt still gets `database busy`.
The other process reads the rest of the original entries and leaves
its connection open. The writer can now proceed. After the crashes
and recovery, that same connection sees the new index on its next scan.

### When a reader dies

Two SQLite processes each read 91 index entries. The RattleSQL writer
gets `database busy`. Run `make cursor-demo` to change which reader
releases its lock first.

- **kill-first** sends SIGKILL to one reader. The writer is still busy.
  The survivor reads every remaining key before the retry succeeds.
- **kill-last** finishes one scan first. The writer is still busy until
  SIGKILL stops the remaining reader. The first connection stays open.

The [experiment](../transactions/cursor_resize.py) checks that a busy
attempt leaves the database unchanged and no journal behind. Once the
reader lets go, it kills the writer after database sync. The same SQLite
connection rolls the change back. Then it repeats the write and kills
the writer just after journal deletion.

| Index change | Killed before commit | Killed after commit |
| --- | --- | --- |
| Insert one item and split the root | 185 rows on 5 pages | 186 rows on 7 pages |
| Delete it and merge the leaves | 186 rows on 7 pages | 185 rows on 5 pages |

SQLite 3.46.1 and 3.53.1 gave the same results. An authorizer counts
SELECT preparations to check reuse of both the table and index scans.
A third cached statement checks the highest rank
among the new entries. Only row 186 qualifies. Its rank appears after
the split commits and disappears after the merge commits.
The test compares every row, index entry and database byte with separate
recovery and uninterrupted commit runs on disposable files.

`make bindings-test bindings-node` checks the 32 closed snapshots through
Python and Node, by path and by byte image. Each driver reads across the
key promoted into the index root and the last page of results.
`lag(rank)` and `lead(rank)` check the neighbors across page boundaries,
including the missing neighbor after the final row. The public drivers
remain read-only and never open the live file.

### Taking turns with SQLite

[One test](../transactions/test_mixed.py) keeps a SQLite connection open
for 12 pairs of commits. Each engine changes a rank and a two-byte text
field in turn. After each commit the same SQLite connection reads the
table and covering index with cached statements and runs `integrity_check`.
Its `data_version` must change after every external commit.

The first read after each write asks which item has the highest rank
at or below 50. SQLite moves item 1 to rank 51, so item −1 wins at 40.
RattleSQL moves item 1 back to 50. An authorizer checks that SQLite
uses the same prepared statement through all 24 changes.

SQLite writes its library version at header offset 96. The locked edit
path accepts a 3.x version in those four bytes if the rest of the file
matches the rebuilt image exactly. The journal must preserve the original
version. A second test kills the writer after updating the header, after
the index, after database sync and after journal deletion. SQLite and
RattleSQL must agree on every byte, including that version field.
Python and Node read the four recovered snapshots by path and by byte image.
Only the committed change brings item 1 back under the cutoff.

Both tests passed with SQLite 3.46.1 and 3.53.1. Run `make crash-verify`
with the desired Python SQLite library. The two processes write in turn.
A SQLite delete that leaves a different free-space layout is rejected.

What if SQLite commits while the other writer is waiting? The
[rank race](../transactions/test_existing.py) keeps the file size
unchanged. Both stale requests fail before creating a journal.
Retrying with the new version raises item 2 to rank 45, preserving
SQLite’s change to item 1. Item 2 now wins under the same cutoff.

### When the table and index disagree

Run `make rank-demo` on Linux. Kill the writer after syncing the database,
then kill recovery after it restores the table but before it restores
the index. On an isolated copy without its journal, SQLite 3.53.1 gives
**two different answers** to the same question.

```sql
SELECT id, max(rank) FILTER (WHERE rank <= 50)
FROM items INDEXED BY by_rank WHERE rank >= 0;
```

The index picks item 2 at rank 45. Replace `INDEXED BY by_rank` with
`NOT INDEXED` and the table picks item −1 at rank 40. The copy fails
`integrity_check`. Both drivers refuse to open the original hot journal pair.

With the journal kept alongside the database, SQLite recovery and
RattleSQL receipt replay agree on every byte, including SQLite’s version
in the header. The pairs below show the winning item ID and rank.

| Process killed after | SQLite | RattleSQL | After retry |
| --- | --- | --- | --- |
| Database sync | (−1, 40) | (−1, 40) | (2, 45) |
| Table restored during recovery | (−1, 40) | (−1, 40) | (2, 45) |
| Journal deletion | (2, 45) | (2, 45) | (2, 45) |

The [experiment](../transactions/rank_race.py) checks two stale write
requests and rejects an old receipt at each stop. A repeated retry writes
no pages. Run `make crash-verify bindings-test bindings-node` for the CLI,
Python and installed Node package on 12 closed snapshots.

If SQLite recovers the journal inside a read transaction, the retry stays
busy until the transaction ends. If SQLite then commits rank 46 instead,
the old retry fails even though the change counter matches the expected
commit. The database keeps rank 46.

The [resize test](../transactions/test_existing.py) repeats the busy
retry with 185 and 186 entries. The hardest stop comes halfway through
undoing a deletion. The index root points to two pages that the writer
already truncated. SQLite restores both before the first read. The retry
returns busy until the reader releases its lock, then shrinks the file from
seven pages to five. In the opposite direction it grows to seven again.
With SQLite 3.46.1 and 3.53.1, both directions matched a clean commit
byte for byte. Run `make crash-verify` with either Python SQLite library.

### Restart without the original rows

Before creating the journal the writer gives the controller two 64-bit
checksums. One covers the entire old file, the other the proposed one.
The controller keeps these, the change counter and the edits. The
[checksum loop](../transactions/src/receipt.rt) comes from Turso. These
values travel over the control pipe and never enter the SQLite file.

After a crash, RattleSQL uses unchanged pages in the database and old
pages in the journal to [reconstruct](../transactions/src/journal.rt)
the original image in memory. It checks the first sum, decodes the rows,
reapplies the edits in memory and checks the second sum. It validates the
entire journal against that plan before restoring a single byte.

[Tests](../transactions/test_receipt.py) kill both the writer and recovery
at every checkpoint from receipt onward, including resizing in both directions.
They compare three independent copies using this path, the supplied-row
path and SQLite. A changed byte outside SQLite’s sparse checksum fails
the receipt check. Without a journal a mixed file is rejected. A complete
new file looks exactly like a commit, so only the checksums and change
counter can identify which complete state survived.

Run `python3 transactions/sequence.py --from-file` after `make crash-test`.
With the checked binaries, seed 1949 and SQLite 3.53.1, the [same workload](#a-thousand-transactions-on-one-file)
matched again across all 512 restarts.

The controller must retain the receipt and edits. These checksums can
detect accidental errors in trusted fixtures. They provide no authentication.

On the [index split and collapse](#when-the-index-outgrows-its-root),
`make crash-verify` checks 25 stops during commit, 20 during recovery
and 45 during retry. A repeated retry must leave exactly the bytes of one
successful commit. When truncation removes both children, altering either
saved child causes recovery to refuse before writing anything.

`make power-test` also checks receipt recovery on the same 520 simulated
index cases. The released CLI and bindings stay read-only.

## The lost reply

`make retry-demo` inserts a single flight log and kills the writer before
it can reply. The [two runs](../transactions/retry.py) leave byte-identical
database files. Only one still has a journal. SQLite 3.53.1 opens one copy
of each interrupted state. RattleSQL retries the request on another copy.

| Kill after | SQLite finds | Pages restored | Pages rewritten | SQLite after retry |
| --- | --- | ---: | ---: | --- |
| Database sync | No entry | 3 | 3 | One entry |
| Journal deletion | One entry | 0 | 0 | One entry |

The retry holds one exclusive lock. If there is a journal it recovers the
old state first. It checks the old file and intended edits against the
receipt before reapplying them. If the new file already matches, it syncs
the directory again and acknowledges the commit without rewriting the file.
The harness injects EIO and ENOSPC on that sync. Both return an uncertain
outcome. Another retry can confirm the commit.

This works only with the matching receipt, expected counter and supported
fixture. A later transaction advancing the counter makes the receipt stale.
There is no persistent request history. The experiment cannot guarantee
exactly-once delivery to an application.

## Kill SQLite instead

`make reverse-demo` uses Linux’s `libsqlite3.so.0` to open a fresh RattleSQL
image. SQLite runs the two updates in one transaction. A separate
[worker](../transactions/reverse.py) calls SQLite’s public
[cache flush](https://sqlite.org/c3ref/db_cacheflush.html) API to push
uncommitted pages to the file. It stops at a pipe after each update,
flush and commit. The parent sends SIGKILL and waits for the process to die.

With SQLite 3.46.1 writing, the first flush wrote Titan’s page and the
second wrote Europa’s. SQLite left two journal segments with separate
checksum seeds and 512-byte header sectors. RattleSQL and SQLite 3.53.1
recovered separate copies. All five database files matched byte for byte.

The [parser](../transactions/src/native.rt) validates each segment before
writing any page. It checks alignment, page numbers, record counts, the
original size, checksums and the old bytes. A final disabled segment must
never justify a changed page. Rattle checks the next header offset is a
multiple of the sector size in the half-open range from the record end
to one sector past it. This experiment accepts at most 64 KiB of journal,
512 to 4,096-byte power-of-two sectors and only the original four-page
account layout. It does not handle a super-journal or WAL.

The [demo](../transactions/reverse.py) also kills RattleSQL after it
restores Titan but before it restores Europa. A standalone copy passes
`integrity_check` with 70 + 70 credits. Reopening with the journal
brings the total back to 100. [Try](https://rattlesql.dev/?cut=rollback#crash) the
second crash and restart recovery yourself.

### Replay a captured journal

The experimental `journal-image` command reads two big-endian 32-bit byte
counts, then the database and DELETE journal on stdin. It emits the restored
image on stdout. It opens no paths and needs no old copy, edit plan or receipt.
It validates all segments and checksums before replaying published records,
discards growth and requires a published backup for every missing page.
It checks records in a final disabled segment but never applies them.

Run `make crash-test crash-verify`. [The test](../transactions/test_journal_image.py)
kills SQLite after one flush, two flushes and growth at each power-of-two
page size from 512 through 65,536 bytes. With SQLite 3.46.1 writing, all 24 images
matched SQLite 3.53.1 recovery byte for byte and passed integrity checks. Three reads per image returned the
same typed values and order across an indexed table and a WITHOUT ROWID table
(72 comparisons, 120 rows). Separate cases restart a partial replay and
restore three missing pages. Repacking the two published segments of a 4 KiB
capture for eight sector sizes gave the same bytes in both engines. Changing
a padding byte before the second header made RattleSQL refuse all eight.

Use only complete, trusted pairs from a single transaction. SQLite checksums
sample bytes and cannot identify a foreign pair or a whole missing segment.
The adapter requires whole database pages, positive published record counts,
power-of-two sectors from 512 through 65,536 bytes and at most 64 MiB each
for the database and result. The journal has the same limit except for a
single published segment with 4 KiB pages and sectors. It can hold the
4,096-byte header and all 16,384 records of 4,104 bytes each. The
[full-size DELETE](../transactions/test_delete_overflow.py) saves all
67,244,032 journal bytes before a stop at database sync. SQLite and
in-memory replay must both restore the original 64 MiB file exactly.
WAL and super-journals are outside this experiment. The on-disk recovery
restrictions above still apply.

## A thousand transactions on one file

Run `make sequence-test` to replay 1,024 batches on the same database.
The [generator](../transactions/sequence.py) varies signed rowids, unique
ranks, UTF-8 text and overflow sizes. A separate in-memory SQLite database
executes the same edits as parameterized SQL. It commits or rolls back
according to the chosen crash point. After each batch both readers scan
the table and index, SQLite runs `integrity_check` and the harness checks
the change counter, file size and inode. A rollback must restore every byte.

With seed 1949, SQLite 3.53.1 and the checked executables, the run attempted
2,769 edits. The file grew 133 times and shrank 113 times.

| Outcome | Batches |
| --- | ---: |
| Committed and acknowledged | 256 |
| Committed, writer killed before acknowledgement | 64 |
| Explicit rollback | 128 |
| Rejected by a constraint | 128 |
| Rolled back after a crash | 448 |

Of the 512 interrupted batches, 64 lost a second process during recovery.
SQLite and RattleSQL restarted on independent copies of each interrupted
state. All 512 pairs matched byte for byte. The controller knew which
operations had been attempted. It never retried an unacknowledged commit.

### Repeated index splits

What happens when a table keeps gaining and losing the one row that
forces an index split? With eight-byte rowids and ranks, adding row 186
turns the root into a parent with two children. Adding row 372 to a
larger fixture requires a third child. Each run shuffles the initial
ranks and varies the inserted row’s position in both trees.

| Rows | Database pages | Index leaves |
| --- | --- | --- |
| 185 to 186 | 5 to 7 | 1 to 2 |
| 371 to 372 | 8 to 9 | 2 to 3 |

For each boundary we ran 1,024 batches with supplied rows and another
1,024 with receipts. Each run committed 160 extensions and 160 shrinks
on one file. SQLite and RattleSQL recovered identical bytes on all
2,048 restarts across the four runs. Each run also rejected 128 batches
that tried to reuse an occupied rank after a valid edit.

Reproduce with SQLite 3.53.1, seed 1949 and the checked binaries.
These fixtures rebuild complete images in memory before writing changed pages.

```sh
make crash-verify
export RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions
for n in 185 371; do
  python3 transactions/sequence.py --index-boundary "$n"
  python3 transactions/sequence.py --index-boundary "$n" --from-file
done
```

### 100 seeds

We ran seeds 0 through 99 twice with the checked binaries and SQLite 3.53.1.
Each seed starts a fresh file and runs 1,024 batches. In the first run the
controller [supplied the rows](https://github.com/RattleSQL/RattleSQL/commit/88e9289).
In the second, the writer [read them under lock](https://github.com/RattleSQL/RattleSQL/commit/eeb98e0)
and recovery used receipts. Both runs used the same workloads.

| Per run | Count |
| --- | ---: |
| Batches | 102,400 |
| Attempted edits | 274,614 |
| Commits | 32,000 |
| Commits with a lost reply | 6,400 |
| Growth / shrink | 12,426 / 11,647 |
| Process kills, including during recovery | 57,600 |
| Byte-identical restarts | 51,200 / 51,200 |

The 6,400 lost replies are included in the 32,000 commits. Each restart
compares SQLite with RattleSQL on two copies of the same interrupted file.
These counts cover one indexed schema and the generator’s chosen stops.

To reproduce with the checked executables or change the seed, run

```sh
make crash-verify
RATTLESQL_BIN=bazel-bin/rattlesql RATTLESQL_TX=bazel-bin/transactions/transactions \
    python3 transactions/sequence.py --seed 1949 --steps 1024
```

To run all 100 seeds, use `--seed 0 --seeds 100 --steps 1024`. Add
`--from-file` to exercise receipt recovery or `--json` to export the
combined counters. The first failure prints the seed and batch number
needed to reproduce it.
