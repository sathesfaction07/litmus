# Litmus

**Before you ask an AI to follow a policy, check the policy.**

A shop wants an AI to look at product pictures and sort them by a written policy. If the AI
does badly, people blame the AI. Often the policy is at fault: two of its rules give opposite
answers for the same product, or a rule needs something that no picture shows. A better AI
can't fix that.

Litmus reads the policy first and lists such rules, with their line numbers. Then it sorts the
pictures. Where the policy gives no clear answer, it says so instead of guessing.

## In plain words

- **The example:** an invented policy of 82 lines that decides which bicycle helmets are
  children's helmets ([read it](sop/childrens-helmets.md)). Its mistakes were planted, so that
  there is something to find.
- **What Litmus finds:** 15 findings across 7 rules. For example, one line says that a claim on
  the box comes before everything else. The next line says that an age on the box isn't enough. For a
  racing helmet in a box marked "Ages 8+", those two lines give opposite answers.
- **What it does with that:** it answers "can't decide" for such a helmet and names the line, so
  that a person can repair the policy.
- **What it doesn't show:** no real AI has been called and no real products were sorted. The
  AI's replies in the tests were written by hand.

## Try it

You need Python 3.10 or newer. No account, no key and no internet connection after installing.

```bash
bash setup.sh
```

This installs Litmus, runs the tests and shows seven results one after another. Or by hand:

```bash
python3 -m venv .venv && ./.venv/bin/pip install -e ".[dev]"
./.venv/bin/python -m pytest tests/ -q          # 215 passed, 99% coverage
./.venv/bin/python scripts/check_claims.py      # checks every number on this page
```

See every finding in the example policy:

```python
from pathlib import Path
from sop_screen import lint_text

for finding in lint_text(Path("sop/childrens-helmets.md").read_text(encoding="utf-8")):
    print(finding)
```

To check your own policy, put its path there. Litmus knows a limited set of wordings, so an empty
list doesn't prove that a policy is sound.

## What can be wrong with a rule

| Kind | What it means | In the example |
|---|---|---|
| `UNDECIDABLE` (9) | Two rules give opposite answers for the same product | "7 years and up is out" and "3-8 years is in" |
| `UNEVALUABLE` (5) | The rule needs something that isn't in a picture | The price, or an age stored in the shop's catalogue |
| `UNLEARNABLE` (1) | The rule is a list of names, so a new name has no rule | "Halfpipe Junior helmets are in" |

## How it works

```
  policy ─────► lint.py ─────► findings, with line numbers
                                  │                    │
                     rules that no picture             │ rules that contradict
                     can answer are left out           │ each other
                                  ▼                    ▼
  pictures ───► model.py ───► extract.py ───► adjudicate.py ───► in / out / can't decide
                asks only for   reads the       weighs what was         │
                what is visible reply           seen, and where         ▼
                                                                   metrics.py
```

1. **Check the policy** (`lint.py`). It reads the policy rule by rule, turns ages into months and
   compares them. Age rules for different shops aren't compared, because no helmet meets both.
2. **Ask only for what is visible** (`model.py`). Rules that need a price or a catalogue field are
   taken out of the question, and the question says so. An AI that is asked for something it
   can't see will often make it up.
3. **Read the reply without changing it** (`extract.py`). It repairs a broken reply only if it
   can't be read as it is, and never touches text in quotation marks. If there is no safe repair,
   the picture counts as unread.
4. **Decide, or decline** (`adjudicate.py`). What is printed on the box counts for more than the
   look of the helmet, and that counts for more than a staged photo. See the table below.
5. **Score it fairly** (`metrics.py`). It always shows how many cases were declined, and what you
   would get by giving the same answer every time.

| Where it was seen | Counts | Why |
|---|---|---|
| `packaging`, `label` | 3 | The maker printed it |
| `product` | 2 | You can see it on the helmet itself |
| `in_use`, `advert`, `other` | 1 | Somebody arranged the picture |

These three weights are a choice, not a measurement. One side needs a lead of at least 2 to win
(`min_margin`), so a single staged photo never decides. A staged photo counts once, however many
phrases describe it.

The easy way is to say "in" as soon as any picture shows any sign of it. Litmus reports that answer
next to its own, so you can see where they differ.

## Use it in a program

