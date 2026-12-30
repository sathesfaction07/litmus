"""Faults found by reading the code and using the library, after the first tests all passed."""

from __future__ import annotations

import io
import json
import math

import pytest
from PIL import Image

from sop_screen import (
    Verdict,
    adjudicate,
    build_prompt,
    consolidate,
    crosscheck_with_sklearn,
    evaluate,
    implied_accuracy,
    lint_text,
    parse_model_json,
    prepare_image,
    risk_coverage_curve,
)
from sop_screen.adjudicate import looks_like_age_claim
from sop_screen.extract import ImagePreparationError, UnparseableResponse

IN, OUT, ABSTAIN = Verdict.IN_SCOPE, Verdict.OUT_OF_SCOPE, Verdict.ABSTAIN


def reply(image_type="product", **fields):
    body = {"image_type": image_type, "description": "", "visible_text": [],
            "in_scope_signals": [], "out_of_scope_signals": [], "ambiguous_signals": []}
    return {**body, **fields}


def merged(**images):
    return consolidate({
        name: body if isinstance(body, Exception) else parse_model_json(json.dumps(body))
        for name, body in images.items()
    })


class TestScoringWithAbstention:
    def test_declining_cases_does_not_lower_the_baseline(self):
        """Always saying OUT and skipping half the cases is still a constant function."""
        report = evaluate([OUT] * 50 + [ABSTAIN] * 50, [OUT.value] * 100)
        assert report.majority_baseline_accuracy == 1.0
        assert report.lift_over_baseline == 0.0

    def test_base_rate_and_recall_count_the_declined_cases(self):
        report = evaluate([IN, ABSTAIN, OUT, OUT], [IN.value] * 2 + [OUT.value] * 2)
        assert report.base_rates[IN.value] == 0.5
        assert report.per_class[IN.value].recall == 1.0
        assert report.recall_counting_abstention(IN.value) == 0.5
        assert "IN_SCOPE=50.0%" in str(report)

    def test_nothing_decided_is_not_an_accuracy_of_zero(self):
        assert "(on decided)      n/a" in str(evaluate([ABSTAIN], [IN.value]))
        assert math.isnan(risk_coverage_curve([(IN, 0.5, IN.value)], [0.9])[0][2])

    def test_a_class_that_was_only_predicted_still_agrees_with_sklearn(self):
        crosscheck_with_sklearn([IN, OUT], [OUT.value, OUT.value])

    def test_an_impossible_recall_is_refused(self):
        with pytest.raises(ValueError, match="recall"):
            implied_accuracy(0.02, 30, 0.995)


class TestReplies:
    def test_one_phrase_instead_of_a_list_is_one_signal(self):
        found = merged(a=reply(in_scope_signals="bright colours"))
        assert [s.text for s in found.signals] == ["bright colours"]

    @pytest.mark.parametrize("body", [
        {}, {"image_type": "label", "in_scope_signals": ["kids"]},
        reply(in_scope_signals=[{"text": "kids"}]), reply(out_of_scope_signals=3),
    ])
    def test_an_incomplete_reply_is_a_failed_image(self, body):
        found = merged(a=body)
        assert not found.per_image and len(found.failures) == 1

    def test_a_quote_mark_in_the_text_before_the_object(self):
        assert parse_model_json('It has a 5" visor: {"a": 1}').data == {"a": 1}

    @pytest.mark.parametrize("text", [
        '{"a": ["x"]}\nCorrection: {"a": []}', '{"a": ["x"], "a": []}',
    ])
    def test_two_answers_are_refused_rather_than_one_picked(self, text):
        with pytest.raises(UnparseableResponse):
            parse_model_json(text)


