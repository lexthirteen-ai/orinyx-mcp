"""The identifiable-patient screen, run by `orinyx observe` and `orinyx verify` before anything
is sent.

A copy of the Orinyx API's list (the API's identifier screen is the source of truth; its
version is SCREEN_PATTERNS_SHA256, and `patterns_for` checks it against the API's):
identifier-shaped tokens that must not reach the API, which keeps claim text in its audit
record. A hit refuses the request and names the pattern, never the text it matched. This is
a pre-flight refusal, not verdict logic: nothing here decides a result.
"""

import logging
import math
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping

logger = logging.getLogger("orinyx_mcp.contract")

Patterns = tuple[tuple[str, re.Pattern[str]], ...]

SCREEN_PATTERNS: Patterns = (
    # Widened on 2026-10-21 to formats the screen missed, and narrowed the same night:
    # (555) 123-4567; a dashed date with a real day and month
    # and a FOUR-digit year ("03-04-1962"; "10-15-20 units" and "30-20-10 mg" are stepped
    # doses); a dotted date with a real day and month, its two-digit year only when no dose
    # unit follows ("3.4.62" yes, "12.5.25 mg" no); and MR#/MRN# in capitals ("Mr #2" is a
    # title). A spaced SSN was dropped: "CBC 140 40 1000" is a lab line. Measured with zero hits
    # over 35,416 strings of the repo's data and the KB's label text. Pinned by the MCP contract.
    ("phone", re.compile(r"\b\d{3}[-. ]\d{3}[-. ]\d{4}\b|\(\d{3}\)\s?\d{3}[-. ]\d{4}\b")),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (
        "date",
        re.compile(
            r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b"
            r"|(?<![\d.])(?:0?[1-9]|[12]\d|3[01])-(?:0?[1-9]|[12]\d|3[01])-\d{4}(?![\d.-])"
            r"|(?<![\d.])(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|[12]\d|3[01])\."
            r"(?:\d{4}(?![\d.-])|\d{2}(?![\d.-])(?![ \t]*(?:units?|iu|mg|mcg|g|ml|meq|mmol)\b))",
            re.I,
        ),
    ),
    ("long_number", re.compile(r"\b\d{7,}\b")),
    ("mrn", re.compile(r"\bMRN\b|(?-i:\bMRN?[ \t]?#)", re.I)),
)


def pattern_spec(patterns: Patterns = SCREEN_PATTERNS) -> list[list]:
    """A pattern list as data: [name, regex source, int(flags)] in screening order."""
    return [[name, pattern.pattern, int(pattern.flags)] for name, pattern in patterns]


# contract.digest(pattern_spec()): the version of this copy. Editing SCREEN_PATTERNS means
# updating this too (a test holds the two together).
SCREEN_PATTERNS_SHA256 = "6e1a521df99b554a9822b772286cacafa7ee9a7d4a5e6873d2cf411bd530a0e9"


def screen_strings(texts: Iterable[str | None], patterns: Patterns = SCREEN_PATTERNS) -> str | None:
    """None when every string passes; otherwise the name of the first pattern that hit."""
    for text in texts:
        if not text:
            continue
        for name, pattern in patterns:
            if pattern.search(text):
                return name
    return None


# The dose exemption, mirrored from the engine's identifier refusal: a 7+ digit number
# followed on the same line by a COUNT unit is a dose ("penicillin G 5000000 units IM",
# "interferon 3000000 international units"), not a record number; mass and volume units never
# exempt. Only the long-number rule relents; every other pattern reads the whole order. Not part
# of the pinned contract (the engine's copy lives outside SCREEN_PATTERNS too).
_COUNT_UNIT = r"(?:international[ \t]+units?|usp[ \t]+units?|million[ \t]+units?|units?|iu|miu|mu)"
_LOCAL_LONG_NUMBER = dict(SCREEN_PATTERNS)["long_number"].pattern
_LONG_NUMBER_NOT_A_DOSE = re.compile(rf"\b\d{{7,}}\b(?![ \t]?{_COUNT_UNIT}(?![A-Za-z]))", re.I)


