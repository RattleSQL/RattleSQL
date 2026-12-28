'use strict';

// Copied into an isolated npm project. Load each combination in a fresh process.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { query, queryImage, visit, visitImage } = require('rattlesql');

function unpack(value) {
  if (!Array.isArray(value)) return value;
  if (value[0] === 'real' && typeof value[1] === 'number') return value[1];
  if (value[0] === 'blob') return Buffer.from(value[1], 'hex');
  assert.equal(value[0], 'integer');
  return BigInt(value[1]);
}

const [expected, mode, probe, ...args] = process.argv.slice(2);
assert.equal(require('rattlesql/package.json').version, expected);
const library = mode === 'new' || mode === 'old'
  ? path.resolve('node_modules/rattlesql/librattlesql.so') : mode;
assert(fs.readFileSync('/proc/self/maps', 'utf8').includes(fs.realpathSync(library)));
function checkRefusal(file, closed, statement, params) {
  const sources = [[query, visit, file]];
  if (closed) sources.push([queryImage, visitImage, fs.readFileSync(file)]);
  const refused = { code: 'RSQL_OPEN', message: closed ? /rollback journal mode/ : /journal or WAL/ };
  for (const [read, stream, source] of sources) {
    const seen = [];
    assert.throws(() => read(source, statement, params), refused);
    assert.throws(() => stream(source, statement, row => seen.push(row), params, names => seen.push(names)), refused);
    assert.deepEqual(seen, []);
  }
}

if ((probe === 'released' || probe === 'current') && args[0] === 'retry') {
  const signal = Buffer.alloc(1);
  let saved;
  const notes = new Map();
  while (fs.readSync(0, signal, 0, 1, null)) {
    assert.equal(signal.toString(), '+');
    const [file, stage, refusal, cases] = JSON.parse(fs.readFileSync(args[1], 'utf8'));
    if (refusal) {
      for (const test of cases) checkRefusal(file, refusal === 'wal-header', test.sql, test.params.map(unpack));
    } else {
      checkProbes(query, visit, file, cases);
    }
    if (!refusal && stage.startsWith('notes-')) {
      notes.set(stage, [fs.readFileSync(file), cases]);
      for (const [image, tests] of notes.values()) checkProbes(queryImage, visitImage, image, tests);
    }
    if (stage === 'restored') saved = [fs.readFileSync(file), cases];
    if (stage === 'converted') {
      checkProbes(queryImage, visitImage, ...saved);
      checkProbes(queryImage, visitImage, fs.readFileSync(file), cases);
    }
    fs.writeSync(1, stage + '\n');
  }
  process.exit(0);
}

if (probe === 'hot' || probe === 'wal-header') {
  const [statement, ...files] = args;
  assert(files.length);
  for (const file of files) {
    checkRefusal(file, probe === 'wal-header', statement, []);
  }
  process.exit(0);
}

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
}

function checkInterrupt(stream, source) {
  const sql = 'SELECT count(*) AS total FROM events';
  const calls = [];
  const stop = { every: 2, onProgress(n) { calls.push(n); return n < 6; } };
  assert.equal(stream(source, sql, assert.fail, [], names => { calls.push(names); }, stop), false);
  assert.deepEqual(calls, [['total'], 2, 4, 6]);
  const reason = new Error('interrupted');
  const fail = { every: 2, onProgress() { throw reason; } };
  assert.throws(() => stream(source, sql, assert.fail, [], undefined, fail), err => err === reason);
  const rows = [];
  assert.equal(stream(source, sql, row => { rows.push(row); }), true);
  assert.deepEqual(rows, [[65537n]]);
}

function checkAlbumStop(stream, source, sql, params, columns, rows) {
  assert.equal(rows.length, 2);
  const events = [];
  const stop = value => { events.push(value); return false; };
  const header = names => { events.push(names); };
  assert.equal(stream(source, sql, assert.fail, params, stop), false);
  assert.deepEqual(events, [columns]);
  events.length = 0;
  assert.equal(stream(source, sql, stop, params, header), false);
  assert.deepEqual(events, [columns, rows[0]]);
  events.length = 0;
  const reason = new Error('album callback stopped');
  const fail = row => { events.push(row); throw reason; };
  assert.throws(() => stream(source, sql, fail, params, header), err => err === reason);
  assert.deepEqual(events, [columns, rows[0]]);
}

