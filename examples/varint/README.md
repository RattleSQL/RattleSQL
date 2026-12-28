# Two ways to misread a SQLite integer

The ninth byte contributes eight bits. Masking its high bit turns the rowid −1
into −129. A second bug leaves the cursor on a terminator. The first value
still looks right, but the next read returns zero instead of 42.

Copy this directory as `varint/` into a Bazel workspace with the Rattle rules
available as `@rattle`. Run from the workspace root on x86-64 Linux.

```sh
bazel build //varint
python3 varint/check.py
```

The first command prepares the compiler and library dependencies. The second
runs Bazel with `--nofetch`. It checks the original, runs it, then builds each
broken copy separately and requires a failure on the named clause. Supply a
Bazel wrapper as the first argument if needed. No database or SQL engine is needed.
Use it under [MIT](../../LICENSE) or [Apache 2.0](../../LICENSE-APACHE).

The three lines give success, unsigned value and next offset. Nine FF bytes
encode all 64 bits set. The last two reads share the buffer `81 00 2a`.

```text
true 18446744073709551615 9
true 128 2
true 42 3
Rejected by ninth.decode
Rejected by first.decode
```

The [relation](specs/Lib.antt) constrains both value and cursor.
The [prefix theorem](proofs/Lib.antt) allows unrelated bytes outside
the consumed interval to change. The printing harness is unconfined.
Only the positive build runs here. In RattleSQL, `make counterexample`
also runs the deliberately broken readers without proofs on disposable inputs.
