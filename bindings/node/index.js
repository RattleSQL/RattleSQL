'use strict';

const { isUint8Array } = require('node:util').types;
const select = require('./bridge.node');

function utf8(text) {
  if (typeof text !== 'string' || !text.isWellFormed()) {
    throw new TypeError('Expected a well-formed string');
  }
  return Buffer.from(text);
}

function integer(value) {
  if (Number.isSafeInteger(value)) return BigInt(value);
  if (typeof value !== 'bigint') throw new TypeError('Use a safe integer or bigint');
  if (BigInt.asIntN(64, value) !== value) throw new RangeError('Expected a signed 64-bit integer');
  return value;
}

// Four native 64-bit words per rsql_parameter. Only TEXT and BLOB
// consume bytes in the separate payload.
function bind(params) {
  const words = new BigInt64Array(params.length * 4);
  const chunks = [];
  let offset = 0;
  for (let i = 0; i < params.length; i++) {
    const value = params[i];
    if (value === null) continue;
    if (typeof value === 'string' || isUint8Array(value)) {
      const text = typeof value === 'string';
      const bytes = text ? utf8(value) : value;
      words[i * 4] = text ? 3n : 4n;
      words[i * 4 + 2] = BigInt(offset);
      words[i * 4 + 3] = BigInt(bytes.byteLength);
      chunks.push(bytes);
      offset += bytes.byteLength;
    } else {
      words[i * 4] = 1n;
      words[i * 4 + 1] = integer(value);
    }
  }
  return [words, Buffer.concat(chunks, offset)];
}

function read(image, source, sql, onRow, params = [], onColumns = () => {}, buffered = false, progress) {
  if (!Array.isArray(params)) throw new TypeError('Expected an array of parameters');
  if ((!buffered && typeof onRow !== 'function') || typeof onColumns !== 'function') {
    throw new TypeError('Expected row and column callbacks');
  }
  if (image && !isUint8Array(source)) throw new TypeError('Expected snapshot bytes');
  const { every, onProgress } = progress === undefined ? { every: 0 } : progress;
  if (progress !== undefined) {
    if (typeof onProgress !== 'function') throw new TypeError('Expected a progress handler');
    if (!Number.isInteger(every) || every < 1 || every > 0xffffffff) {
      throw new RangeError('Expected a positive 32-bit progress interval');
    }
  }
  const [words, payload] = bind(params);
  return select(image, image ? source : utf8(source), utf8(sql), words, payload,
                onColumns, onRow, every, onProgress);
}

function visit(path, sql, onRow, params, onColumns, progress) {
  return read(false, path, sql, onRow, params, onColumns, false, progress);
}

function visitImage(image, sql, onRow, params, onColumns, progress) {
  return read(true, image, sql, onRow, params, onColumns, false, progress);
}

function collect(image, source, sql, params) {
  const rows = [];
  let columns;
  // A private array lets the native adapter fill batches. It escapes
  // only after the complete scan succeeds.
  read(image, source, sql, rows, params, names => { columns = names; }, true);
  return { columns, rows };
}

function query(path, sql, params) {
  return collect(false, path, sql, params);
}

function queryImage(image, sql, params) {
  return collect(true, image, sql, params);
}

module.exports = { query, queryImage, visit, visitImage };
