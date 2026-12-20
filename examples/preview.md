# RattleSQL driver preview

Look up a moon in the same SQLite file from Python, Node.js or C.
The example programs use one Rattle engine. They read the file directly,
without loading SQLite. The adapters are experimental and unproved.

Use Linux x86-64 with AVX2 and glibc 2.34 or later. Extract into a fresh
directory, open it in a terminal and choose one of the examples. All
three work offline. No compiler is needed for Python or Node.js.

## Python

Use CPython 3.10–3.14 with venv and pip 22.3 or later.

~~~sh
python3 -m venv --without-pip .venv
python3 -m pip --python .venv install --no-index --no-deps ./*.whl
.venv/bin/python lookup.py Titan
~~~

## Node.js

Use Node 22 or 24 with npm. TypeScript declarations are included.

~~~sh
npm install --offline --no-save --ignore-scripts --no-fund --no-audit ./*.tgz
node lookup.js Titan
~~~

## C or C++

Use a C11 or C++17 compiler and pkg-config. See the [C guide](../bindings/C.md)
for the callback contract.

~~~sh
export PKG_CONFIG_PATH="$PWD/c/lib/pkgconfig"
cc -std=c11 c/lookup.c $(pkg-config --cflags --libs rattlesql) \
  -Wl,-rpath,'$ORIGIN/c/lib' -o lookup
./lookup moons.db Titan
~~~

## What to expect

Each program binds the name to a positional parameter. Titan returns
`128` and `Saturn` separated by a tab. Try Io, Europa or Triton. Triton's
ID is `72057594037927936`, beyond JavaScript's safe integer range. The
Node driver returns it as a bigint. A missing name gives an empty result.

Only use trusted, closed UTF-8 snapshots in rollback journal mode.
Keep paths stable. Files with multiple hard links are refused.
These readers have no locking, WAL playback, recovery or writes. The API
and binary format of the adapters can change. Restart after upgrading.

[Project](https://github.com/RattleSQL/RattleSQL) ·
[Driver reference](https://github.com/RattleSQL/RattleSQL/blob/main/bindings/README.md)
