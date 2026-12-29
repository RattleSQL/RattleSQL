# GitHub Actions

[Reader](reader.yml) owns engine checks. [Pages](pages.yml) publishes site/ to rattlesql.dev.
Keep the workflows independent. Never grant deployment permissions to reader code.

- [Rattle Foundation](foundation.yml) checks a pinned preview with `make foundation-check`.
  Keep it unprivileged and separate from the default compiler and release staging.
- Match the Pages artifact name to the run attempt in both upload and deploy. Wait for the uploaded ID
  under that name before deployment. A fresh listing can show only earlier attempts for the same run.
  Check the deployed bytes with `python3 tools/webcheck.py --live`.
- This public repository uses SHA-256 Git objects. Fetch the exact event commit, including PR merge commits.
  Keep the reader job unprivileged and make CI commands reproducible through [the Makefile](../../Makefile).
- The disk job checks the commit order proof on every push. It downloads a pinned checker and needs no compiler.
- Push and PR runs exercise the fast binary, all index plans, fresh writer, crash tests and power model.
  Keep `make check-graph` on these runs. It analyzes every Bazel consumer without building proofs,
  catching visibility errors in packages the fast compiler skips. Add new consumers to that target.
  Manual Reader runs also check proofs, negative controls and public inputs.
  Test the relocated kit in C and C++. Exercise the unproved library through Python and Node.
  Install the local wheel and npm package offline. Keep Node after the crash checks to reuse the checked transaction executable.
  Round-trip fresh files through the writer and both readers, replay the missing page and sync-order
  counterexamples, then use strace to inject failed Linux calls and measure driver index reads.
  Preserve that distinction when interpreting green runs or updating [contributor guidance](../../CONTRIBUTING.md).
- Run `driver_preview.py` after all three package builds. Reuse their staged outputs to compare the
  actual library bytes. Run `compatibility.py` on that preview, the checked binaries and the pinned
  v0.1.0 release. Keep the release download out of push and PR checks. Never publish from this job.
- Compare the pinned SQL, application workloads and million-row summaries in manual runs without
  recording new baselines.
  Build the old drivers in a separate directory from the full Git pin. Preserve current packages for
  both upgrade tests. Never select the old ABI by package version alone. Use the pinned v0.2.0 SDK
  only in manual runs. Keep the published drivers separate from locally built packages.
- After a workflow change, exercise its commands locally and inspect the run for the pushed revision.
  If a check moves between automatic and manual runs, update the documented verification path.
- [Release staging](stage.yml) runs only on manual dispatch from main. Require an ancestor of the event
  commit. Stage the CLI on an empty matching draft. Stage an optional SDK only when that draft contains
  exactly the CLI and checksum and both match a fresh build. Stage the separate update preview only
  after reproducing all four CLI and SDK files. Never replace an asset. Scope GH_TOKEN to the upload step.
  In complete mode, test all three before the first upload and repeat each draft check between pairs.
  Keep publication separate so the downloaded archives can be verified first.
- [Release packages](distribute.yml) tests both read-only packages without OIDC. Manual dispatch from main
  is a rehearsal. Only an owner-published stable release authorizes distribution. [Verify](verify-package.yml)
  the run, tag and digests on main without executing downloaded code. Keep OIDC in checkout-free upload jobs.
- Keep [npm](npm.yml) and [PyPI](pypi.yml) file and environment names fixed for trusted publishing.
  Use `./dist/` for npm tarballs. Bare `dist/name.tgz` can resolve as a GitHub repository.
  Follow the [rehearsal](../../CONTRIBUTING.md#publish-the-read-only-packages) after changes.
