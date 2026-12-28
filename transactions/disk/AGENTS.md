# Commit order, proved

[Commit.antt](Commit.antt) states and proves what a power cut can leave of one rollback-journal commit.
[Transfer.antt](Transfer.antt) applies it to 40 credits and shows a crash that loses them without one sync.
Run `make disk-proof`. It takes seconds and also works on an Apple silicon Mac.

- The disk model belongs to the [Rattle Foundation](../../docs/foundation.md). [disk-proof](../../tools/disk-proof)
  pins the checker and the model to one release. Move both together. Never copy or edit the model here.
- `commit` is a list of calls written by hand from `persist` in [the writer](../src/main.rt). When persist changes,
  change this list in the same commit and compare it with the calls in [faults.py](../faults.py).
- Keep the statement separate from its proof. `Start` and `Safe` are under discussion in
  [#4](https://github.com/RattleSQL/RattleSQL/issues/4). Changing either changes the public claim.
- Say what it leaves out wherever you cite it. The rules assume honest syncs on ext4 or xfs. Failed calls, other
  writers, journal replay and the link from this list to the executable are tested or open.
- No holes and no axioms. Keep `the_money_is_gone`, or a statement that is too weak could pass unnoticed.
