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

For one stop, run `python3 transactions/crash.py --cut debit --json` after the build.
The [harness](../transactions/crash.py) checks the complete results, including the
BLOBs. A disabled journal may remain after SQLite opens the file. The CLI
rejects any sidecar, so in that case we check the identical standalone copy.
Use `make crash-test` for the contention and failure tests, or `make crash-verify`
to run them with checked executables. The ordering is tested empirically.
The experiment does not establish a proof of transaction atomicity.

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
   with disabled magic and the before-images of pages 1, 3 and 4. Sync it.
2. Publish the [header](https://sqlite.org/fileformat2.html#the_rollback_journal)
   with the record count. Sync the journal and directory before touching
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
