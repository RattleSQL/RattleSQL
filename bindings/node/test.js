'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const { runInNewContext } = require('node:vm');
const { query, queryImage, visit, visitImage } = require('rattlesql');
const path = '星.db';
const image = fs.readFileSync(path);
const sql = 'SELECT * FROM t ORDER BY id';
const minimum = -(1n << 63n);
const maximum = (1n << 63n) - 1n;

for (const [read, stream, input] of [[query, visit, path], [queryImage, visitImage, image]]) {
  const series = 'WITH RECURSIVE seq(n) AS (VALUES(?) UNION ALL SELECT n+1 FROM seq WHERE n<?) ';
  const ticks = [];
  assert.equal(stream(input, series + 'SELECT n FROM seq', row => {
    ticks.push(row);
    return ticks.length < 3;
  }, [1, 1000000]), false);
  assert.deepEqual(ticks, [[1n], [2n], [3n]]);
  ticks.length = 0;
  const page = 'WITH seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq LIMIT 4 OFFSET ?) ';
  assert.equal(stream(input, page + 'SELECT n FROM seq', row => {
    ticks.push(row);
    return ticks.length < 3;
  }, [999996]), false);
  assert.deepEqual(ticks, [[999997n], [999998n], [999999n]]);
  ticks.length = 0;
  const fifo = 'WITH seq(n) AS (VALUES(1),(10) UNION ALL SELECT n+1 FROM seq WHERE n<3) SELECT n FROM seq';
  assert.equal(stream(input, fifo, row => {
    ticks.push(row);
    return ticks.length < 3;
  }), false);
  assert.deepEqual(ticks, [[1n], [10n], [2n]]);
  assert.deepEqual(read(input, fifo).rows, [[1n], [10n], [2n], [3n]]);
  ticks.length = 0;
  const cycle = 'WITH q(n) AS (VALUES(1) UNION SELECT (n+1)%4 FROM q) SELECT n FROM q';
  assert.equal(stream(input, cycle, row => {
    ticks.push(row);
    return ticks.length < 3;
  }), false);
  assert.deepEqual(ticks, [[1n], [2n], [3n]]);
  assert.deepEqual(read(input, cycle).rows, [[1n], [2n], [3n], [0n]]);
  ticks.length = 0;
  const branch = 'WITH q(n) AS (VALUES(0) UNION ALL SELECT n+1 FROM q ' +
    'UNION ALL SELECT n+10 FROM q LIMIT 5) SELECT n FROM q';
  assert.equal(stream(input, branch, row => {
    ticks.push(row);
    return ticks.length < 3;
  }), false);
  assert.deepEqual(ticks, [[0n], [1n], [10n]]);
  assert.deepEqual(read(input, branch).rows, [[0n], [1n], [10n], [2n], [11n]]);
  assert.deepEqual(read(input, series + 'SELECT count(*) FROM seq', [1, 1000000]).rows, [[1000000n]]);

  const { columns, rows } = read(input, sql);
  assert.deepEqual(columns, ['id', 'n', 'x', 's', 'b']);
  assert.deepEqual(rows, [
    [minimum, null, 7, 'a\0b', Buffer.from([0, 255])],
    [42n, -99n, 1.25, '雪', Buffer.alloc(0)],
    [maximum, 200n, -2.25, '', Buffer.from(Array.from({ length: 16384 }, (_, i) => i % 256))],
  ]);
  assert.deepEqual(read(input, 'SELECT id FROM t WHERE id=?', [maximum]).rows, [[maximum]]);
  assert.deepEqual(read(input, 'SELECT n,id FROM t INDEXED BY ix WHERE n BETWEEN ? AND ? ORDER BY n',
                        [-99, maximum]).rows, [[-99n, 42n], [200n, maximum]]);
  const ordered = 'SELECT n,id FROM t INDEXED BY ix ORDER BY n';
  const allKeys = [[null, minimum], [-99n, 42n], [200n, maximum]];
  assert.deepEqual(read(input, ordered).rows, allKeys);
  const backward = [];
  assert.equal(stream(input, ordered + ' DESC', row => { backward.push(row); return true; }), true);
  assert.deepEqual(backward, allKeys.slice().reverse());
  assert.deepEqual(read(input, sql + ' LIMIT 0'), { columns, rows: [] });
  const seen = [];
  assert.equal(stream(input, sql, row => { seen.push(row); return false; }), false);
  assert.deepEqual(seen, rows.slice(0, 1));
  assert.equal(stream(input, sql, assert.fail, [], () => false), false);
  const error = new Error('callback failed');
  const fail = () => { throw error; };
  assert.throws(() => stream(input, sql, fail), e => e === error);
  assert.throws(() => stream(input, sql, assert.fail, [], fail), e => e === error);
  for (const [statement, tagged, code] of require('./failures.json')) {
    const params = tagged.map(unpack);
    assert.throws(() => read(input, statement, params), { code });
    let delivered = false;
    const fail = () => { delivered = true; };
    assert.throws(() => stream(input, statement, fail, params, fail), { code });
    assert.equal(delivered, false);
  }
  assert.throws(() => read(input, sql + '\0'), /NUL/);
  assert.throws(() => read(input, sql + ' LIMIT ?'), /missing/);
  for (const value of [maximum + 1n, minimum - 1n, 1.25, 2 ** 53, '0 OR 1=1', undefined, true, '\ud800']) {
    assert.throws(() => read(input, 'SELECT * FROM t WHERE id=?', [value]));
  }
  assert.deepEqual(read(input, sql).rows, rows);
}

