'use strict';
const {visit} = require('rattlesql');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const results = [];
for (const {sql, params, stop, expected, iterations} of JSON.parse(fs.readFileSync('cases.json'))) {
  const rows = [];
  const complete = visit('sample.db', sql, row => {
    rows.push(row);
    return !stop;
  }, params);
  assert.equal(complete, !stop);
  assert.deepEqual(rows, expected.map(([id, name, price]) => [BigInt(id), name, price]));
  let count = 0;
  const receive = () => { count++; return !stop; };
  const times = [];
  for (let repeat = 0; repeat < 7; repeat++) {
    count = 0;
    const start = process.hrtime.bigint();
    for (let j = 0; j < iterations; j++) visit('sample.db', sql, receive, params);
    times.push(Number(process.hrtime.bigint() - start) / iterations / 1000);
    assert.equal(count, expected.length * iterations);
  }
  results.push(times);
}
console.log(JSON.stringify({version: process.version, results}));
