'use strict';
const { readFileSync } = require('node:fs');
const assert = require('node:assert/strict');
const { browse, screens } = require('./music.js');
const { path, sample, expected, runs } = JSON.parse(readFileSync(0, 'utf8'));
assert.deepEqual(screens[sample.name], [sample.sql, sample.params]);
const rows = expected.map(row => row.map(v => typeof v === 'number' ? BigInt(v) : v));
const times = [];
for (let i = -3; i < runs; i++) {
  const start = process.hrtime.bigint();
  const actual = browse(path, sample.name);
  const end = process.hrtime.bigint();
  assert.deepEqual(actual, rows);
  if (i >= 0) times.push(Number(end - start));
}
const peak = Number(/^VmHWM:\s+(\d+) kB$/m.exec(readFileSync('/proc/self/status', 'utf8'))[1]);
console.log(JSON.stringify({ times, peak }));
