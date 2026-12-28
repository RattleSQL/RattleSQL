# Nine bytes, one proof

[Try the two failures](https://rattlesql.dev/#proof) · [Contract](../wire/src/lib.rt) ·
[Mathematical model](../wire/specs/Lib.antt) · [Suffix theorem](../wire/proofs/Lib.antt)

SQLite stores integers of different widths next to each other. To read the next field you need both
the value of the current integer and the exact offset where it ends. A decoder that gets either wrong can
return a perfectly plausible row for a key that never existed.

## Replay both failures

On a [supported machine](../CONTRIBUTING.md), run `make counterexample`. This first checks the real
RattleSQL executable. For each fault the [runner](../tools/mutation.py) changes one expression in
a temporary copy, requires Rattle to reject the matching clause, then compiles the broken copy with
proofs explicitly disabled. It compares the two executables on fixed inputs, checks their outputs and
discards the copy. The inputs below are human-selected witnesses. A checker diagnostic is a separate result.

### The row that never existed

SQLite creates a one-row table with `id INTEGER PRIMARY KEY` and stores `(-1, 'Titan')`.
The signed key −1 is nine bytes of `ff`. The first eight each contribute seven bits. Byte nine contributes
all eight. Clearing its top bit subtracts 128, so the broken reader interprets the key as −129.

```diff
- (true, append(prefix, bytes[start], true), start + 1)
+ (true, append(prefix, bytes[start] & 127, true), start + 1)
```

| Executable | `SELECT id, name FROM moons WHERE id = -129` |
| --- | --- |
| SQLite | No rows |
| Checked RattleSQL | No rows |
| Mutated RattleSQL | `[-129,"Titan"]` |

The checker rejects `ninth.decode`. The storage code converts the unsigned output to a signed rowid.
Reading a correct key does not by itself prove that a search visits the right leaf.

### A value-only test passes

The bytes `81 00 2a` encode **128, 42**. The first integer ends at offset 1, so the next read must start
at offset 2. Leaving the cursor on the terminator still returns 128. Now the next integer is **0**.

```diff
- if b < 128 { return (true, value, start + 1); }
+ if b < 128 { return (true, value, start); }
```

The checker rejects the ordinary stages' decode clauses. The runner requires `first.decode` specifically.
Try the healthy binary directly with the starting offset as the last argument.

```console
$ bazel-bin/rattlesql --varint 81002a 0
{"value":128,"next":2}
$ bazel-bin/rattlesql --varint 81002a 2
{"value":42,"next":3}
$ bazel-bin/rattlesql --varint 81002a 1
{"value":0,"next":2}
$ bazel-bin/rattlesql --varint 8180
{"value":null,"next":2}
```

The byte inspector reports unsigned values as JSON numbers. Use a parser with exact 64-bit integer support.
A null value means the input ran out. Storage callers receive an error on that path.

## What is checked

The [production adapter](../src/format.rt) sends every payload length, rowid, interior key, record header
size and serial tag to `wire::varint`. Its contract has no precondition on the slice or initial cursor.
The mathematical relation `Decodes` works over lists and natural numbers. It starts with eight ordinary
positions left and prefix zero.

| Condition | Outcome |
| --- | --- |
| Already at or beyond the end | Failure, cursor unchanged, internal value zero |
| Ordinary byte below 128 | Return 128 × prefix + byte and advance one |
| Ordinary continuation byte | Continue with 128 × prefix + (byte mod 128) and advance one |
| Ninth byte | Return 256 × prefix + byte and advance one |

Each continuation decrements the remaining ordinary positions. By the ninth position the prefix has at most
56 bits. The implementation specializes the eight ordinary stages with a macro. Each stage checks the
slice bound before indexing and proves the numeric bound required by its successor. The finite call chain
makes termination explicit. A truncated prefix consumes the available continuation bytes and stops at EOF.

The [same_prefix theorem](../wire/proofs/Lib.antt) relates two arbitrary inputs. If the first succeeds
and the second contains the same bytes in the consumed interval, the second must succeed with the same
value and cursor. Both the preceding and following bytes may differ.

This follows [SQLite's varint decoding rule](https://sqlite.org/fileformat2.html#b_tree_pages).
The decoder accepts nonminimal encodings. For example, nine `80` bytes decode to 128.
[Turso at our pinned revision](https://github.com/tursodatabase/turso/blob/e716c4d73a63fcca51961b8ecdc1e6e8678685fb/core/storage/sqlite3_ondisk.rs#L1339-L1386)
rejects nine-byte forms whose top eight value bits are zero. Canonicality and database integrity are
separate from decoding. The theorem makes no claim of equivalence on corrupt files.

## Reproduction and scope

- `make proof-wire` checks the storage crate and the suffix theorem.
- `make verify` checks the full executable and compares it with SQLite on real files.
- `make mutation` checks the decoder and other rules, including a one-byte error in [overflow arithmetic](measurements.md#overflow-arithmetic).
- `make varint-case` builds a [standalone decoder](../examples/varint/README.md). The usual compiler
  and Foundation Preview 4 both returned offsets 9, 2 and 3 and rejected the two altered copies on
  `ninth.decode` and `first.decode`. The second edit affects the shared stage macro.
- `make counterexample` checks that package and replays the two decoder failures in the full reader. See `.local/mutation-*.log` for diagnostics.

The contracts are subject to [Rattle's trusted base](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md).
The fast build skips proofs. The proof covers varint decoding. SQL, the caller's interpretation of those
integers, system I/O and the browser illustration are outside this functional guarantee.
