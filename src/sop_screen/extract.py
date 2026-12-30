"""Turning a model's reply into evidence, without damaging it on the way in.

Three things here, each with an easy way that goes wrong:

1. `parse_model_json` -- repairing every reply before parsing it also changes replies that
   were fine. A repair that adds a missing colon can turn `The box says "Ages 3+" 5 sizes`
   into `The box says "Ages 3+": 5 sizes`. That still parses, so nobody notices. Here: parse
   first, repair only on failure, never touch anything inside a string, check again after
   every step, and report which repairs were used.

2. `consolidate` -- one merged list of signals can't say which picture showed what. Signals
   here carry their source image.

3. `prepare_image` -- a PNG with a clear background can't be saved as a JPEG as it is. Here
   it is laid on white first, and the shrinking has a floor.

This module knows nothing about any particular model or provider.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ImagePreparationError",
    "ParsedPayload",
    "Signal",
    "UnparseableResponse",
    "consolidate",
    "parse_model_json",
    "prepare_image",
    "REQUIRED_FIELDS",
    "SIGNAL_FIELDS",
]

REQUIRED_FIELDS = (
    "image_type",
    "description",
    "visible_text",
    "in_scope_signals",
    "out_of_scope_signals",
    "ambiguous_signals",
)
SIGNAL_FIELDS = ("in_scope_signals", "out_of_scope_signals", "ambiguous_signals")


class UnparseableResponse(ValueError):
    """No repair produced valid JSON. Carries the original text for the report."""

    def __init__(self, text: str, attempted: tuple[str, ...]) -> None:
        super().__init__(
            f"could not parse model response after attempting {list(attempted)}; "
            f"{len(text)} chars, starts {text[:80]!r}"
        )
        self.text = text
        self.attempted = attempted


class ImagePreparationError(ValueError):
    """The image could not be brought under the size limit."""


@dataclass(frozen=True)
class ParsedPayload:
    data: dict[str, Any]
    repairs: tuple[str, ...] = ()

    @property
    def was_clean(self) -> bool:
        """True when the reply parsed as sent. A repaired payload is weaker evidence and
        a report should be able to say so."""
        return not self.repairs


# ------------------------------------------------------------------ string-aware repairs


def _spans_outside_strings(text: str) -> list[tuple[int, int]]:
    """Index ranges that are NOT inside a JSON string literal."""
    spans, start, i, n = [], 0, 0, len(text)
    in_str = esc = False
    while i < n:
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
                start = i + 1
        elif ch == '"':
            spans.append((start, i))
            in_str = True
        i += 1
    if not in_str:
        spans.append((start, n))
    return spans


def _strip_fence(text: str) -> str:
    t = text.strip()
    if not t.startswith("```"):
        return text
    t = t.split("\n", 1)[1] if "\n" in t else t[3:]
    if t.rstrip().endswith("```"):
        t = t.rstrip()[:-3]
    return t.strip()


def _extract_object(text: str) -> str:
    """The outermost balanced {...}, ignoring braces inside strings.

    Covers the common failure of a model prefacing or trailing the object with prose.
    """
    depth = start = -1
    in_str = esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            # Before the object there is only prose, where a quote mark opens nothing:
            # 'a 5" visor: {...}'.
            in_str = depth > 0
        elif ch == "{":
            if depth < 0:
                depth, start = 0, i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0:
                # Two objects, such as a draft and a correction: no way to tell which is meant.
                return text if _holds_an_object(text[i + 1 :]) else text[start : i + 1]
    return text


def _holds_an_object(text: str) -> bool:
    at = text.find("{")
    while at != -1:
        try:
            if json.JSONDecoder().raw_decode(text, at)[0]:
                return True
        except json.JSONDecodeError:
            pass
        at = text.find("{", at + 1)
    return False


def _insert_missing_colons(text: str) -> str:
    """Insert `:` between an object KEY and its value, and nowhere else.

    It only fires in a key slot -- directly after `{` or after `,` whose innermost container is an
    object -- so a quoted run inside a string value, or a malformed array like
    `["a" "b"]`, is left alone. Declining to guess is the point: a guess
    here changes the evidence.
    """
    out: list[str] = []
    stack: list[str] = []
    in_str = esc = key_slot = False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
                if key_slot and stack and stack[-1] == "{":
                    j = i + 1
                    while j < n and text[j] in " \t\r\n":
                        j += 1
                    if j < n and text[j] != ":":
                        out.append(":")
                    key_slot = False
            i += 1
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
            key_slot = ch == "{"
        elif ch in "}]":
            if stack:
                stack.pop()
            key_slot = False
        elif ch == ",":
            key_slot = bool(stack) and stack[-1] == "{"
        elif ch == ":":
            key_slot = False
        out.append(ch)
        i += 1
    return "".join(out)


def _drop_trailing_commas(text: str) -> str:
    keep = list(text)
    for lo, hi in _spans_outside_strings(text):
        segment = text[lo:hi]
        for off, ch in enumerate(segment):
            if ch != ",":
                continue
            rest = segment[off + 1 :].lstrip()
            if rest[:1] in ("}", "]"):
                keep[lo + off] = ""
    return "".join(keep)


_REPAIRS = (
    ("strip_fence", _strip_fence),
    ("extract_object", _extract_object),
    ("insert_missing_colons", _insert_missing_colons),
    ("drop_trailing_commas", _drop_trailing_commas),
)


def parse_model_json(text: str) -> ParsedPayload:
    """Parse a model reply, repairing only if it does not already parse.

    Repairs are cumulative and each is validated by re-parsing, so a repair that does not
    help is still recorded only if it changed the text and the result eventually parsed.
    """
    try:
        return ParsedPayload(_require_object(_loads(text)))
    except (json.JSONDecodeError, TypeError):
        pass

    current, applied = text, []
    for name, fn in _REPAIRS:
        nxt = fn(current)
        if nxt != current:
            applied.append(name)
            current = nxt
        try:
            return ParsedPayload(_require_object(_loads(current)), tuple(applied))
        except (json.JSONDecodeError, TypeError):
            continue
    raise UnparseableResponse(text, tuple(n for n, _ in _REPAIRS))


def _loads(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_no_repeated_keys)


def _no_repeated_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """`json` keeps the last of two equal keys and drops the first list without a word."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise TypeError("the reply gives the same field twice")
    return found


