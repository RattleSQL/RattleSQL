'use strict';

// Copied into an isolated npm project. Load each combination in a fresh process.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { query, queryImage, visit, visitImage } = require('rattlesql');

const [expected, mode, probe] = process.argv.slice(2);
assert.equal(require('rattlesql/package.json').version, expected);
const library = mode === 'new' || mode === 'old'
  ? path.resolve('node_modules/rattlesql/librattlesql.so') : mode;
assert(fs.readFileSync('/proc/self/maps', 'utf8').includes(fs.realpathSync(library)));
const sql = 'WITH picked AS (SELECT id, name, bytes FROM t WHERE id IN ' +
  '(SELECT id FROM t WHERE id>=?) ORDER BY id) SELECT picked.* FROM picked';
for (const [read, stream, source] of [[query, visit, 'test.db'], [queryImage, visitImage, fs.readFileSync('test.db')]]) {
  assert.deepEqual(read(source, 'SELECT name, bytes FROM t WHERE id=?', [128n]).rows,
                   [['Titan', Buffer.from([0, 255])]]);
  if (mode !== 'old') {
    const invalid = 'WITH q AS (SELECT id FROM t) SELECT missing FROM q';
    assert.throws(() => read(source, invalid), mode === 'new' ? {code: 'RSQL_SQL'} : /unknown subquery column/);
    const headers = [];
    assert.equal(stream(source, sql, () => false, [42n], names => headers.push(names)), false);
    assert.deepEqual(headers, [['id', 'name', 'bytes']]);
    assert.deepEqual(read(source, sql, [42n]).rows, [[42n, null, null], [128n, 'Titan', Buffer.from([0, 255])]]);
  }
  if (mode === 'new' || probe) {
    assert.deepEqual(read(source, 'SELECT id FROM t WHERE name=?', ['Titan']).rows, [[128n]]);
    assert.deepEqual(read(source, 'SELECT id FROM t WHERE bytes=?', [Buffer.from([0, 255])]).rows, [[128n]]);
    assert.deepEqual(read(source, 'SELECT id FROM t WHERE name=?', [null]).rows, []);
  }
  if (probe) {
    const { sql, params, rows, columns } = JSON.parse(fs.readFileSync('groups.json', 'utf8'));
    const headers = [];
    const answers = [];
    const run = () => stream(source, sql, row => { answers.push(row); }, params, names => headers.push(names));
    if (probe === 'released') {
      assert.throws(run, { code: 'RSQL_SQL' });
      assert.deepEqual(headers, []);
      assert.deepEqual(answers, []);
    } else {
      assert.equal(probe, 'current');
      assert.equal(run(), true);
      assert.deepEqual(headers, [columns]);
      assert.deepEqual(answers, rows.map(row => row.map(x => x === null ? null : BigInt(x))));
    }
  }
}