def screen_orders(orders: Iterable[str | None], patterns: Patterns = SCREEN_PATTERNS) -> str | None:
    """`screen_strings` for order text, with the long-number dose exemption."""
    for text in orders:
        if not text:
            continue
        for name, pattern in patterns:
            if name == "long_number" and pattern.pattern == _LOCAL_LONG_NUMBER:
                # The exemption is for this copy's long-number rule only; a long-number rule
                # the API has since changed is read as the API wrote it.
                if _LONG_NUMBER_NOT_A_DOSE.search(text):
                    return name
            elif pattern.search(text):
                return name
    return None


# --- structured claims ---------------------------------------------------------------------
#
# The API screens a claims request field by field, with exemptions for text that is not an
# identifier there. The same rules are kept here, so a claims file the API accepts is not refused
# before it is sent. Like the dose exemption above, they are not part of the pinned contract.

_RAW_TEXT, _DRUG, _STRUCTURED, _OTHER = "rawText", "drug", "structuredValue", "another field"
_CLAIM_FIELDS = {
    "rawText": _RAW_TEXT,
    "raw_text": _RAW_TEXT,
    "drug": _DRUG,
    "structuredValue": _STRUCTURED,
    "structured_value": _STRUCTURED,
}
# A claim's `drug` is a name, or an RxCUI: a bare number of up to seven digits.
_RXCUI = re.compile(r"\s*\d{1,7}\s*")
# The numbers a dose claim states. Every other number is read as text.
_DOSE_NUMBERS = frozenset({"dose", "amount"})
# A tool name may carry its release date; a version may be a date or a build number.
_TOOL_NAME_EXEMPT = frozenset({"date"})
_TOOL_VERSION_EXEMPT = frozenset({"date", "long_number"})


# What the API deletes from every text it takes: the ASCII control characters except tab, line
# feed and carriage return. Python counts some of them (a form feed) as white space.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _without_control(text: str) -> str:
    return _CONTROL.sub("", unicodedata.normalize("NFC", text))


def as_stored(text: str) -> str:
    """The text as the API would keep it: control and format characters dropped, white space
    collapsed. Dropping them can join digits that looked apart."""
    kept = (ch for ch in _without_control(text) if unicodedata.category(ch) != "Cf")
    return " ".join("".join(kept).split())


def _hit(
    text: str, patterns: Patterns, exempt: frozenset[str] = frozenset(), *, order: bool = False
) -> str | None:
    """The first pattern that hits `text` as written, without control characters, or as stored.
    `order` text gets the long-number dose exemption."""
    rules = tuple(rule for rule in patterns if rule[0] not in exempt)
    return (screen_orders if order else screen_strings)(
        [text, _without_control(text), as_stored(text)], rules
    )


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _number_text(value: int | float) -> str:
    """The digits a person would read: a whole float without its `.0`."""
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return str(int(value))
    return str(value)


def _texts(value: object) -> Iterator[str]:
    """Every key, string and number inside a JSON value, at any depth. A key is read as written
    and with its letters spaced out, so digits inside `patient19620304` stand on their own."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, Mapping):
            for key, child in item.items():
                for name in (str(key), _without_control(str(key))):
                    yield name
                    yield re.sub(r"[A-Za-z_]+", " ", name)
                pending.append(child)
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, str):
            yield item
        elif _is_number(item):
            yield _number_text(item)


def _without_dose_numbers(value: object, claim_type: object) -> object:
    """A dose claim's structured value without the amounts it states at its top level."""
    if claim_type != "dose_range" or not isinstance(value, Mapping):
        return value
    return {
        key: item
        for key, item in value.items()
        if not (_without_control(str(key)).strip() in _DOSE_NUMBERS and _is_number(item))
    }