function checkProbes(read, stream, source, cases, interrupt = true) {
  for (const test of cases) {
    const { sql, columns } = test;
    const params = test.params.map(unpack);
    const headers = [];
    const answers = [];
    const run = () => stream(source, sql, row => { answers.push(row); }, params, names => headers.push(names));
    if (test.sql_error || (probe === 'released' && !test.shared)) {
      const code = probe === 'released' && test.released_error ? test.released_error : 'RSQL_SQL';
      assert.throws(run, { code });
      assert.throws(() => read(source, sql, params), { code });
      assert.deepEqual(headers, []);
      assert.deepEqual(answers, []);
    } else {
      assert(['current', 'released'].includes(probe));
      const rows = test.rows.map(row => row.map(unpack));
      if (interrupt && test.name === 'artist albums') checkAlbumStop(stream, source, sql, params, columns, rows);
      assert.equal(run(), true);
      assert.deepEqual(headers, [columns]);
      assert.deepEqual(answers, rows);
      assert.deepEqual(read(source, sql, params), { columns, rows });
    }
  }
}

function checkReplacement(old, next, wal, schema) {
  const dir = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'rattlesql-swap-'));
  try {
    const live = path.join(dir, 'music.db');
    const staged = path.join(dir, 'next.db');
    for (const [target, [source]] of [[live, old], [staged, next]]) {
      fs.copyFileSync(source, target);
      fs.utimesSync(target, 1700000000, 1700000000);
    }
    assert.equal(fs.statSync(live).size, fs.statSync(staged).size);
    const saved = fs.readFileSync(live);
    const { sql, rows, params } = old[1];
    const seen = [];
    assert.equal(visit(live, sql, row => { seen.push(row); return false; }, params.map(unpack)), false);
    assert.deepEqual(seen, [rows[0].map(unpack)]);
    const rejected = path.join(dir, 'wal.db');
    fs.copyFileSync(wal, rejected);
    fs.utimesSync(rejected, 1700000000, 1700000000);
    assert.equal(fs.statSync(rejected).size, saved.length);
    fs.renameSync(rejected, live);
    checkRefusal(live, true, sql, params.map(unpack));
    assert.deepEqual(fs.readFileSync(live), fs.readFileSync(wal));
    assert.deepEqual(fs.readdirSync(dir).sort(), ['music.db', 'next.db']);
    checkProbes(queryImage, visitImage, saved, [old[1]], false);
    fs.renameSync(staged, live);
    checkProbes(query, visit, live, [next[1]], false);
    checkProbes(queryImage, visitImage, saved, [old[1]], false);
    const original = fs.readFileSync(live);
    const renamed = fs.readFileSync(schema.file);
    assert.equal(renamed.length, original.length);
    checkProbes(query, visit, live, schema.original);
    checkProbes(queryImage, visitImage, original, schema.original);
    for (const [data, tests] of [[renamed, schema.changed], [original, schema.original]]) {
      fs.writeFileSync(staged, data);
      fs.utimesSync(staged, 1700000000, 1700000000);
      fs.renameSync(staged, live);
      checkProbes(query, visit, live, tests);
      checkProbes(queryImage, visitImage, data, tests);
      assert.deepEqual(fs.readFileSync(live), data);
    }
    checkProbes(queryImage, visitImage, renamed, schema.changed);
    fs.unlinkSync(live);
    const unexpected = () => assert.fail('missing snapshot emitted data');
    assert.throws(() => visit(live, sql, unexpected, params.map(unpack), unexpected), { code: 'RSQL_OPEN' });
    fs.writeFileSync(live, saved);
    checkProbes(query, visit, live, [old[1]], false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

if (probe) {
  for (const [old, next, wal, schema] of JSON.parse(fs.readFileSync('replacements.json', 'utf8'))) {
    checkReplacement(old, next, wal, schema);
  }
  for (const [file, cases] of Object.entries(JSON.parse(fs.readFileSync('probes.json', 'utf8')))) {
    const image = fs.readFileSync(file);
    if (file === 'test.db') {
      checkInterrupt(visit, file);
      checkInterrupt(visitImage, image);
    }
    checkProbes(query, visit, file, cases);
    checkProbes(queryImage, visitImage, image, cases);
  }
}
