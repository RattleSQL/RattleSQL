'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { Worker, isMainThread, workerData } = require('node:worker_threads');
const { sql, workers } = require('./overlap.json');
const file = path.resolve('batch.db');
const image = fs.readFileSync(file);
const rounds = 16;

// Keep all four native queries inside the same callback phase. A
// monotonic counter lets faster workers enter the next round safely.
function waitForAll(gate, phase) {
  const target = phase * workers.length;
  if (Atomics.add(gate, 0, 1) + 1 === target) Atomics.notify(gate, 0);
  for (;;) {
    const n = Atomics.load(gate, 0);
    if (n >= target) break;
    assert.notEqual(Atomics.wait(gate, 0, n, 10000), 'timed-out');
  }
}

function exercise({ id, gate }) {
  const { visit, visitImage, queryImage } = require('rattlesql');
  const [params, raw] = workers[id];
  const expected = raw.map(([key, text, blob]) => [BigInt(key), text, Buffer.from(blob, 'hex')]);
  const [read, source] = id % 2 ? [visitImage, image] : [visit, file];
  const error = new Error('worker ' + id);
  for (let turn = 0; turn < rounds; turn++) {
    const mode = (turn + id) % workers.length;
    const rows = [];
    function columns(names) {
      waitForAll(gate, 2 * turn + 1);
      assert.deepEqual(names, ['id', 's', 'b']);
    }
    function receive(row) {
      rows.push(row);
      if (rows.length !== 1) return;
      waitForAll(gate, 2 * turn + 2);
      if (mode === 1) return false;
      if (mode === 2) throw error;
      if (mode === 3) {
        const nested = queryImage(image, 'SELECT s FROM samples WHERE id=?', [params[0]]);
        assert.deepEqual(nested.rows, [[row[1]]]);
      }
    }
    const run = () => read(source, sql, receive, params, columns);
    if (mode === 2) assert.throws(run, e => e === error);
    else assert.equal(run(), mode !== 1);
    assert.deepEqual(rows, mode === 1 || mode === 2 ? expected.slice(0, 1) : expected);
  }
}

async function main() {
  const gate = new Int32Array(new SharedArrayBuffer(4));
  await Promise.all(workers.map((_, id) => new Promise((resolve, reject) => {
    const worker = new Worker(__filename, { workerData: { id, gate } });
    worker.once('error', reject);
    worker.once('exit', code => code ? reject(new Error('worker exit ' + code)) : resolve());
  })));
  assert.equal(Atomics.load(gate, 0), rounds * 2 * workers.length);
  assert.deepEqual(fs.readFileSync(file), image);
  for (const fd of fs.readdirSync('/proc/self/fd')) {
    try {
      assert.notEqual(fs.readlinkSync('/proc/self/fd/' + fd), file);
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
    }
  }
  console.log(workers.length, 'overlapping Node workers completed', rounds, 'rounds');
}

if (isMainThread) main().catch(error => { console.error(error); process.exitCode = 1; });
else exercise(workerData);
