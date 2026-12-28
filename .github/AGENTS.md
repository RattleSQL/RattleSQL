# GitHub assets and automation

[Workflows](workflows/AGENTS.md) has its own guide. The banner and [power cut](power-cut.svg) illustrate the README.
The root guide covers site content.

- Keep existing assets and relative links intact during engine changes. For a measurement change, compare
  the page map and its text alternative in [the measurements](../docs/measurements.md) with `make trace`.
  Reconcile discrepancies in the same change.
- The power cut shows the debit stop in [transfer.json](../site/transfer.json). Keep its balances equal to that
  recording. Without animation it must still tell the whole story, since some viewers never run it.
- Keep static assets free of secrets or private paths. When a public claim changes, fix its source in
  [the measurements](../docs/measurements.md) and identify any dependent illustration.
