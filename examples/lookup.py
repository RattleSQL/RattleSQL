"""Look up a moon by name in the sample snapshot."""
import sys

import rattlesql

name = sys.argv[1] if len(sys.argv) > 1 else "Titan"
sql = "SELECT id, planet FROM moons WHERE name=? ORDER BY id"
for rowid, planet in rattlesql.query("moons.db", sql, [name]):
    print(rowid, planet, sep="\t")
