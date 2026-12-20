# GitHub Actions

[Reader](reader.yml) owns engine checks. [Pages](pages.yml) publishes site/ to rattlesql.dev.
Keep the workflows independent. Never grant deployment permissions to reader code.

- This public repository uses SHA-256 Git objects. Fetch the exact event commit, including PR merge commits.
  Keep the reader job unprivileged and make CI commands reproducible through [the Makefile](../../Makefile).
- Push and PR runs exercise the fast binary. Manual Reader runs also check proofs, negative controls and public inputs.
  Preserve that distinction when interpreting green runs or updating [contributor guidance](../../CONTRIBUTING.md).
- After a workflow change, exercise its commands locally and inspect the run for the pushed revision.
  If a check moves between automatic and manual runs, update the documented verification path.
