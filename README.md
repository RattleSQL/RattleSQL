# RattleSQL

An experimental, read-only **SQLite database engine written in [Rattle](https://github.com/anthropics/rattle)**.
SQLite writes a file. RattleSQL decodes its pages, walks the table B-tree and
runs a small subset of SQL without calling SQLite.

## Try it

On Linux x86-64 with AVX2, Python 3.10+, Bash, Make, curl and GNU coreutils:

```sh
git clone https://github.com/RattleSQL/RattleSQL
cd RattleSQL
make demo
make test
```

```console
$ .local/rattlesql observatory.db 'SELECT name, planet FROM moons WHERE id = 128'
["Titan","Saturn"]
```

`make demo` creates a temporary SQLite database and removes it at the end.
The CLI also accepts `--schema` and `--scan TABLE` to show the stored records
with the rowid in front. All eight SQLite page sizes are covered by tests.

## Research status

Use trusted, disposable UTF-8 snapshots closed in rollback journal mode.
The reader loads the file in memory. It does not handle live files, WAL,
writes or arbitrary SQL. The [page contracts](wire/src/lib.rt) are a start
toward checked storage primitives. The query engine is experimental.

`make build` uses a pinned, unofficial [Rattle compiler](https://github.com/rattle-tools/rattle-toolchain)
and skips proofs. `make proof` runs the separate Bazel build. To use
a locally bootstrapped compiler set `RATTLE_HOME` to the upstream checkout.
MIT licensed. Independent of Anthropic, SQLite and Turso.
