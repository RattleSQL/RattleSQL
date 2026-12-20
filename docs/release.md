# RattleSQL v0.1.0

[Download the release](https://github.com/RattleSQL/RattleSQL/releases/tag/v0.1.0)
for Linux x86-64 with AVX2. Run the following in a new directory.

```sh
url=https://github.com/RattleSQL/RattleSQL/releases/download/v0.1.0
name=rattlesql-v0.1.0-linux-x86_64
curl -fLO "$url/$name.tar.gz"
curl -fLO "$url/$name.tar.gz.sha256"
sha256sum -c "$name.tar.gz.sha256"
tar -xzf "$name.tar.gz"
"./$name/rattlesql" --version
"./$name/rattlesql" --varint 81002a
```

The expected SHA-256 for the 210,095-byte archive is
`3fb6af0aacf00a315fcd722fda628e9cae1e156034e8cee60ac388da72b3cab2`.
The probe returns `{"value":128,"next":2}`. The archive contains a static
native executable, the CLI guide and third-party notices.

Use **trusted, closed, standalone UTF-8 snapshots in rollback journal mode**.
This experimental reader does not lock, write, replay a WAL or recover files.
See the [tagged CLI guide](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/cli.md)
for snapshot preparation, the SQL subset, JSON representation and errors.

## Evidence for this tag

* [Source at 9c7680b](https://github.com/RattleSQL/RattleSQL/tree/v0.1.0)
  and [GitHub's checked build](https://github.com/RattleSQL/RattleSQL/actions/runs/50558317758).
  A separate local build produced a byte-identical archive. The public download
  matched the staged digest. The executable was tested again after extraction.
* The release passed 35 tests, four intentional proof failures, all eight page
  sizes, a million-row workload and the demo. The [public corpus at this tag](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/corpus.md)
  covered 91 SQL comparisons, 13 raw scans and three schema inspections.
  Local comparison used SQLite 3.53.1. GitHub used SQLite 3.45.1.
* The [decoder proof](https://github.com/RattleSQL/RattleSQL/blob/v0.1.0/docs/varint.md)
  covers every byte slice and starting offset under the stated model. SQL
  behavior and file I/O have differential tests, with no general equivalence proof.

The main branch continues development. In particular, projection of overflow
columns, compact visited-page tracking and direct index inspection postdate
this release. Use the tagged source to reproduce these release checks.