def _require_object(obj: Any) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise TypeError(f"expected a JSON object, got {type(obj).__name__}")
    return obj


# ------------------------------------------------------------------------- consolidation


@dataclass(frozen=True)
class Signal:
    """One observation, and the image it came from. Provenance is not optional."""

    text: str
    image: str
    kind: str


@dataclass(frozen=True)
class Consolidated:
    per_image: tuple[dict[str, Any], ...]
    signals: tuple[Signal, ...]
    failures: tuple[dict[str, str], ...] = field(default_factory=tuple)

    def of_kind(self, kind: str) -> tuple[Signal, ...]:
        return tuple(s for s in self.signals if s.kind == kind)

    def images_supporting(self, kind: str) -> tuple[str, ...]:
        seen: list[str] = []
        for s in self.signals:
            if s.kind == kind and s.image not in seen:
                seen.append(s.image)
        return tuple(seen)


def _as_list(value: Any) -> list[Any]:
    """One observation is often sent as a bare string. Looping over that string made every
    LETTER of it a signal."""
    if value is None:
        return []
    return [value] if isinstance(value, str) else value


def _unusable(data: dict[str, Any]) -> str | None:
    """Why this reply can't count as having looked at the image, or None."""
    missing = [f for f in ("image_type", *SIGNAL_FIELDS) if f not in data]
    if missing:
        return f"the reply leaves out {', '.join(missing)}"
    for kind in SIGNAL_FIELDS:
        items = _as_list(data[kind])
        if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
            return f"{kind} is not a list of phrases"
    return None


