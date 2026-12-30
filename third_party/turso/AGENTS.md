# Pinned Turso excerpts

[README.md](README.md) identifies the original integer and lexer helpers and overflow fixtures.
[tools/turso.py](../../tools/turso.py) owns the exact commit, paths and extraction boundaries.

- Compare with `python3 tools/turso.py` when changing a pin, copied code in [filter.rt](../../src/filter.rt),
  [scalar.rt](../../src/scalar.rt), [group.rt](../../src/group.rt), [function.rt](../../src/function.rt), [record.rt](../../src/record.rt), [token.rt](../../src/token.rt), [sql.rt](../../src/sql.rt), [sort.rt](../../src/sort.rt), [turso.rt](../../wire/src/turso.rt)
  [encode.rt](../../writer/src/encode.rt), [integer.rt](../../writer/src/integer.rt), [receipt.rt](../../transactions/src/receipt.rt) or fixture SQL. Preserve [the license](LICENSE.md).
- The SQL files contain setup only. SQLite creates the records. The [overflow](../../tests/test_turso.py) and [index](../../tests/test_index.py) suites
  compare fields using supported queries. Do not claim coverage of Turso's full SQL suite.
- If an excerpt needs adaptation, document what changed and why. Adjust the comparison to preserve the
  original reference and test the new behavior. Keep provenance details in the README, not a second pin here.

Run `make test` after updating excerpts. Recheck the executable when compiled code changes.
