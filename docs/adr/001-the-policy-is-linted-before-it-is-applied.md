# ADR 001 — The policy is linted before it is applied, and the findings are inputs

**Status:** accepted
**Date:** 2026-09-21

## Context

A screen like this has to sort product pictures by a written policy, and the obvious
build is: inject the SOP into a vision prompt, collect observations, decide. That treats the
policy as a trusted specification and the model as the only source of error.

The example policy, written for this project with mistakes planted in it, gives 15 findings
across 7 rules on 82 lines. One of them settles the design:

> Section 5: *"one real claim that the helmet is for children takes precedence over every sign
> of an adult's helmet. An age on the box alone is not sufficient when everything else points to
> an adult."*

For a long racing helmet in a box marked "Ages 8+", those two sentences return opposite verdicts.
No model quality changes that. Separately, of the four rows about reading an age, **three are
in the shop's catalogue** — the title and bullets, `rider_min_age` and `age_note` — and only one
is visible in a photograph. A price is not in a picture either.

So a tool that injects the whole policy and asks for "any attributes the policy uses for
classification" is asking a vision model for fields it cannot see. A model will often supply
them anyway, and by the time a fabricated attribute reaches a consumer it is indistinguishable
from an observed one.

## Decision

`lint.py` runs first and depends on nothing else. Findings are typed by *why* they are
unusable — `UNDECIDABLE`, `UNEVALUABLE`, `UNLEARNABLE` — and are **consumed by two modules
rather than printed for a human**:

- `model.py:build_prompt()` removes every clause cited by an `UNEVALUABLE` finding and states
  in the prompt that lines were withheld and why.
- `adjudicate.py` returns `ABSTAIN` on a case where `precedence-vs-qualifier` applies, carrying
  the rule name and line numbers in `Decision.spec_caveats`.

## Consequences

- An abstention is traceable to the sentence that caused it: `precedence-vs-qualifier at
  L80`, not "low confidence".
- Fixing the policy changes tool behaviour with no code change. That is the intended incentive.
- The linter must be able to go quiet, or it proves nothing. `TestCleanSopPasses` and
  `test_planted_rule_becomes_evaluable_when_the_evidence_exists` enforce that; the
  `test_planted_*` tests enforce the other direction.
- `lint.py` became the largest module in the project.
