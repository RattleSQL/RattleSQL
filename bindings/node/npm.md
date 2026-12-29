# RattleSQL

Query a closed SQLite database from Node.js. The RattleSQL reader runs in
your process. It returns SQLite integers as JavaScript `bigint` values.

**Experimental and read-only.** Use Node.js 22+ on Linux x86-64 with AVX2
and glibc 2.34 or newer. The package includes the native binaries and
TypeScript declarations. Installation needs no compiler or install script.

```sh
npm install rattlesql
```

For a self-contained example, save the following as `moons.cjs` in a new
directory and run `node moons.cjs`. The example uses Node.js 22.13+ to
create a small database with SQLite. It closes the file before querying it.

```js
const { DatabaseSync } = require('node:sqlite');
const { query } = require('rattlesql');
const { mkdtempSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');

const path = join(mkdtempSync(join(tmpdir(), 'moons-')), 'moons.db');
const db = new DatabaseSync(path);
db.exec("CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT)");
db.exec("INSERT INTO moons VALUES (128, 'Titan')");
db.close();

const result = query(path, 'SELECT id, name FROM moons WHERE id = ?', [128n]);
console.log(result.columns);
console.log(result.rows);
```

Expect `[ 'id', 'name' ]` and `[ [ 128n, 'Titan' ] ]`. Results use arrays
to preserve duplicate column names. Pass an integer as a signed 64-bit
`bigint` or a safe JavaScript integer. For BLOBs, pass a `Buffer` or
`Uint8Array`. Slices from other JavaScript contexts work too.

Give the reader a **trusted, closed UTF-8 snapshot** in rollback journal mode.
It cannot lock a live database, read a WAL or recover an interrupted write.
Use SQLite's backup API to copy a live database. The SQL subset is limited
and the API may change. The native Node.js adapter is outside the proofs.

[Node.js API](https://github.com/RattleSQL/RattleSQL/blob/main/bindings/node/README.md) ·
[Supported SQL](https://github.com/RattleSQL/RattleSQL/blob/main/docs/cli.md) ·
[Project](https://rattlesql.dev)