// A Uint8Array created in another JS context has a different constructor.
const foreign = runInNewContext('Uint8Array');
const padded = new foreign(image.length + 2);
padded.set(image, 1);
const slice = padded.subarray(1, -1);
const blob = new foreign([7, 0, 255, 9]).subarray(1, 3);
const other = runInNewContext('new Uint16Array(2)');
for (const [read, stream, source] of [[query, visit, path], [queryImage, visitImage, slice]]) {
  const lookup = 'SELECT id, ? FROM t WHERE id=?';
  const args = [blob, 42n];
  const expected = [[42n, Buffer.from([0, 255])]];
  assert.deepEqual(read(source, lookup, args).rows, expected);
  const received = [];
  assert.equal(stream(source, lookup, row => { received.push(row); return false; }, args), false);
  assert.deepEqual(received, expected);
  assert.throws(() => read(source, 'SELECT ?', [other]), TypeError);
}
assert.throws(() => queryImage(other, sql), TypeError);
assert.throws(() => queryImage(new DataView(slice.buffer), sql), TypeError);
assert.throws(() => query(image, sql), TypeError);
assert.throws(() => queryImage(path, sql), TypeError);
assert.throws(() => queryImage(image.subarray(1), sql), { code: 'RSQL_OPEN', message: /header/ });
assert.throws(() => query('missing.db', sql), { code: 'RSQL_OPEN' });
assert.throws(() => query(path + '\0more', sql), /NUL/);
assert.throws(() => query(path, '\ud800'), TypeError);
const copy = new Uint8Array(image);
const saved = [];
assert.equal(visitImage(copy, sql, row => {
  if (!saved.length) structuredClone(copy, { transfer: [copy.buffer] });
  saved.push(row);
}), true);
assert.deepEqual(saved, query(path, sql).rows);
assert.deepEqual(fs.readFileSync(path), image);
fs.writeFileSync(path + '-journal', 'pending', { flag: 'wx' });
assert.throws(() => query(path, sql), /journal or WAL/);
assert.equal(fs.readFileSync(path + '-journal', 'utf8'), 'pending');
// Boundary rows must retain their own bytes across the next native callback.
const sample = fs.readFileSync('batch.db');
const scan = 'SELECT * FROM samples ORDER BY id';
const sizes = new Map([[127, 32768], [256, 32769], [257, 65536], [402, 32767]]);
const expected = Array.from({length: 513}, (_, i) =>
  [BigInt(i), '雪\0' + i, Buffer.alloc(sizes.get(i) ?? i % 39, i % 256)]);
for (const [read, source] of [[query, 'batch.db'], [queryImage, sample]]) {
  assert.deepEqual(read(source, scan).rows, expected);
  for (const limit of [1, 127, 128, 129, 255, 256, 257, 512]) {
    assert.deepEqual(read(source, scan + ' LIMIT ?', [limit]).rows, expected.slice(0, limit));
  }
  for (const width of [8, 9, 1024, 1025]) {
    const count = width > 100 ? 3 : 300;
    const fields = Array(width).fill('id').join(',');
    const wide = read(source, 'SELECT ' + fields + ' FROM samples ORDER BY id LIMIT ?', [count]);
    assert.deepEqual(wide.columns, Array(width).fill('id'));
    assert.deepEqual(wide.rows, Array.from({length: count}, (_, i) => Array(width).fill(BigInt(i))));
  }
  assert.deepEqual(read(source, 'SELECT b FROM samples WHERE id=127').rows, [[expected[127][2]]]);
}

