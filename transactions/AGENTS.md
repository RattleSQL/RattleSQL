# Process crash experiment

Read the [protocol](../docs/transactions.md) before changing a boundary. [The writer](src/AGENTS.md)
owns every journal and database write. [The harness](crash.py) owns observation and SIGKILL.

- Run each child in a fresh TemporaryDirectory. Never pass a user database. Signal only the child the test
  launched, while it is blocked at a verified checkpoint. Require exit by SIGKILL, a deadline and cleanup.
- Preserve the original journal for SQLite. Inspect a copy of the database alone as a negative control.
  Check complete row pairs as well as integrity. A half transfer still passes integrity_check.
- A new operation needs a checkpoint, an expected state and a regression on each side of the commit point.
  Keep the command output, public examples and the recovery contract in sync.
- Run `make crash-test` for fast iteration and `make crash-verify` for both checked binaries. Only AnTT belongs
  in proofs/. Review negative evidence as carefully as the success path when adding new claims.
