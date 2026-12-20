// Test protocol only. Tag numbers before JSON loses the distinction
// between a signed SQLite integer, an integral real and a text value.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { visit, visitImage } = require('rattlesql');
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

for (const [run, source] of [[visit, path], [visitImage, fs.readFileSync(path)]]) {
  let count = 0;
  assert.equal(run(source, sql, row => {
    count++;
    send(row.map(tagged));
  }, [], send), true);
  send(null);
  let calls = 0;
  const complete = run(source, sql, () => { calls++; return false; });
  assert.equal(calls, Math.min(count, 1));
  assert.equal(complete, count === 0);
}