// The rightmost child of the table root now points to the root itself.
// A cancelled visit must never inspect that child. A full query must fail.
const bad = Buffer.from(sample);
assert.equal(bad[512], 5);
bad.writeUInt32BE(2, 520);
let delivered = 0;
assert.throws(() => visitImage(bad, scan, () => { delivered++; }), /repeated page/);
assert(delivered > 128);
assert.equal(visitImage(bad, scan, () => false), false);
assert.throws(() => queryImage(bad, scan), { code: 'RSQL_READ', message: /repeated page/ });
assert.deepEqual(queryImage(sample, scan).rows, expected);
const compound = 'SELECT 7 AS answer UNION ALL SELECT count(*) FROM samples';
assert.deepEqual(queryImage(bad, compound + ' LIMIT 1'), { columns: ['answer'], rows: [[7n]] });
assert.equal(visitImage(bad, compound, () => false), false);
assert.throws(() => queryImage(bad, compound), { code: 'RSQL_READ', message: /repeated page/ });
assert.deepEqual(queryImage(bad, `SELECT count(*) AS n FROM (${compound} LIMIT 1)`),
                 { columns: ['n'], rows: [[1n]] });
assert.throws(() => visitImage(bad, `SELECT count(*) FROM (${compound}) LIMIT 1`, assert.fail),
              { code: 'RSQL_READ', message: /repeated page/ });
const wide = 'SELECT 7 UNION ALL '.repeat(15) + 'SELECT count(*) FROM samples';
assert.deepEqual(queryImage(bad, `SELECT count(*) FROM (${wide} LIMIT 15)`).rows, [[15n]]);
assert.throws(() => visitImage(bad, `SELECT count(*) FROM (${wide})`, assert.fail),
              { code: 'RSQL_READ', message: /repeated page/ });
assert.throws(() => visitImage(bad, wide + ' ORDER BY 1 LIMIT 1', assert.fail), { code: 'RSQL_READ' });
const mixed = 'SELECT 7 AS n UNION ' + compound;
assert.deepEqual(queryImage(bad, mixed + ' LIMIT 1'), { columns: ['n'], rows: [[7n]] });
for (const op of ['UNION', 'EXCEPT', 'INTERSECT']) {
  assert.throws(() => visitImage(bad, compound.replace('UNION ALL', op), assert.fail), { code: 'RSQL_READ' });
}
assert.throws(() => visitImage(bad, mixed + ' ORDER BY n LIMIT 1', assert.fail), { code: 'RSQL_READ' });
const both = 'SELECT * FROM samples WHERE id<=127 UNION ALL SELECT * FROM samples WHERE id>=127';
assert.deepEqual(queryImage(sample, both).rows, expected.slice(0, 128).concat(expected.slice(127)));
assert.deepEqual(queryImage(sample, `SELECT count(*) AS n FROM (${both})`).rows, [[514n]]);
assert.deepEqual(queryImage(sample, `SELECT id FROM (${both} LIMIT 129) LIMIT 2 OFFSET 127`).rows,
                 [[127n], [127n]]);

function unpack(value) {
  if (!Array.isArray(value)) return value;
  if (value[0] === 'integer') return BigInt(value[1]);
  if (value[0] === 'real' && typeof value[1] === 'number') return value[1];
  if (value[0] === 'blob') return Buffer.from(value[1], 'hex');
  throw new TypeError('Unexpected parameter fixture tag');
}

