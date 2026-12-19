# Upstream material

Keep each upstream contribution small, licensed and traceable. Before importing a dependency tree, try the
isolated helper in Rattle's Rust dialect or reuse a regression fixture with SQLite as the writer.

- Put the upstream name, pinned revision, source links, license and any adaptation notes together.
  Distinguish exact copies from local adaptations. Keep required notices beside copied source too.
- Follow [Turso's example](turso/README.md) for a reproducible comparison with original files.
  Review fetched text before extraction. Keep offline tests independent of upstream availability.
- On a pin change, review the upstream diff, license and downstream semantics. Update the affected
  provenance check, fixture expectations and local guide in the same change.
