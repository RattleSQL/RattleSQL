# RattleSQL

An experimental SQLite file reader and database engine in [Rattle](https://github.com/anthropics/rattle).

The first goal is to read a table from a file produced by SQLite and compare
every row against SQLite itself. Work begins with the file format and small,
individually checkable contracts.

## Building the first milestone

Use x86-64 Linux with AVX2. `make build` installs a pinned, unofficial
[community Rattle compiler](https://github.com/rattle-tools/rattle-toolchain)
in `.local/` and builds the development binary without checking proofs.
For a locally bootstrapped compiler, set `RATTLE_HOME` to the upstream checkout.
Use disposable test data throughout this research preview.
