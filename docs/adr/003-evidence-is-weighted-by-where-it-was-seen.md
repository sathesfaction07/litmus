# ADR 003 — Evidence is weighted by where it was seen, on a declared ordinal scale

**Status:** accepted
**Date:** 2026-09-21

## Context

The easy way is to merge the signals of all pictures into one set. That is an implicit OR: any
in-scope cue anywhere makes the product in scope. A racing helmet with cheerful colours in the
backdrop of one staged photo gets flagged.

It also gives a printed claim and an arranged advert **the same weight**. And one merged set loses
agreement: three pictures that show the same thing become one phrase.

## Decision

Signals keep provenance — `Signal(text, image, kind)` — and dedup is by the triple, so
`images_supporting()` can report corroboration. Each signal is weighted by the tier of the
image it came from:

| Tier | Image types | Rationale |
|---|---|---|
| `PRINTED` (3) | `packaging`, `label` | a printed claim is the maker's own statement |
| `OBJECT` (2) | `product` | what the object looks like is a fact |
| `STAGED` (1) | `in_use`, `advert`, `other` | arranged by a seller |

**The scale is ordinal and declared, not measured.** The ranking is defensible; specific
magnitudes would not be. `0.85 / 0.62 / 0.41` would imply a measurement that does not exist.
Unknown image types default to `STAGED` rather than being trusted.

`min_margin` defaults to 2 — one `OBJECT`-tier observation — so a single `STAGED` cue never
decides a compliance question alone. A staged photo counts once however many phrases describe
it (added later: three phrases about one photo used to add up to 3).

Section 5's precedence rule is honoured but **narrowed**: it grants precedence over "every
sign of an adult's helmet" and says nothing about *uncertainty*, so printed-tier ambiguity ("text is
partly obscured") withdraws the shortcut while lower-tier ambiguity does not.

Precedence also needs a *claim*: words about children, a character, or text read off
the pack. "Bright packaging" is weighed like any other cue.

## Consequences

- Identical signal texts produce opposite verdicts when the image types swap. That is the
  point, and `test_the_same_signals_flip_on_where_they_were_seen` pins it.
- `Decision.naive_union` reports what the set union *would* have said, so the cheaper answer is
  visible beside the adjudicated one rather than discarded.
- The weights are a policy anyone can disagree with, which is why they are a module-level table
  with a rationale rather than constants buried in a scoring function.
- The precedence narrowing came from a failing test, not review. The converse test was added in
  the same pass so the new rule cannot quietly become a wastebasket.
