# Storage contracts and wire/proofs

Keep wire pure and independent of the CLI. [Source contracts](src/lib.rt) describe mathematical values.
[Proof automation](proofs/Lib.antt) answers goals for this crate. Keep proof directories AnTT-only.

- Start with SQLite's [file format](https://sqlite.org/fileformat2.html) and the exact caller.
  Separate the caller's validation duty from guarantees covering all inputs. Explain any restricted domain.
- Inspect a failing goal and counterexample before changing a tactic or contract. Never weaken a property,
  add an assumption or skip checking just to make the build pass. Explain substantive changes in the same diff.
- Run `make proof-wire` while iterating. Then run `make verify mutation` for integration.
  `tools/mutation.py` copies this crate to a temporary target. A compiler or setup error is not a counterexample.
- If a property, input domain or clause name changes, update [source guidance](src/AGENTS.md), affected
  reader checks and negative controls. Revise README proof claims if their meaning or coverage changes.
  Keep the regression next to the test that would detect a caller violating the premise.
- [The varint relation](specs/Lib.antt) uses natural numbers. `same_prefix` in proofs/Lib.antt proves
  two inputs that agree on the consumed interval give the same successful result. Re-run
  `make counterexample` when changing the representation, macro stages or decoder interface.
