# Query a SQLite snapshot from C or C++

This experimental kit runs on Linux x86-64 with AVX2 and glibc 2.34+.
It ships a header, a shared library, pkg-config metadata and a small
program that looks up a moon by name. The shared library has no SQLite
dependency. The foreign interface is unproved and can change.

## Build the example

From the extracted directory, use a C11 compiler and pkg-config.

~~~sh
export PKG_CONFIG_PATH="$PWD/lib/pkgconfig"
cc -std=c11 lookup.c $(pkg-config --cflags --libs rattlesql) \
  -Wl,-rpath,'$ORIGIN/lib' -o lookup
~~~

For C++17 replace the compiler and language flags with
`c++ -x c++ -std=c++17`. Keep the executable beside the lib directory.
The loader resolves the library relative to the executable's location.

## Try a fresh file

Use Python to create a temporary SQLite database, then query it with
the compiled program.

~~~sh
demo=$(mktemp -d)
python3 - "$demo/moons.db" <<'PY'
import sqlite3, sys

db = sqlite3.connect(sys.argv[1])
db.executescript("""
    CREATE TABLE moons(id INTEGER PRIMARY KEY, name TEXT, planet TEXT);
    INSERT INTO moons VALUES(128,'Titan','Saturn');
""")
db.close()
PY
./lookup "$demo/moons.db" Titan
~~~

The output is `128` and `Saturn`, separated by a tab. A missing name
produces no output. Invalid SQL or a failed read returns a nonzero exit
status and writes a diagnostic to standard error.

## Call the library

See [lookup.c](lookup.c) and the [header](rattlesql.h).
`rattlesql_select_v1` takes a UTF-8 path or a complete byte image,
a SELECT statement, typed parameters and callbacks. Only use trusted,
closed UTF-8 snapshots in rollback journal mode. The reader does not
lock the file, replay journals or inspect sidecars for byte images.
Keep paths stable. Files with multiple hard links are refused.

Keep inputs valid and unchanged throughout the call. Copy any result
bytes you need before the callback returns. A nonzero callback result
cancels execution. A later error can follow earlier rows. Never throw,
unwind or jump across a callback. Keep the library loaded for the life
of the process. Restart after upgrading.

## Upgrading from v0.2.0

The preview and current headers have the same declarations. On Linux
x86-64, a C11 client built with either header passed with either shared
library. The test covers v0 and v1 calls, field layout, typed parameters,
diagnostics and cancellation on files and byte images.

Run `make preview-upgrade` from the repository. It builds one executable
per header and checks which library the loader selects for each run.
This compatibility result applies to the two builds tested. Keep the
matching header and library together when distributing an application.

[Project](https://github.com/RattleSQL/RattleSQL) ·
[Parameters and errors](https://github.com/RattleSQL/RattleSQL/blob/main/bindings/README.md)