const bound = require('./parameters.json');
for (const [read, stream, input] of [[query, visit, 'params.db'],
                                    [queryImage, visitImage, fs.readFileSync('params.db')]]) {
  for (const [sql, params, columns, expected] of bound.valid) {
    const values = params.map(unpack);
    const rows = expected.map(row => row.map(unpack));
    assert.deepEqual(read(input, sql, values), { columns, rows });
    const seen = [];
    assert.equal(stream(input, sql, row => { seen.push(row); }, values), true);
    assert.deepEqual(seen, rows);
  }
  for (const [sql, params, name] of bound.dataErrors) {
    const columns = [];
    const values = params.map(unpack);
    assert.throws(() => stream(input, sql, assert.fail, values, names => { columns.push(names); }),
      { code: 'RSQL_READ' });
    assert.deepEqual(columns, [[name]]);
    assert.throws(() => read(input, sql, values), { code: 'RSQL_READ' });
  }
  for (const [sql, params] of bound.rejected) {
    let delivered = false;
    const fail = () => { delivered = true; };
    assert.throws(() => stream(input, sql, fail, params.map(unpack), fail), `Expected rejection for ${sql}`);
    assert.equal(delivered, false, `Unexpected callback for ${sql}`);
  }
}
const bytes = new Uint8Array([99, 0, 255, 99]);
assert.deepEqual(queryImage(image, 'SELECT id FROM t WHERE b=?', [bytes.subarray(1, 3)]).rows, [[minimum]]);
assert.equal(visitImage(image, 'SELECT id FROM t WHERE b=?', () => false, [bytes.subarray(1, 3)],
  () => { structuredClone(bytes, { transfer: [bytes.buffer] }); }), false);
console.log(bound.valid.length, 'SQLite parameter cases and', bound.rejected.length + bound.dataErrors.length, 'rejections passed');

const count = 'SELECT count(*) FROM samples';
const sparse = 'SELECT b,count(s) AS n,count(DISTINCT s) FILTER (WHERE id>?) AS late ' +
               'FROM samples GROUP BY b ORDER BY b LIMIT 1';
for (const [stream, source] of [[visit, 'batch.db'], [visitImage, sample]]) {
  for (const [sql, params] of [[count, []], [sparse, [500]], ['SELECT id FROM samples WHERE s=?', ['never']],
                               ['SELECT id<=? AS early,count(*) FROM samples GROUP BY 1 ORDER BY 1', [125]],
                               ['SELECT id BETWEEN ? AND ? AS f,sum(id),count(s) FILTER (WHERE id<?) ' +
                                'FROM samples GROUP BY f ORDER BY f LIMIT 1', [100, 300, 40]],
                               ['SELECT b FROM samples WHERE id=257', []]]) {
    const calls = [];
    const stop = { every: 2, onProgress(n) { calls.push(n); return n < 8; } };
    assert.equal(stream(source, sql, assert.fail, params, () => { calls.push('header'); }, stop), false);
    assert.deepEqual(calls, ['header', 2, 4, 6, 8]);
  }
  const reason = new Error('stop');
  const fail = { every: 1, onProgress() { throw reason; } };
  assert.throws(() => stream(source, count, assert.fail, [], undefined, fail), e => e === reason);
  for (const every of [-1, 0, 1.5, 2 ** 32]) {
    assert.throws(() => stream(source, count, assert.fail, [], undefined,
                               { every, onProgress: assert.fail }), RangeError);
  }
  const rows = [];
  assert.equal(stream(source, count, r => { rows.push(r); }, [], undefined,
                      { every: 10000, onProgress: assert.fail }), true);
  assert.deepEqual(rows, [[513n]]);
  const retry = [];
  assert.equal(stream(source, sparse, r => { retry.push(r); }, [500]), true);
  assert.deepEqual(retry, [[Buffer.alloc(0), 14n, 1n]]);
}
assert.throws(() => queryImage(bad, count), { code: 'RSQL_READ' });
assert.equal(visitImage(bad, count, assert.fail, [], undefined,
                        { every: 1, onProgress: n => n < 2 }), false);

const transfers = require('./transfers.json');
for (const { cut, journal, expected } of transfers.cases) {
  if (journal) {
    assert.throws(() => visit(cut + '/transfer.db', transfers.sql, assert.fail), /journal or WAL/);
  }
  const file = cut + '/rattle/transfer.db';
  const rows = [['Titan', BigInt(expected[0])], ['Europa', BigInt(expected[1])]];
  assert.deepEqual(query(file, transfers.sql).rows, rows);
  assert.deepEqual(queryImage(fs.readFileSync(file), transfers.sql).rows, rows);
}
assert.equal(transfers.cases.length, 12);
assert(!fs.readFileSync('/proc/self/maps', 'utf8').includes('libsqlite3.so'));
console.log(process.version, '· file, image, types, cancellation, exceptions and 12 crash outcomes passed');
