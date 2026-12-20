// Test protocol only. Tag numbers before JSON loses the distinction
// between a signed SQLite integer, an integral real and a text value.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { query, queryImage, visit, visitImage } = require('rattlesql');
const [path, sql] = process.argv.slice(2);

function tagged(value) {
  if (typeof value === 'bigint') return ['integer', value.toString()];
  if (typeof value === 'number') return ['real', value];
  if (Buffer.isBuffer(value)) return ['blob', value.toString('hex')];
  return value;
}

function send(row) {
  fs.writeSync(1, JSON.stringify(row) + '\n');
}

for (const [run, read, source] of [[visit, query, path], [visitImage, queryImage, fs.readFileSync(path)]]) {
  const buffered = read(source, sql);
  let count = 0;
  assert.equal(run(source, sql, row => {
    assert.deepEqual(row, buffered.rows[count++]);
    send(row.map(tagged));
  }, [], names => {
    assert.deepEqual(names, buffered.columns);
    send(names);
  }), true);
  assert.equal(count, buffered.rows.length);
  send(null);
  let calls = 0;
  const complete = run(source, sql, () => { calls++; return false; });
  assert.equal(calls, Math.min(count, 1));
  assert.equal(complete, count === 0);
}
