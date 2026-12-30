# Process crash experiment

Read the [protocol](../docs/transactions.md) before changing a boundary. [The writer](src/AGENTS.md)
owns all Rattle journal and database writes. [The harness](crash.py) owns observation and SIGKILL.

- [The Python experiment](experimental.py) uses a separate writer process on a disposable file. Never open
  the inode in the parent to check the token. That could release the caller's locks. Keep ambiguous exits
  distinct from refusals and leave recovery to SQLite. Run `make bindings-test update-preview`.
  In update_demo.lifecycle keep both scans, next-job lookup and busy retries on one inode. A peer can
  refill an empty queue with an identical row. Keep the counter from the read, including on a lost reply.
  Extend the fault and power fixtures with every new operation. Check both commit and undo.
  Run `make queue-cycle` for a fresh schema, SQLite handoffs and reuse. Compare with a separate
  parameterized control after each batch. Each call commits one row.
- In [the WAL experiment](wal_capture.py), SQLite alone creates the live pair. Capture from
  another process at an acknowledged stop. Compare raw checkpoint bytes before checking a
  separate rollback-mode copy in the CLI. For [pinned readers](wal_readers.py), check both
  checkpoint counts and busy results. A full backfill can still block restart. Compare the entire
  live result at each read mark. Run `make wal-demo wal-readers crash-verify` and preserve WAL refusals.
  Keep the [last-byte replay](../site/wal.json) tied to the three runs in `make wal-counterexample`.
  The broken image must match the prior commit at the exact boundary and agree at both neighbors.
- For [checkpoint stops](wal_checkpoint.py), install VFS hooks only in the SQLite worker.
  Confirm a clean run first. Verify the database inode, write offset, length, actual byte prefix
  and intact log at every stop. Run `make wal-checkpoint` and record both SQLite versions.
- In [the reverse case](reverse.py), the system SQLite library alone writes the journal. Use an exclusive
  new file and its public C API. Check both the flushed and still-cached states. Record both SQLite versions.
  For notes, verify changed data pages and a published journal before checking refusal at the flushed stop.
  Leave this journal to SQLite. Compare the complete file after recovery in test_notes_resize.
  Keep the notes_retry DROP control compact. Overflow reuse can invalidate the detached freelist
  and hide the wrong default behind an integrity error. Check test_notes_driver_retry.
- Keep [SDK upgrade fixtures](upgrade_cases.py) independent across consumers. Check raw controls on
  separate SQLite-only copies. Reopen with SQLite only after checking both files for changes.
  For a blocked catalogue commit, require SQLITE_BUSY with the transaction open before killing
  the child. Keep the cold journal beside the unchanged database until both drivers refuse the
  path on their private copies. Only SQLite retries. Compare with the clean commit on all 16 reads.
  Keep WAL locks in the child. Test live paths only, including a zero-byte WAL. Test the WAL-mode
  byte image only after SQLite closes and removes both sidecars. In transition_music compare detached
  SQLite controls with and without the WAL before and after TRUNCATE and regrowth. Keep the converter open
  across both busy returns. Ending a read transaction need not release the connection lock. Run make preview-upgrade.
  For a WAL spill, check the edit bytes and absence of commit markers in the appended frames.
  Compare complete checkpoint bytes before opening any backup in a driver. Run make wal-catalogue.
  In retry_run, keep the first reader pinned until the peer dies. Check its old view, a fresh backup
  and a separate restart. For takeover, check the initial reader again after the new commit. A busy
  TRUNCATE checkpoint alone cannot establish that the original reader still sees its old version.
  For PASSIVE, verify the two frame page numbers. At 1/2 compare the entire base with the original
  for a repeated page and with first-commit replay for distinct pages. Counts alone cannot distinguish them.
  For damaged logs after PASSIVE, pair each copy with the actual stopped database, without shared memory.
  Compute the expected first commit independently from the pre-checkpoint file and saved first log.
  For WAL reuse, verify the salt change and untouched old tail, then compare replay with the valid
  prefix alone and with its final byte missing. Keep the original crash cases independent.
  With multiple commits, save the previous log before the next edit. A short final frame must restore
  that last complete commit, which can differ from the checkpoint on disk.
  Check the intended commit separately from byte agreement. For savepoints, retain both the eight-page
  fixture and three-page diagnostic. Cross-replay captures with tools/wal_cross.py on version differences.
- Run each independent workload in a fresh TemporaryDirectory. Never pass a user database. Signal only the child the test
  launched, while it is blocked at a verified checkpoint. Require exit by SIGKILL, a deadline and cleanup.
- Preserve the original journal for SQLite. Inspect a copy of the database alone as a negative control.
  Give Rattle its own copy before SQLite opens the original. Never open and close a second database
  descriptor while a test holds a POSIX lock. Even a read-only assertion can unlock the first descriptor.
  Check complete row pairs as well as integrity. A half transfer still passes integrity_check.
- In [the cursor experiment](cursor_resize.py), open the byte probe before SQLite and close it last.
  A fresh descriptor between cursor release and retry can mask a leaked lock. Keep SELECT preparation
  counts for both scans and WINNER across both crash points in `make cursor-demo`.
  Require SQLITE_INTERRUPT on the pending fetch. Inside BEGIN, retry before rollback to check that
  the transaction still blocks writes. Outside BEGIN, retry without explicitly closing the cursor.
  In peer mode keep the process open after draining its scan. Verify the original tail before retry and
  the entire new index after commit. Use pipe acknowledgements rather than timing assumptions.
  For kill-first and kill-last, verify both scan heads before SIGKILL and check busy with just
  one reader. Never close the surviving connection to free its lock. Test both resize directions.
  Keep batches.CUTOFF as the first read in test_mixed to exercise restart through a cached statement.
  Send only closed snapshots to the drivers.
