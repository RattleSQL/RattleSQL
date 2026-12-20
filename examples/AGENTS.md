# Executable examples

`make demo` runs [demo.py](demo.py) and illustrates how a physical NULL becomes a logical primary key.
Generate a temporary file with SQLite, close it, then invoke the selected RattleSQL binary.

- Keep output deterministic and runnable offline after setup. Honor `RATTLESQL_BIN` and fail on CLI errors.
- After a CLI change, run the example and reconcile the [README transcript](../README.md).
  Put assertions in [tests](../tests/AGENTS.md). Keep the demo small enough to understand in one read.
- `moons.py` builds the same closed snapshot for the CLI and the offline preview. Use exclusive
  creation. Keep `lookup.py`, `lookup.js` and `../bindings/lookup.c` aligned. Run `make demo bindings-preview`
  and verify [the guide](preview.md) from a freshly extracted archive.
- If the example's lesson changes, replace the explanation here and in the README together.