def screen_claim(claim: object, patterns: Patterns = SCREEN_PATTERNS) -> tuple[str, str] | None:
    """None when a claim passes; otherwise the field that holds an identifier-shaped token and
    the name of the pattern that hit. A field with no name of its own here is "another field":
    the name a file gives it could be the identifier."""
    if not isinstance(claim, Mapping):
        claim = {_OTHER: claim}
    claim_type = claim.get("claimType", claim.get("claim_type"))
    for key, value in claim.items():
        field = _CLAIM_FIELDS.get(key, _OTHER)
        exempt: frozenset[str] = frozenset()
        if field == _STRUCTURED:
            value = _without_dose_numbers(value, claim_type)
        elif field == _DRUG and isinstance(value, str) and _RXCUI.fullmatch(value):
            exempt = frozenset({"long_number"})
        elif field == _OTHER:
            value = {key: value}
        for text in _texts(value):
            hit = _hit(text, patterns, exempt, order=field == _RAW_TEXT)
            if hit:
                return field, hit
    return None


def screen_tool(
    name: object, version: object, patterns: Patterns = SCREEN_PATTERNS
) -> tuple[str, str] | None:
    """`screen_claim` for the name and version of the tool under test."""
    for field, value, exempt in (
        ("tool name", name, _TOOL_NAME_EXEMPT),
        ("tool version", version, _TOOL_VERSION_EXEMPT),
    ):
        for text in _texts(value):
            hit = _hit(text, patterns, exempt)
            if hit:
                return field, hit
    return None


class StaleScreenError(ValueError):
    """The API's screen is not this copy, and the API did not say what it is instead."""


_ALLOWED_FLAGS = int(re.IGNORECASE | re.MULTILINE | re.DOTALL | re.VERBOSE | re.UNICODE | re.ASCII)
_NAME_RE = re.compile(r"[a-z0-9_]{1,40}")


def _served(document: dict) -> Patterns | None:
    from orinyx_mcp.contract import _MAX_PATTERN_CHARS, _MAX_PATTERNS

    items = document.get("patterns")
    if not isinstance(items, list) or not 0 < len(items) <= _MAX_PATTERNS:
        return None
    patterns = []
    try:
        for item in items:
            name, source, flags = item["name"], item["pattern"], item.get("flags", 0)
            if not (
                isinstance(name, str)
                and _NAME_RE.fullmatch(name)
                and isinstance(source, str)
                and 0 < len(source) <= _MAX_PATTERN_CHARS
                and isinstance(flags, int)
                and not isinstance(flags, bool)
                and flags & ~_ALLOWED_FLAGS == 0
            ):
                return None
            patterns.append((name, re.compile(source, flags)))
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError, re.error):
        return None
    return tuple(patterns)


def patterns_for(client) -> Patterns:
    """The patterns to screen with: this copy when it is the API's (or when the API cannot
    say: offline, or no such endpoint, logged), the API's own list when it serves one this
    copy differs from. Raises StaleScreenError when the API's screen is known to differ but
    was not served, rather than screen with a list known to be stale."""
    from orinyx_mcp import contract

    cache = getattr(client, "_contract_cache", None)
    if cache is not None and "screen_patterns" in cache:
        return cache["screen_patterns"]
    status, document = contract.fetch(client, contract.SCREEN_PATTERNS_PATH)
    patterns, settled = SCREEN_PATTERNS, status == "absent"
    if status == "served":
        served = _served(document)
        served_sha = contract._served_sha256(document)
        if served is not None:
            settled = True
            if pattern_spec(served) != pattern_spec():
                logger.warning(
                    "identifier screen drifted: this package's copy (%s) differs from the "
                    "API's (%s); screening with the API's patterns. Update orinyx-mcp.",
                    SCREEN_PATTERNS_SHA256[:12],
                    contract.digest(pattern_spec(served))[:12],
                )
                patterns = served
        elif served_sha is not None:
            settled = True
            if served_sha != SCREEN_PATTERNS_SHA256:
                logger.warning(
                    "identifier screen drifted: this package's copy (%s) is not the API's "
                    "(%s). Update orinyx-mcp.",
                    SCREEN_PATTERNS_SHA256[:12],
                    served_sha[:12],
                )
                raise StaleScreenError(
                    "this orinyx-mcp's identifier screen is older than the API's. Nothing "
                    "was sent. Update orinyx-mcp."
                )
        else:
            logger.warning(
                "the API's %s answer has an unexpected shape; screening with this package's "
                "copy, unverified",
                contract.SCREEN_PATTERNS_PATH,
            )
    if settled and cache is not None:
        cache["screen_patterns"] = patterns
    return patterns