- For [rollback lock transitions](test_existing.py), probe the reserved and pending bytes
  between process acknowledgements. Start a waiting contender before journal creation
  to reach the lock attempt. Check both commit retry and rollback against an uncontended copy.
  When killing a reader, require a second SQLITE_BUSY in the same SQLite transaction before
  releasing the survivor. If the writer also dies, keep the cold journal for SQLite to reuse.
  Run test_existing.Existing with -k pending and check both reader orders.
  Test both SQLite and Rattle readers. The shared case needs the same rows and index keys
  before and after the failed commit. Probe both ends of the shared range and release on death.
- Capture [offline replays](capture.py) after SIGKILL and before any recovery. Bundle only the disposable
  bytes, observations, license and [standard library reader](replay.py). Keep it independent of the build
  tree. Reuse sql_crash.queue_edits for the descending merge. Only the detached undo-3 and undo-6
  controls may fail as malformed. Check the restored bytes against uninterrupted recovery.
  Run `make crash-replay crash-test` and check that omitting either journal changes the result.
- Keep [the shrink witness](shrink.py) to one overflow page. If its missing link points to zero,
  integrity_check still passes. Verify the actual text, full file bytes and [recording](../site/flight.json)
  with `make crash-counterexample`. The harness accepts `--json` after the two binary paths for recording.
  Only replay the deliberate mutation on the disposable fixture after checking the failed shrink clause.
- Run `make fault-test` for syscall changes. Check the baseline strace against the protocol before
  changing the expected file, offset or ordinal. For index resizes account for unchanged pages
  two and four. In update_faults check every prefix. Count the changed trunk separately from its free
  leaf. Count journal records below the old EOF, even for a reused child. Check undo-size for up to
  four appended pages. Keep site/root.json tied to test_insert_replay.py. Verify injection.
- `make power-test` enumerates a finite model. Keep an incorrect ordering that loses credits as a
  negative control. Revisit atomic sector size, checkpoints and sync assumptions when changing write order.
  For the flight log, vary persisted length separately from page bytes. Cover extension, truncation
  and undo in each direction. Reuse sql_crash.index_resize for index splits. Check up to nine persisted
  pages, including zero-filled extensions. Count repeated states separately from distinct images. Send only
  input images and flags to the wire model. For individual edits only SQLite recovers files. Check the raw bytes
  and replay every published journal in memory, including a file with its old header and an untrimmed tail.
- Check [indexed batches](test_batch.py) against independent parameterized SQL. Test inserts and deletes
  that change file length. Compare index entries and page counts as well as rows after both recovery paths.
- For SQL index growth, check writes to both new children. For collapse, verify both undo records
  after truncation. Replay commit and recovery stops in test_sql_index_split_and_collapse.
  Compare reversed typed inputs and receipt recovery to both SQL images in all 520 modeled resize cases.
  Capture the receipt from a clean rollback before corrupting any copy. Reject altered child records before undo.
  Preseed each existing-file replay with the original bytes. Check the same inode across successive commits,
  and test padding changes on both index children before enabling a new path.
  Check each index page independently in test_promoted_rank_and_leaf_edits. A leaf edit can skip page three.
- Run `make crash-sql` when changing the SQL fixture. Keep the table scan and covering query separate
  on the journal-free copy. They must disagree between page writes and agree after either recovery.
- [Sequences](sequence.py) keep a single inode across batches. Preserve independent SQLite transactions
  and compare bytes after every interruption. Choose checkpoints that the generated edits guarantee.
  For --index-boundary keep full-width even keys in the base population and one transient odd key.
  Check both layouts with test_repeated_index_resizes and keep the default seed history unchanged.
  A table root or index can stay unchanged. Run `make sequence-test` and retain the failing seed and step.
- Check the `--from-file` path without sending the starting rows. A receipt must be acknowledged
  before journal creation. Use [test_receipt.py](test_receipt.py) to compare both restart paths with
  SQLite, including a missing log before and after all pages have changed. Keep that distinction.
- In [the rank race](rank_race.py) compare receipt replay bytes before SQLite opens that copy.
  Keep the detached negative control separate. Offer drivers only paths for hot files and both sources
  after recovery. Run make rank-demo and test_retry_after_sqlite_recovery for the held reader.
- A new operation needs a checkpoint, an expected state and a regression on each side of the commit point.
  Keep the command output, public examples and the recovery contract in sync.
- Keep [queue inputs](priority.py) in update_demo. Compare [eight kills](../site/priority.json) and
  [three larger queues](../site/split.json) with `make crash-test`. An outside donor adds a ninth cut. Review
  `python3 transactions/priority.py --json` with and without `--split` before replacing them. A growing file
  can claim an unwritten page. Inspect its raw length before reopening with the journal.
- Regenerate [one crash](../site/transfer.json) with `python3 transactions/crash.py --json` and
  [two crashes](../site/rollback.json) with `python3 transactions/reverse.py --json` after reviewing
  changes against SQLite. Keep the step labels and explanations in site/crash.js aligned.
- Run `make crash-test` for fast iteration and `make crash-verify` for both checked binaries. Only AnTT belongs
  in proofs/. Review negative evidence as carefully as the success path when adding new claims.
