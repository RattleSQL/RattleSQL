'use strict';
const { query, visit } = require('rattlesql');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const results = [];
for (const {sql, params, stop, expected, iterations} of JSON.parse(fs.readFileSync('cases.json'))) {
  const wanted = expected.map(([id, name, price]) => [BigInt(id), name, price]);
  const rows = [];
  const complete = visit('sample.db', sql, row => {
    rows.push(row);
    return !stop;
  }, params);
  assert.equal(complete, !stop);
  assert.deepEqual(rows, wanted);
  // Match the original query implementation in the same process.
  function viaCallback() {
    const rows = [];
    let columns;
    visit('sample.db', sql, row => rows.push(row), params, names => { columns = names; });
    return {columns, rows};
  }
  const collect = () => query('sample.db', sql, params);
  if (!stop) {
    for (const run of [viaCallback, collect]) {
      assert.deepEqual(run(), {columns: ['id', 'name', 'price'], rows: wanted});
    }
  }
  let count = 0;
  const receive = () => { count++; return !stop; };
  const stream = () => visit('sample.db', sql, receive, params);
  const buffer = () => { count += collect().rows.length; };
  const individual = () => { count += viaCallback().rows.length; };
  const times = {visit: [], individual: [], query: []};
  for (let repeat = 0; repeat < 7; repeat++) {
    const operations = [['visit', stream]];
    if (!stop) operations.push(['individual', individual], ['query', buffer]);
    if (repeat % 2) operations.reverse();
    for (const [name, execute] of operations) {
      count = 0;
      const start = process.hrtime.bigint();
      for (let j = 0; j < iterations; j++) execute();
      times[name].push(Number(process.hrtime.bigint() - start) / iterations / 1000);
      assert.equal(count, wanted.length * iterations);
    }
  }
  results.push(times);
}
console.log(JSON.stringify({version: process.version, results}));