```python
import json
from pathlib import Path
from sop_screen import (
    StubClient, adjudicate, build_prompt, collect, consolidate, lint_text,
)

policy = Path("sop/childrens-helmets.md").read_text(encoding="utf-8")
findings = tuple(lint_text(policy))

def seen(image_type, in_scope=(), out_of_scope=()):
    return json.dumps({
        "image_type": image_type, "description": "", "visible_text": [],
        "in_scope_signals": list(in_scope), "out_of_scope_signals": list(out_of_scope),
        "ambiguous_signals": [],
    })

# StubClient gives back replies written here. BedrockClient asks a real model instead.
replies = {
    "01_scene.jpg": seen("in_use", in_scope=["cheerful colours in the photo"]),
    "02_product.jpg": seen("product", out_of_scope=["long pointed shell", "head size 60 cm"]),
}
images = {name: name.encode() for name in replies}      # with a real client: the file's bytes
prompt = build_prompt(policy, findings)
merged = consolidate(collect(images, StubClient(replies), prompt))

decision = adjudicate(merged, sop_findings=findings, min_margin=2)
print(decision)                     # the answer, the reasons and the easy way's answer
decision.spec_caveats               # the findings that made it decline
decision.contradicts_naive_union    # whether it differs from the easy way
```

`BedrockClient` calls Claude on Amazon Bedrock and costs money. It has only been tested against a
stand-in.

## Why "98% accurate" can mean nothing

Suppose 2 in 100 helmets are children's helmets. A check that misses 7 in 10 of them still scores
98.11%. Saying "not a child's helmet" every time scores 98.00% and finds none:

```
n=10000  decided=10000  abstained=0  coverage=100.0%
selective accuracy (on decided)      98.11%
accuracy, abstention counted wrong   98.11%
always-commonest-class baseline      98.00%
lift over that baseline              +0.11%
balanced accuracy (mean recall)      64.75%
macro F1                             68.94%

class             support  base rate   recall  precision
IN_SCOPE              200      2.0%    30.0%      55.0%
OUT_OF_SCOPE         9800     98.0%    99.5%      98.6%
```

This is arithmetic with made-up numbers, not a result of Litmus. `evaluate` prints this table for
your own answers, and its numbers are compared with scikit-learn's in the tests. Declining is
reported too: a tool that declines everything never makes a mistake, and is no use.

## Tests

215 passed, with 99% of the code covered. They need no account and no internet.

- **The checker must find, and must stay quiet.** A sound policy gives no findings. Then one mistake
  at a time is added to it, and each must be found (`TestPlantedContradictionsAreCaught`).
- **The scoring must be able to say no.** If declining is random, the curve doesn't rise
  (`test_curve_does_not_rise_on_an_uninformative_signal`).
- **The comparison with scikit-learn must be able to fail**
  (`test_the_crosscheck_actually_fires_on_disagreement`).
- **Repairing every reply does harm.** One test writes such a repair and shows that it changes good
  replies without an error (`test_a_careless_repair_silently_changes_valid_input`).

## Found later, by using it

The tests passed while these were wrong. Each now has a test that failed on the old code.

| What was wrong | Now |
|---|---|
| "Head size under 52 cm" was read as "everyone under 52 years" | A number with another unit is not an age |
| Two separate bullet points were reported as one rule that contradicts itself | Each point is read on its own |
| Declining cases **lowered the bar**: a check that always says "out" and skips half the cases seemed to beat it by 50 points | The bar is measured on the same cases, so its lead is 0 |
| If a reply gave one phrase instead of a list, **every letter became a sign** | One phrase is one sign |
| A picture that couldn't be read was ignored, and the product could still be cleared | It isn't cleared while a picture is unread |
| A reply with fields missing counted as "this picture shows nothing" | It counts as unread |
| Three phrases about one staged photo decided a case alone | A staged photo counts once |
| Bright colours on a box settled the case, although section 5 gives that power only to a claim | Only a claim that it is for children comes first |
| `8+`, `3 and up` and `Age: 8` were not seen as ages | They are, in 24 wordings that are tested |
| A worked example below a table still named a catalogue field in the question to the AI | Found and left out |
| `"14 and up = out (but does not override an IN_SCOPE claim)"` was read as in | The answer the rule gives is read, not the one it mentions |
| A quote mark before the reply, a second reply or a repeated field lost or changed evidence | The first is read, the other two are refused |
| Shrinking a picture turned a clear background black, lost its rotation and made print unreadable | White background, upright, and never below quality 50 |
| A PNG named `.jpg` was sent with the wrong type | The type comes from the file's contents |

## What it can't do

- It finds only the wordings it knows. A contradiction written in another way is missed.
- The names and groups (which helmets are cartoon helmets) have to be given to it.
- It sorts by age, claims and names. A policy about something else needs its own word lists in
  `adjudicate.py` and `lint.py`.
- It has never been tried on real products, so this page makes no claim about how often it is
  right.

## More

[ARCHITECTURE.md](ARCHITECTURE.md) explains how the parts fit together, and
[docs/adr](docs/adr) gives the reasons for four decisions. Python only, no other packages needed to
run it. The tests also use `pytest`, `ruff`, `scikit-learn` and `pillow`.
