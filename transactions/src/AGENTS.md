# Single-writer fixture

Use [images](../../writer/src/lib.rt) for the fixture and replacement pages. This process accepts no
database path. Keep it out of the CLI and bindings. It runs in a private temporary directory on Linux.

- Create fresh files for transfers. Recovery is limited to the exact known fixture and its journal.
  Keep complete SQL scripts in a fresh fixture only. Accept two scripts, build both images through
  `//writer:scripts` and validate before creating any file. Rebuild that plan on recovery.
  Use one canonical index layout across fresh images, supplied rows, locked edits and shared reads.
  Test both directions in test_index_resize_and_retry, test_shared_index_resize and test_index_resize_on_one_inode.
  For existing indexed fixtures, require a single-link regular file and exact canonical image.
  Decode edits with Database::from_image on bytes from the locked descriptor. Rebuild the canonical
  table and index and compare the whole input before journaling. Keep the supplied-row plan as an oracle.
  After SQLite commits, allow only a 3.x writer version at offset 96 to differ from the rebuilt file.
  Journal the actual four bytes, never the canonical zeros. Verify both readers via test_mixed.py.
  Recheck sidecars under the exclusive lock. A SQLite peer may commit or die after open but before
  lock. Validate the starting counter, reject rollover and cover stale writers in test_existing.py.
  Changes::plan visits every page in either image and passes full-page equality to wire::journal_action.
  Keep the order (save, write). A truncated page needs a backup even when no write targets it.
  During rollback, restore pages and undo growth before syncing. Never truncate a live input as cleanup.
  Validate every record before the first write. Hold SQLite-compatible locks. Closing a second handle
  can silently release every POSIX lock on that inode. Test contention from a separate process.
- [update.rt](update.rt) plans only from locked bytes after rechecking identity, sidecars and the change counter.
  Allow one validated integer index up to two levels. Refuse other dependencies. Compare unindexed same-width
  edits byte for byte with SQLite. For index moves check both scans, integrity and untouched pages. Journal
  changed old pages only. Check growth with wire::index_append. On reuse save the full preimage of every
  changed trunk and leaf, even for pages cleared in the same edit. Verify offsets and counts in faults.py.
  For INSERT apply the shared allocation first. Validate both trees and read back the full row
  before journaling. A covering scan misses a changed description. See test_wrong_tail.
  For DELETE remove the row from both trees. Release all retired pages together, preserving the
  original file length. Journal even cleared leaves. Check test_delete_merge.py and test_table_root.py
  before changing page counts. Only UPDATE can report unchanged.
- The [shared reader](shared.rt) must acquire the pending byte before the shared range and
  release only the pending byte before reading. Check sidecars under lock, never recover.
  Both reads use the one read-only descriptor. Keep this mode out of the CLI and drivers.
- Log every changed existing page, including page 1. Publish only the first magic byte after syncing
  the draft. A multi-byte activation can leave a torn header. Keep the zero and one-byte cases.
  A disabled draft can have zero holes before its first sync. Check surviving sectors against the
  original database and reject any mismatch. A published journal always needs every record.
  Sync the published journal and directory before writing any database page.
- Keep the journal until the database sync succeeds. Preserve it on errors. Distinguish a failure after
  unlink from a rollback. Count a process death and a storage failure as different experiments.
- For restart from an edit receipt, assemble the old image in memory. Check the receipt, regenerate
  both canonical images and validate the full journal before editing the database. The two Turso
  checksums detect accidental errors only. Never trust a receipt from an untrusted source.
- `recover` must never apply new edits. Only explicit `retry` can reapply an interrupted commit.
  Keep one lock through recovery and retry, check the restored bytes and refuse other generations.
  A matching committed image still needs a directory sync before a retry can report success.
- SQLite can start a new journal segment after each cache flush. Honor the on-disk sector size and
  per-segment seed. Reject any changed page not covered by a published segment. Exercise the reverse demo.
  Keep plan-free `journal-image` on trusted paired bytes over stdin. It cannot detect every missing
  record. Never use it to authorize an in-place repair. Run test_journal_image with both builds.
- [WAL replay](wal.rt) takes framed bytes on stdin. Keep it separate from live database opens.
  Stop at the first invalid frame and never publish pending offsets without a commit. Validate both
  checksum byte orders. Only tolerate a mismatched base length with an exact page 1 and size
  at a valid commit. Recheck the final length. Run `make wal-checkpoint` on growth and shrink.
  Preserve the native receipt loop and run `python3 tools/turso.py` after checksum edits.
- [The model adapter](model.rt) runs wire::crash_byte over three images on stdin. Keep it independent
  of recovery and restricted to test fixtures. Never use the expected model output to repair an image.
- Update [the protocol](../../docs/transactions.md) and [the harness](../crash.py) when changing ordering,
  journal format or checkpoints. Run `make crash-verify` with both checked executables.
