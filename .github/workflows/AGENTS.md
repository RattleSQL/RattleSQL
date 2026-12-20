# GitHub Actions

[Reader](reader.yml) owns engine checks. [Pages](pages.yml) publishes site/ to rattlesql.dev.
Keep the workflows independent. Never grant deployment permissions to reader code.

- This public repository uses SHA-256 Git objects. Fetch the exact event commit, including PR merge commits.
  Keep the reader job unprivileged and make CI commands reproducible through [the Makefile](../../Makefile).
- Push and PR runs exercise the fast binary, including both index plans, crash tests and power model. Manual Reader runs also check proofs, negative controls and public inputs.
  Manual runs also compare the separate unproved library through its C and Python consumers,
  round-trip fresh files through the writer and both readers, replay the omitted journal page on a
  disposable database, then inject failed Linux calls with strace.
  Preserve that distinction when interpreting green runs or updating [contributor guidance](../../CONTRIBUTING.md).
- After a workflow change, exercise its commands locally and inspect the run for the pushed revision.
  If a check moves between automatic and manual runs, update the documented verification path.
- [Release staging](stage.yml) runs only on manual dispatch from main. Require an ancestor of the event
  commit, rerun checks and attach only to an empty draft for that exact revision. Scope GH_TOKEN to the
  upload step. Keep publication separate so a maintainer can compare the downloaded archive first.