def consolidate(results: dict[str, ParsedPayload | Exception]) -> Consolidated:
    """Merge per-image payloads, KEEPING the per-image records and signal provenance.

    Deduplication is by (text, kind, image) rather than by text alone: the same
    observation seen in three images is three pieces of evidence, and collapsing them
    throws away the only thing that distinguishes a corroborated signal from a one-off.
    """
    per_image: list[dict[str, Any]] = []
    signals: list[Signal] = []
    failures: list[dict[str, str]] = []

    for image in sorted(results):
        outcome = results[image]
        if isinstance(outcome, Exception):
            failures.append({"image": image, "error": str(outcome)})
            continue
        problem = _unusable(outcome.data)
        if problem:
            failures.append({"image": image, "error": problem})
            continue
        record = dict(outcome.data)
        record["image"] = image
        record["repairs"] = list(outcome.repairs)
        per_image.append(record)
        for kind in SIGNAL_FIELDS:
            seen: set[str] = set()
            for item in _as_list(record[kind]):
                text = " ".join(item.split())
                if text and text.casefold() not in seen:
                    seen.add(text.casefold())
                    signals.append(Signal(text, image, kind))

    return Consolidated(tuple(per_image), tuple(signals), tuple(failures))


# ---------------------------------------------------------------------- image preparation

MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
# Not lower than 50: below that small print goes first, and a printed age is the best evidence
# there is. A smaller picture at good quality keeps more of it.
_QUALITY_LADDER = (85, 70, 50)
_MIN_EDGE = 32


def _sniff(data: bytes) -> str | None:
    """The real type. Files are often named .jpg whatever they hold, and an API refuses a
    picture whose declared type is wrong."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def prepare_image(data: bytes, suffix: str, max_bytes: int) -> tuple[bytes, str]:
    """Return bytes within `max_bytes`, converting to JPEG only if shrinking is needed.

    Raises rather than returning an oversized payload: sending it anyway turns a local,
    explainable failure into a remote one with a worse message.
    """
    media = _sniff(data) or MEDIA_TYPES.get(suffix.lower())
    if len(data) <= max_bytes and media:
        return data, media

    try:
        import io

        from PIL import Image, ImageOps
    except ImportError as e:  # pragma: no cover - depends on the optional extra
        raise ImagePreparationError(
            f"image is {len(data)} bytes (limit {max_bytes}), type {media or 'unknown'}, and "
            "Pillow is not installed, so it cannot be converted; install the 'bedrock' extra"
        ) from e

    try:
        img = Image.open(io.BytesIO(data))
        # The rotation is stored beside the pixels and is lost on saving, which would leave
        # printed text sideways.
        img = ImageOps.exif_transpose(img)
        if "A" in img.getbands() or "transparency" in img.info:
            # JPEG has no alpha channel. Dropping it turns a clear background black, so the
            # picture is laid on white first.
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise ImagePreparationError(f"not a readable image: {e}") from e

    def encode(im, quality: int) -> bytes:
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()

    for quality in _QUALITY_LADDER:
        out = encode(img, quality)
        if len(out) <= max_bytes:
            return out, "image/jpeg"

    out = encode(img, _QUALITY_LADDER[-1])
    while len(out) > max_bytes and min(img.size) > _MIN_EDGE:
        img = img.resize((max(int(img.width * 0.75), 1), max(int(img.height * 0.75), 1)))
        out = encode(img, _QUALITY_LADDER[-1])
    if len(out) > max_bytes:
        raise ImagePreparationError(
            f"could not reach {max_bytes} bytes; smallest attempt was {len(out)} at "
            f"{img.size} and the {_MIN_EDGE}px floor was reached"
        )
    return out, "image/jpeg"
