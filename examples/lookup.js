'use strict';

const { query } = require('rattlesql');
const name = process.argv[2] ?? 'Titan';
const sql = 'SELECT id, planet FROM moons WHERE name=? ORDER BY id';
for (const [id, planet] of query('moons.db', sql, [name]).rows) {
  console.log(String(id) + '\t' + planet);
}
