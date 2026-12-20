'use strict';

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

function read(image, source, sql, onRow, params = [], onColumns = () => {}, buffered = false) {
  if (!Array.isArray(params)) throw new TypeError('Expected an array of parameters');
  if ((!buffered && typeof onRow !== 'function') || typeof onColumns !== 'function') {
    throw new TypeError('Expected row and column callbacks');
  }
  if (image && !(source instanceof Uint8Array)) throw new TypeError('Expected snapshot bytes');
  return select(image, image ? source : utf8(source), utf8(sql),
                BigInt64Array.from(params, integer), onColumns, onRow);
}

function visit(path, sql, onRow, params, onColumns) {
  return read(false, path, sql, onRow, params, onColumns);
}

function visitImage(image, sql, onRow, params, onColumns) {
  return read(true, image, sql, onRow, params, onColumns);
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
