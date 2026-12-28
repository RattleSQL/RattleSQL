# Commit and repair, proved

[Commit.antt](Commit.antt) states and proves what a power cut can leave of one rollback-journal commit.
[Recover.antt](Recover.antt) does the same for the repair, cut off any number of times.
[Transfer.antt](Transfer.antt) applies both to 40 credits and shows two crashes that lose them without one sync.
Run `make disk-proof`. It takes seconds and also works on an Apple silicon Mac.

- The disk model belongs to the [Rattle Foundation](../../docs/foundation.md). [disk-proof](../../tools/disk-proof)
  pins the checker and the model to one release. Move both together. Never copy or edit the model here.
- `commit` is a list of calls written by hand from `persist` in [the writer](../src/main.rt). When persist changes,
  review the new trace before updating [Traces.antt](Traces.antt) from `faults.commit_traces()`.
  Run `make fault-test disk-proof` to compare observed calls and check the five equalities.
- Keep [Plan.antt](Plan.antt) in step with the cases of `journal_action` in [wire](../../wire/src/lib.rt).
  A discarded page needs a backup even when there is no replacement write.
- `repair` is written by hand from `restore` in [recovery.rt](../src/recovery.rt). Change both together. A journal
  parser has to deliver what `Fits` and `Enough` ask for: parts inside the old file that cover every changed byte.
- `Held` is what holds at every point of both. Prove a new call by showing that it keeps `Held`.
- Keep the statement separate from its proof. `Start` and `Safe` are under discussion in
  [#4](https://github.com/RattleSQL/RattleSQL/issues/4). Changing either changes the public claim.
- Say what it leaves out wherever you cite it. The rules assume honest syncs on ext4 or xfs. Failed calls, other
  writers, reading the journal and the link from these lists to the executable are tested or open.
- No holes and no axioms. Keep `the_money_is_gone` and `the_repair_loses_it`, or a statement that is too weak could pass unnoticed.
