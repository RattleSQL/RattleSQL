'use strict';

// Copied into an isolated npm project. Load each combination in a fresh process.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { query, queryImage } = require('rattlesql');

const [expected, mode] = process.argv.slice(2);
assert.equal(require('rattlesql/package.json').version, expected);
const library = mode === 'new' || mode === 'old'
  ? path.resolve('node_modules/rattlesql/librattlesql.so') : mode;
assert(fs.readFileSync('/proc/self/maps', 'utf8').includes(fs.realpathSync(library)));
for (const [read, source] of [[query, 'test.db'], [queryImage, fs.readFileSync('test.db')]]) {
  assert.deepEqual(read(source, 'SELECT name, bytes FROM t WHERE id=?', [128n]).rows,
                   [['Titan', Buffer.from([0, 255])]]);
  if (mode === 'new') {
    assert.deepEqual(read(source, 'SELECT id FROM t WHERE name=?', ['Titan']).rows, [[128n]]);
    assert.deepEqual(read(source, 'SELECT id FROM t WHERE bytes=?', [Buffer.from([0, 255])]).rows, [[128n]]);
    assert.deepEqual(read(source, 'SELECT id FROM t WHERE name=?', [null]).rows, []);
  }
}
