"""Adjudication: turn signals into a verdict, or decline to.

The easy way is to merge all signals into one list, which is an implicit OR: any in-scope
observation anywhere makes the product in scope. That raises many false alarms and ignores
the policy's own section 5, which says what goes first. This module implements the
precedence, weights evidence by where it came from, and has a real ABSTAIN.

ABSTAIN is the point. The linter shows that section 5 contradicts itself: "one real claim that
the helmet is for children takes precedence" followed by "an age on the box alone is not
sufficient when everything else points to an adult". For a long racing helmet in a box marked
"Ages 8+", those two sentences give opposite verdicts. A classifier that returns
IN_SCOPE or OUT_OF_SCOPE there is not being decisive, it is concealing that the
specification does not decide. So the adjudicator abstains and cites the finding.

EVIDENCE TIERS ARE A DECLARED CONVENTION, NOT A MEASUREMENT. They are ordinal on purpose:
the ranking is defensible, specific magnitudes would not be.

  PRINTED (3)  packaging, label   -- a printed age or claim is the maker's own statement
  OBJECT  (2)  product            -- what the object looks like is a fact
  STAGED  (1)  in_use, advert, other -- arranged by a seller, and may show a wish rather than
               the product

A staged photo of a child in a helmet is evidence about the listing, not about the helmet. It
is kept as a sign, but not at the weight of a printed claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .extract import Consolidated, Signal
from .lint import Finding

__all__ = [
    "Decision",
    "EvidenceTier",
    "TIER_BY_IMAGE_TYPE",
    "Verdict",
    "adjudicate",
    "looks_like_age_claim",
    "naive_union_verdict",
]


class Verdict(Enum):
    IN_SCOPE = "IN_SCOPE"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    ABSTAIN = "ABSTAIN"

    @property
    def is_decision(self) -> bool:
        return self is not Verdict.ABSTAIN


class EvidenceTier(Enum):
    PRINTED = 3
    OBJECT = 2
    STAGED = 1


TIER_BY_IMAGE_TYPE: dict[str, EvidenceTier] = {
    "packaging": EvidenceTier.PRINTED,
    "label": EvidenceTier.PRINTED,
    "product": EvidenceTier.OBJECT,
    "in_use": EvidenceTier.STAGED,
    "advert": EvidenceTier.STAGED,
    "other": EvidenceTier.STAGED,
}
_DEFAULT_TIER = EvidenceTier.STAGED

_UNIT = r"(?:y|yrs?|years?|m|mos?|months?)"
_AGE_CLAIM = re.compile(
    # "Ages 8+", "Age: 8", "aged 3", "age from 3"
    r"\bage[sd]?\b\W{0,3}(?:from\s+|over\s+|under\s+|group\W+|range\W+)?\d+"
    # "8+", "3+ years", "36m+". Not "500+ pieces".
    rf"|\b\d{{1,3}}\s*{_UNIT}?\s*\+(?!\s*(?!{_UNIT}\b)[a-z])"
    rf"|\b\d+\s*(?:-|\u2013|\u2014|to)\s*\d+\s*{_UNIT}\b"
    rf"|\b\d+\s*{_UNIT}?\s*(?:and|&|or)\s*(?:up|over|older|above|under|below|younger)\b"
    rf"|\b(?:over|under|above|below|from)\s+\d{{1,2}}(?:\s*{_UNIT}\b|\s*$)"
    rf"|\b\d+\s*-?{_UNIT}\s*-?old\b"
    r"|\b(?:age range|minimum age|recommended age|age printed)\b",
    re.I,
)
_CHILD_CLAIM = re.compile(
    r"\bkid|\bchild(?!-?(?:proof|resist))|\btoddler|\bbab(?:y|ies)\b|\bboys?\b|\bgirls?\b|"
    r"\bjuniors?\b|\bmy first\b",
    re.I,
)
# Section 2 of the example policy also counts characters.
_CHARACTER = re.compile(r"\bcartoon|\bmascot|\bcharacter", re.I)
# "Not for children under 3" and "keep away from babies" name children without being a claim
# that the product is for them.
_WARNING = re.compile(r"\b(?:not|never|isn't|no|keep away)\b[^.;!]*", re.I)


def _child_claim(text: str) -> bool:
    return bool(_CHILD_CLAIM.search(_WARNING.sub(" ", text)))


def looks_like_age_claim(text: str) -> bool:
    """An age and nothing else, as opposed to a claim that says "kids" or shows a character.

    Section 5's two halves disagree specifically about age-only evidence, so the
    distinction has to be explicit rather than left to a scorer.
    """
    return bool(_AGE_CLAIM.search(text)) and not _child_claim(text)


@dataclass(frozen=True)
class WeightedSignal:
    signal: Signal
    tier: EvidenceTier

    @property
    def weight(self) -> int:
        return self.tier.value


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reasons: tuple[str, ...]
    in_scope_score: int
    out_of_scope_score: int
    ambiguous_score: int
    naive_union: Verdict
    spec_caveats: tuple[str, ...] = field(default_factory=tuple)
    decisive: tuple[WeightedSignal, ...] = field(default_factory=tuple)

    @property
    def contradicts_naive_union(self) -> bool:
        """Whether adjudication reached a different answer than the flat OR would have."""
        return self.verdict is not self.naive_union

    def __str__(self) -> str:
        head = (f"{self.verdict.value} (in={self.in_scope_score} out={self.out_of_scope_score} "
                f"ambiguous={self.ambiguous_score}; flat-union would say {self.naive_union.value})")
        return "\n".join([head, *(f"  - {r}" for r in self.reasons)])


def naive_union_verdict(consolidated: Consolidated) -> Verdict:
    """The easy way: any in-scope signal wins.

    Kept in the API so a report can show the cheaper answer beside the adjudicated one.
    """
    if consolidated.of_kind("in_scope_signals"):
        return Verdict.IN_SCOPE
    if consolidated.of_kind("out_of_scope_signals"):
        return Verdict.OUT_OF_SCOPE
    return Verdict.ABSTAIN


def _tiers(consolidated: Consolidated) -> dict[str, EvidenceTier]:
    return {
        rec.get("image", ""): TIER_BY_IMAGE_TYPE.get(
            str(rec.get("image_type", "")).strip().lower(), _DEFAULT_TIER
        )
        for rec in consolidated.per_image
    }


def _weigh(signals: tuple[Signal, ...], tiers: dict[str, EvidenceTier]) -> list[WeightedSignal]:
    return [WeightedSignal(s, tiers.get(s.image, _DEFAULT_TIER)) for s in signals]


def _score(weighed: list[WeightedSignal]) -> int:
    """Every fact seen on the pack or the object counts. A staged photo counts once.

    One composed scene described in three phrases is still one scene. Counting the phrases let
    a talkative reply about a single staged photo decide a case on its own.
    """
    staged = {w.signal.image for w in weighed if w.tier is EvidenceTier.STAGED}
    return len(staged) + sum(w.weight for w in weighed if w.tier is not EvidenceTier.STAGED)


def _is_claim(signal: Signal, visible_text: dict[str, str]) -> bool:
    """A claim that the product is for children, which is what section 5 puts first.

    A photo of a box also shows its colours. "Bright packaging" is a cue to be weighed, not a
    claim that settles the case.
    """
    words = signal.text.casefold()
    return bool(
        _child_claim(signal.text)
        or _CHARACTER.search(signal.text)
        or words in visible_text.get(signal.image, "")
    )


def _visible_text(consolidated: Consolidated) -> dict[str, str]:
    found = {}
    for record in consolidated.per_image:
        seen = record.get("visible_text") or []
        lines = seen if isinstance(seen, list) else [seen]
        found[record.get("image", "")] = "\n".join(str(x) for x in lines).casefold()
    return found


def adjudicate(
    consolidated: Consolidated,
    *,
    sop_findings: tuple[Finding, ...] = (),
    min_margin: int = 2,
) -> Decision:
    """Weigh evidence by tier, apply section 5's precedence, and abstain when it self-conflicts.

    `min_margin` is the weighted lead one side needs. It defaults to 2 -- one OBJECT-tier
    observation -- so a single STAGED signal never decides a compliance question on its own.
    """
    tiers = _tiers(consolidated)
    in_w = _weigh(consolidated.of_kind("in_scope_signals"), tiers)
    out_w = _weigh(consolidated.of_kind("out_of_scope_signals"), tiers)
    amb_w = _weigh(consolidated.of_kind("ambiguous_signals"), tiers)

    in_score = _score(in_w)
    out_score = _score(out_w)
    amb_score = _score(amb_w)
    naive = naive_union_verdict(consolidated)
    reasons: list[str] = []
    caveats: list[str] = []

    unread = [str(f.get("image", "?")) for f in consolidated.failures]
    if unread:
        reasons.append(f"{len(unread)} image(s) could not be read: {', '.join(unread)}")

    if not in_w and not out_w:
        return Decision(
            Verdict.ABSTAIN,
            (*reasons, "no in-scope or out-of-scope evidence in any image; "
             f"{len(amb_w)} ambiguous observation(s) cannot decide"),
            in_score, out_score, amb_score, naive,
        )

    # Section 5, first sentence: a real claim that it is for children takes precedence.
    # Second sentence: an AGE alone does not, when everything else points to an adult.
    # Where both apply, the policy contradicts itself -- so decline rather than pick.
    non_age_in = [w for w in in_w if not looks_like_age_claim(w.signal.text)]
    age_only_in = bool(in_w) and not non_age_in

    if age_only_in and out_w:
        conflict = [f for f in sop_findings if f.rule == "precedence-vs-qualifier"]
        caveats.extend(
            f"{f.rule} at {','.join(f'L{n}' for n in f.lines)}" for f in conflict
        )
        reasons.append(
            "the only in-scope evidence is an age claim, and out-of-scope evidence is "
            "present: section 5 says a single in-scope claim takes precedence AND that an "
            "age claim alone is not sufficient against signs of an adult product. The "
            "specification does not decide this case"
        )
        reasons.append(
            f"age evidence: {'; '.join(w.signal.text for w in in_w)} | "
            f"adult evidence: {'; '.join(w.signal.text for w in out_w)}"
        )
        return Decision(
            Verdict.ABSTAIN, tuple(reasons), in_score, out_score, amb_score, naive,
            tuple(caveats), tuple(in_w + out_w),
        )

    # Section 5 grants precedence over "every sign of an adult's helmet" -- it says nothing about
    # UNCERTAINTY. Ambiguity at PRINTED tier ("text is partly obscured") is doubt about the
    # printed material itself, so it withdraws the shortcut rather than being outranked by
    # it. Lower-tier ambiguity does not: doubt about a staged photo cannot unseat a legible
    # printed claim. Found by a test that expected the shortcut to yield and it did not.
    printed_doubt = [w for w in amb_w if w.tier is EvidenceTier.PRINTED]
    texts = _visible_text(consolidated)
    printed_in = [
        w for w in non_age_in
        if w.tier is EvidenceTier.PRINTED and _is_claim(w.signal, texts)
    ]
    if printed_in and printed_doubt:
        reasons.append(
            f"a printed in-scope claim is present but so is printed-tier uncertainty "
            f"({'; '.join(w.signal.text for w in printed_doubt)}), so section 5's "
            "precedence shortcut does not apply and the evidence is weighed instead"
        )
    if printed_in and not printed_doubt:
        reasons.append(
            "section 5 precedence: a printed in-scope claim outranks signs of an adult product — "
            + "; ".join(f"{w.signal.text!r} ({w.signal.image})" for w in printed_in)
        )
        if out_w:
            reasons.append(
                f"{len(out_w)} out-of-scope signal(s) present and overridden, not ignored: "
                + "; ".join(w.signal.text for w in out_w)
            )
        return Decision(
            Verdict.IN_SCOPE, tuple(reasons), in_score, out_score, amb_score, naive,
            tuple(caveats), tuple(printed_in),
        )

    margin = in_score - out_score
    if abs(margin) < min_margin:
        reasons.append(
            f"weighted evidence is too close to call: in={in_score} vs out={out_score}, "
            f"margin {margin:+d} under the required {min_margin}"
        )
        if amb_score:
            reasons.append(f"and {len(amb_w)} ambiguous observation(s) worth {amb_score}")
        return Decision(
            Verdict.ABSTAIN, tuple(reasons), in_score, out_score, amb_score, naive,
            tuple(caveats), tuple(in_w + out_w),
        )

    if amb_score >= abs(margin):
        reasons.append(
            f"ambiguous evidence ({amb_score}) is worth at least the deciding margin "
            f"({abs(margin)}), so the lead is not safe: "
            + "; ".join(w.signal.text for w in amb_w)
        )
        return Decision(
            Verdict.ABSTAIN, tuple(reasons), in_score, out_score, amb_score, naive,
            tuple(caveats), tuple(amb_w),
        )

    if unread and margin < 0:
        # One printed claim on an unread image would reverse this, and OUT_OF_SCOPE is the
        # verdict that lets a product through.
        reasons.append(
            f"the images that were read favour OUT_OF_SCOPE by {abs(margin)}, but an unread "
            "image could hold a printed claim that takes precedence"
        )
        return Decision(
            Verdict.ABSTAIN, tuple(reasons), in_score, out_score, amb_score, naive,
            tuple(caveats), tuple(out_w),
        )

    won = in_w if margin > 0 else out_w
    verdict = Verdict.IN_SCOPE if margin > 0 else Verdict.OUT_OF_SCOPE
    reasons.append(
        f"weighted evidence favours {verdict.value} by {abs(margin)} "
        f"(in={in_score}, out={out_score}), tiers "
        + ", ".join(f"{w.signal.image}:{w.tier.name}" for w in won)
    )
    return Decision(
        verdict, tuple(reasons), in_score, out_score, amb_score, naive,
        tuple(caveats), tuple(won),
    )
