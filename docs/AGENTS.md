# Evidence and explanations

Keep long-lived explanations here. [PLAN.md](../PLAN.md) owns priorities and immediate next work.
[Checks](checks.md) lists what must keep working. [The Foundation page](foundation.md) tracks joint work.
The [README](../README.md) should present a small reproducible example and link to deeper evidence.

- Tie every measurement to the command, binary, fixture, SQLite version, units and exclusions.
  Keep table pages, read calls, bytes requested and physical disk activity distinct.
- Check [measurements.md](measurements.md) against `make matrix`, `make trace` or `make scale` as appropriate.
  For checked results, use `make proof` then e.g. `RATTLESQL_BIN=bazel-bin/rattlesql python3 tools/trace.py`.
- For a proof claim, link the exact contract and describe its premises, checker command and counterexample.
  A successful comparison is evidence for that fixture. It cannot establish general equivalence.

When a method changes, explain the impact on comparability. Replace superseded numbers and fix dependent links.
