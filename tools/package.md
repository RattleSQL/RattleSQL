# Release comparisons, SDK packaging, upgrades and benchmarks

- `make update-preview` checks a separate archive with the checked writer. Test the extracted example
  and guide away from the checkout. Keep the writer out of the SDK and Python wheel. Use
  `check_release.py --update` to verify all six downloads against the release build.
- `make preview` combines the checked CLI, backup helper and three packages. Keep the older
  `bindings-preview` alias working. Check the executable's bytes, permissions and static linkage.
  Compare library bytes, headers, source modules and notices outside the checkout. Require the
  manifest to verify after use. Replace staged outputs only after each package passes its own checks.
  Keep the install commands in [the guide](../examples/preview.md) aligned with the smoke test.
- Use [the optional runtime test](../bindings/README.md#running-on-glibc-234) to check the oldest
  advertised glibc on a pinned image. Keep mounts read-only. Track host builds and container runs
  separately. Verify the loaded libc version and compare every client with the same SQLite rows.
- `make release-compare` runs archived builds without compiling main. Pin each download by digest
  and verify the SDK's CLI against its standalone release. Pin the helper with
  `git show <tag>:examples/snapshot.py | sha256sum`. Local previews must still match the checkout.
  Expand only the fixed application inputs
  for v0.1.0. Compare with the bound SQLite query and check the published SDK with real parameters.
  Keep each release’s [counters](v0.4.0-work.json) fixed to the corresponding tag’s
  site/catalogue.json and site/workloads.json. Install each SDK separately and check the snapshots stay unchanged.
  When main changes a plan, verify both `make workloads` and `make release-compare` independently.
  Keep per-process peak RSS separate from logical page visits. Recheck [the table](../docs/release.md#comparing-releases).
- Generate [the release replay](../site/versions.json) from the 24 fixed cases in features.py. Use the
  downloaded CLIs to check matches and refusals per query. Keep main separate from the published versions.
  Check all selections, row order and highlighted squares with `python3 tools/webcheck.py`.
- `make compatibility` runs both CLIs and the installed drivers against the same files.
  Verify the released archive against the [pinned digest](../docs/release.md) before extracting
  the executable. Test the preview from its extracted directory. Check refusals
  before recovery. Only the test owns the temporary crash directory and its journal.
- `package.py` takes the checked executable and the pinned runtime's notices. Follow
  [release staging](../CONTRIBUTING.md) and test the extracted files before publishing.
  Keep cli_reference shared with the SDK preview. Release guides link to tagged docs. Check local
  links from the extracted directory and verify that the two archives contain the same executable.
- `c_kit.py` uses the same deterministic archive writer as the CLI. Check the relocated example
  with `make bindings-kit`. Use `inspect_library` on both native libraries. Keep dependency names,
  loader paths and the maximum required glibc symbol version aligned with the supported Linux builds.
- `pypi_wheel.py` changes only the name, tag and metadata of a released wheel. Keep the library and module
  identical to the release. [bindings/pypi.md](../bindings/pypi.md) is the PyPI page, and its example runs in CI.
- `python_wheel.py` shares the pinned notice inventory. Keep wheels under .local/wheels/ and
  stage only after installation and removal in an isolated venv. Check `make bindings-wheel`.
  Preserve the platform tag and document CPU and glibc restrictions the tag cannot express.
  Preserve optional ORM modules, extras and entry points through SDK assembly and PyPI repacking.
  Check older wheels without them. Run `make optuna-report article-report` for installed driver discovery.
  On an Optuna upgrade, check the private trial decoder and eager relationships against RDBStorage.
  Run `make long-report` for batched reads. Count SQL only in the generated fixture, never in user reports.
- [npm_package.py](npm_package.py) repacks the Node tarball from a [pinned SDK](release_compare.py).
  Change only its manifest and [registry README](../bindings/node/npm.md). Check the installed bytes,
  linked libraries and examples with `PYTHONPATH=examples python3 tools/npm_package.py v0.4.0 .local/npm`.
  Keep the development package private. [Distribution](distribution.py) verifies the release before repacking.
  Test the [manual rehearsal](../CONTRIBUTING.md#publish-the-read-only-packages) without uploads.
- `node_package.py` verifies the header archive before reading it, even from cache. Install the
  local package offline and without lifecycle scripts. Stage only after the external consumer passes.
  Run `make bindings-node` with RATTLESQL_TSC set for the additional type checks.
- `binding_upgrade.py` checks the last integer-only packages against the new library before installation.
  Check both source digests and the Node bridge imports. Two incompatible builds share the dev0 version.
  Keep old package versions fixed to the tested Git revision. After a version change test both drivers
  in new processes with `make bindings-upgrade`. Require a catchable import error when the old
  library lacks a symbol required by a new driver. Update the examples in both package guides.
  Run make preview-upgrade against release_compare.sdk_archive(), never a local build of dev1.
  Verify both directions with the same typed query. It must distinguish a driver upgrade from an
  engine upgrade. Check each package against the intended library bytes, even if versions match.
  Keep v0.2.0 refusals before column delivery and compare both APIs against typed SQLite rows.
  For upgrade_cases, send only paths before recovery. Assert RSQL_OPEN and no columns or rows.
  Compare both files before SQLite reopens the same path. Keep the committed control.
  Compile test_consumer.c beside a copy of each header so its quoted include cannot select the wrong one.
  Verify loader resolution in fresh processes for both libraries. Preserve v0 and v1 cancellation checks.
  Carry 64-bit IDs through node_corpus.tagged. Keep the 16 catalogue reads on a separate pinned copy.
- `driver_bench.py` and [the Node harness](../bindings/node/bench.js) measure complete API calls.
  Validate rows first. Keep streaming counts separate from collection and compare the two Node
  collection paths on identical outputs. Run `make bindings-bench`.
