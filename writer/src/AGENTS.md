# File construction

- Keep layout in the images library and argument handling in main.rt. Both the items CLI and accounts
  fixture use Table. A change to one should exercise the other. The fixture needs separate leaf pages.
- Parse fresh-image scripts with the engine tokenizer in [script.rt](script.rt). Require explicit integer
  keys and check INSERT targets and column order. Reconstruct DDL from quoted names in the image library.
  Never store raw script text. Test embedded quotes, a late failure and SQLite edits in [test_script.py](../test_script.py).
- Apply mutations in script order. Enforce each constraint before the next statement can hide a violation.
  Track index existence separately from the uniqueness set. For CREATE INDEX sort ties by signed rowid,
  including promoted entries. DESC reverses only the declared key. Preserve explicit ASC in stored SQL.
  For integer pairs preserve NOT NULL when present. Share integer_record with live INSERT.
  Test both directions, signed ties and the 177/178 and 185/186 splits in test_queue.
  Check all surviving ranks at CREATE UNIQUE INDEX and each new rank
  thereafter. Bind CHECK, index targets and edits to the declared columns. Rebuild quoted DDL in indexed.rt.
  Preserve the presence of CHECK independently of uniqueness. Enforce it on edits and encoding only
  when declared. Only the exact items fixture with its CHECK gets the original unquoted DDL.
  Check test_notes and test_missing_check_cannot_be_reused_as_canonical in the two suites.
  Distinguish an absent key from a key storing NULL. Keep sorted encoding separate from these checks.
- Capture both scripts in the transaction plan. Build the before-image before running any edits.
  The second script accepts DML only. Check both copies of the change counter in test_batch.py.
- Keep indexed items and their covering keys in signed integer order. Page three is reserved for
  the index before allocating overflow. Check table and index columns with SQLite and `--index`.
  Exercise both edges of each signed integer width and the zero/one constant tags.
- Recheck [Turso's encoder](encode.rt) with `python3 tools/turso.py` on edits. Route every varint through
  `put` to check its value and exact length with the wire decoder. This is a runtime check.
- Compare rowids as signed integers before encoding. The primary key alias takes a NULL serial type.
  Use UTF-8 byte lengths for serial types. Check varint boundaries against SQLite with `make writer-test`.
- Page offsets include the 100-byte database header on page one. Cell pointers take two bytes each.
  Keep the capacity contract in sync with the append path. Test exact fits and the next byte.
- Allocate at EOF using wire::local_payload and four-byte overflow links. In queue_row, offset zero
  holds the first temporary page. Keep it distinct from no page. Test a partial tail and an exact multiple.
  Only the transaction planner maps temporary page numbers to its shared allocation.
- Keep page two as the table root. Every interior cell contains a left page number and that subtree’s
  maximum signed key. Store the rightmost pointer in the header. Test both sides of a separator.
- For fresh index builds promote a complete rank/rowid pair exactly once. Never copy a table separator
  rule into an index. Append leaves after table and overflow pages, then refresh the database size.
  Test 185/186 and 371/372 full-width pairs. Keep indexed_image and canonical SQL byte-identical.
  Shared reads and receipt edits rebuild every page, including all child padding, under lock.
- Use packed_index_root_leaf only for a root that cannot have children. Dropping the last key
  there clears the page. Keep packed_index strict for moves and splits between child pages.
