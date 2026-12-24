// Test protocol only. Tag numbers before JSON loses the distinction
// between a signed SQLite integer, an integral real and a text value.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { query, queryImage, visit, visitImage } = require('rattlesql');
const [path, statement, args = '[]', rejection, onlyPath] = process.argv.slice(2);
const cases = statement === '--batch' ? JSON.parse(fs.readFileSync(0, 'utf8')) : [[statement, JSON.parse(args)]];
assert.ok(require.resolve('rattlesql').startsWith(process.cwd() + '/node_modules/rattlesql/'));

function tagged(value) {
  if (typeof value === 'bigint') return ['integer', value.toString()];
  if (typeof value === 'number') return ['real', value];
  if (Buffer.isBuffer(value)) return ['blob', value.toString('hex')];
  return value;
}

function send(row) {
  fs.writeSync(1, JSON.stringify(row) + '\n');
}

const sources = [[visit, query, path]];
if (!onlyPath) sources.push([visitImage, queryImage, fs.readFileSync(path)]);
for (const [sql, params] of cases) for (const [run, read, source] of sources) {
  if (rejection) {
    let calls = 0;
    const unexpected = () => { calls++; };
    assert.throws(() => run(source, sql, unexpected, params, unexpected), { code: rejection });
    assert.equal(calls, 0);
    assert.throws(() => read(source, sql, params), { code: rejection });
    continue;
  }
  const buffered = read(source, sql, params);
  let count = 0;
  assert.equal(run(source, sql, row => {
    assert.deepEqual(row, buffered.rows[count++]);
    send(row.map(tagged));
  }, params, names => {
    assert.deepEqual(names, buffered.columns);
    send(names);
  }), true);
  assert.equal(count, buffered.rows.length);
  send(null);
  let calls = 0;
  const complete = run(source, sql, () => { calls++; return false; }, params);
  assert.equal(calls, Math.min(count, 1));
  assert.equal(complete, count === 0);
}
