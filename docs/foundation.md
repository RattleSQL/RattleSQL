# Working with the Rattle Foundation

The [Rattle Foundation](https://github.com/rattle-foundation/rattle) continues Rattle as a community project.
[@AlxcBTW](https://github.com/AlxcBTW) leads it and proposed working together in
[#2](https://github.com/RattleSQL/RattleSQL/issues/2). It binds neither side. The Foundation is independent of
Anthropic, and so are we. This page records what each side offered and where it stands.

## What we offered

| Offer | State |
| --- | --- |
| Run their previews against our tests | [Weekly](../.github/workflows/foundation.yml) on Preview 4 since [#3](https://github.com/RattleSQL/RattleSQL/pull/3). Try it with `make foundation-check` |
| Broken decoders as standalone cases for [#794](https://github.com/rattle-foundation/rattle/issues/794) | [Standalone case](../examples/varint/README.md) checked offline with Preview 4. Free to use under Apache 2.0. Submission remains open |
| A first crash theorem on their disk model | [Proved for any commit](transactions.md#any-commit-any-power-cut) and [any number of repairs](transactions.md#however-often-the-power-goes). The statement is open for review in [#4](https://github.com/RattleSQL/RattleSQL/issues/4) |
| A real project to measure proof times for [#14](https://github.com/rattle-foundation/rattle/issues/14) | Open. @PrivacyOnion works on it. Useful numbers are a cold run, a rerun and a one-line edit in wire |
| Real contracts to test for [#408](https://github.com/rattle-foundation/rattle/issues/408) | Open. Run the two contract checkers from that thread on wire and report what they miss |
| A shared library called from C, Python and Node.js for [#43](https://github.com/rattle-foundation/rattle/issues/43) | Open. [#571](https://github.com/rattle-foundation/rattle/issues/571) needs one exported function without foreign calls |
| A database behind their [ORM](https://github.com/rattle-foundation/rattle/issues/845) | Waits for the ORM to land. Reads first |

## What they offered

| Offer | State |
| --- | --- |
| Build us before every release | [Listed](https://github.com/rattle-foundation/rattle/blob/main/docs/partners.md) at 2c27d0640f06. Both targets gave the same bytes twice |
| Answer compiler and proof faults | Send a small reproduction in an issue there |
| Work on the crash model together | Theirs since [CRASH.md](https://github.com/rattle-foundation/rattle/blob/main/docs/CRASH.md). Next for both are failed calls and the link to source |

## Questions for them

- What would it take to state a contract for `persist` over the calls it makes, so the
  [proof](../transactions/disk/Commit.antt) speaks of our program and not of a list written by hand?
- Can the model say what is on disk after a `write` or `fsync` that fails?

## Which compiler we use

Releases and normal checks use the compiler pinned in [setup](../tools/setup), an unofficial community build.
The commit proof uses the Foundation's checker and model from Preview 4. Consider moving the default to the
Foundation's 0.1.0 once the weekly check has passed on it and a release built both ways gives the same results.
That is the owner's decision. Until then keep both working and pin every version by digest.

## Keeping this page true

Update a row in the commit that changes it. Before you send anything there, reread the linked thread, since it may
have moved. Keep each contribution small, with one line on what goes wrong. Our code is
MIT or Apache 2.0, so they can take it under Apache 2.0. Leave out anything adapted from
[Turso](../third_party/turso/README.md), which is MIT only.