class TestVerdicts:
    def test_an_unread_image_stops_a_product_being_cleared(self):
        out = reply(out_of_scope_signals=["pointed racing shell", "head size 60 cm"])
        assert adjudicate(merged(a=out)).verdict is OUT
        decision = adjudicate(merged(a=out, box=UnparseableResponse("?", ())))
        assert decision.verdict is ABSTAIN
        assert "box" in decision.reasons[0]

    def test_one_staged_photo_does_not_decide_however_it_is_described(self):
        scene = reply("in_use", in_scope_signals=["bright colours", "Bright Colours",
                                                     "sunny park", "rounded look"])
        decision = adjudicate(merged(a=scene))
        assert (decision.verdict, decision.in_scope_score) == (ABSTAIN, 1)

    def test_the_colour_of_a_box_is_not_a_claim(self):
        decision = adjudicate(merged(
            box=reply("packaging", in_scope_signals=["bright packaging"]),
            a=reply(out_of_scope_signals=["pointed racing shell", "size 60 cm", "dark colour"]),
        ))
        assert decision.verdict is OUT

    def test_words_read_from_the_box_are_a_claim(self):
        box = reply("packaging", in_scope_signals=["Perfect for little ones"],
                    visible_text=["PERFECT FOR LITTLE ONES"])
        out = reply(out_of_scope_signals=["pointed racing shell", "head size 60 cm"])
        assert adjudicate(merged(box=box, a=out)).verdict is IN

    # The first 13 were used to write the rule. The other 24 were written before it was run.
    @pytest.mark.parametrize("text", [
        "8+", "For 8+", "Age: 8+", "3 and up", "suitable from 3 years", "36m+", "3\u20136 years",
        "8 years old", "aged 5", "not for kids, ages 14+",
        "small parts, not for children under 3",
        "AGE 3+", "3 yrs & up", "Recommended for ages 5 to 10", "4+", "for ages: 6-12",
        "12 months and older", "Ages 6 & over", "18m+", "over 3 years",
        "Suitable for ages 3 and above", "Not suitable for children under 36 months",
        "5-7 yrs", "Age 10 to adult",
    ])
    def test_an_age_and_nothing_else(self, text):
        assert looks_like_age_claim(text)

    @pytest.mark.parametrize("text", [
        "500+ pieces", "childproof cap",
        "100+ LEDs", "2 year warranty", "over 50 parts", "1:18 scale", "made in 2019",
        "kids helmet ages 3+", "child-resistant latch", "size 44 of 60", "batteries: 3 x AAA",
        "from 1965 series", "kids 4-8 years",
    ])
    def test_not_an_age_or_not_only_an_age(self, text):
        assert not looks_like_age_claim(text)


class TestPolicy:
    def test_no_catalog_field_is_left_in_the_prompt(self, sop_text, sop_findings):
        prompt = build_prompt(sop_text, sop_findings)
        for name in ("rider_min_age", "age_note"):
            assert name in sop_text and name not in prompt

    def test_the_verdict_is_what_the_clause_assigns_not_what_it_mentions(self):
        text = ("# S\n\n14 years and up = out of scope (does NOT override an IN_SCOPE claim).\n"
                "\n12-16 years is IN_SCOPE.\n")
        assert [f.lines for f in lint_text(text)] == [(3, 5)]

    @pytest.mark.parametrize("rule", [
        "3 years and older", "3 years+", "over 3 years", "3 and up", "2 to 9 years",
        "2\u20139 years", "under 9 years",
    ])
    def test_common_ways_to_write_an_age_band(self, rule):
        found = lint_text(f"# S\n\n{rule} is OUT_OF_SCOPE.\n\n4-6 years is IN_SCOPE.\n")
        assert [f.rule for f in found] == ["age-band-overlap"]


class TestPictures:
    def _png(self, mode, size, colour) -> bytes:
        out = io.BytesIO()
        Image.new(mode, size, colour).save(out, format="PNG")
        return out.getvalue()

    def test_a_clear_background_becomes_white_not_black(self):
        data = self._png("RGBA", (1500, 1500), (0, 0, 0, 0))
        small, _ = prepare_image(data, ".png", len(data) - 1)
        assert Image.open(io.BytesIO(small)).convert("L").getpixel((9, 9)) > 250

    def test_a_turned_photo_stays_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        out = io.BytesIO()
        noise = Image.effect_noise((400, 200), 90)
        noise.save(out, format="JPEG", quality=100, exif=exif)
        small, _ = prepare_image(out.getvalue(), ".jpg", len(out.getvalue()) // 2)
        assert Image.open(io.BytesIO(small)).size == (200, 400)

    def test_the_type_comes_from_the_contents(self):
        data = self._png("RGB", (4, 4), "red")
        assert prepare_image(data, ".jpg", 10_000) == (data, "image/png")

    def test_a_broken_file_gives_the_documented_error(self):
        with pytest.raises(ImagePreparationError):
            prepare_image(b"\xff\xd8\xff" + b"x" * 100, ".jpg", 50)
