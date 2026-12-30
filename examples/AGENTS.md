# Executable examples

`make demo` runs [demo.py](demo.py) and illustrates how a physical NULL becomes a logical primary key.
Generate a temporary file with SQLite, close it, then invoke the selected RattleSQL binary.

- Keep output deterministic and runnable offline after setup. Honor `RATTLESQL_BIN` and fail on CLI errors.
- After a CLI change, run the example and reconcile the [README transcript](../README.md).
  Put assertions in [tests](../tests/AGENTS.md). Keep the demo small enough to understand in one read.
- `moons.py` builds the same closed snapshot for the CLI and the offline preview. Use exclusive
  creation. Keep `lookup.py`, `lookup.js` and `../bindings/lookup.c` aligned. Run `make demo preview`
  and verify [the guide](preview.md) from a freshly extracted archive.
- `snapshot.py` is also the installed `rattlesql-snapshot` SQLite client. Keep the source in read-only mode and use a new private
  output directory for every call. Set journal mode only on the destination. Never delete source
  sidecars. Run `make snapshot-demo` and the refusal tests in [test_snapshot.py](../tests/test_snapshot.py).
- Keep [music.py](music.py) and [music.ts](music.ts) on the frozen catalogue SQL and parameters.
  Use `make music` to compile the TypeScript consumer and compare both examples with SQLite.
- Keep [best_trial.py](best_trial.py) a thin wrapper around the [installed command](../bindings/rattlesql/study.py).
  Check exact names and feasible ties with `make optuna-report`. The ORM omits a final sort key.
