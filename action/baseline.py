"""The baseline comparison of the Orinyx GitHub Action: which claims changed their verdict since
an earlier report. It compares two outputs of the API and judges neither.

A claim is known by its text, with runs of white space read as one space, and its claim type. A
reworded order is therefore a new claim and a missing one, and is counted as that. Claims that
share both are told apart by the drug their row names."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from orinyx_mcp.verdicts import KNOWN_VERDICTS

# Worst first. The order the changes are listed in.
_ORDER = ("contradicted", "unreadable", "abstain", "supported")
# What the evaluator says about itself, by the API's own field names.
VERSIONS = ("appVersion", "kgVersion", "checksVersion")
NOT_RECORDED = "not recorded"


class BaselineError(ValueError):
    """The file is not a report of an earlier check."""


@dataclass(frozen=True)
class Change:
    text: str
    claim_type: str
    drug: str  # only when other claims share the text and the type
    before: str
    now: str


@dataclass(frozen=True)
class Comparison:
    changes: list[Change]
    same: int
    only_now: int
    only_before: int
    unclear: int  # share text, type and drug, with mixed verdicts: a swap would not be seen
    versions: list[tuple[str, str, str]]  # (name, before, now), changed ones only
    unrecorded: list[str]  # not in both reports, so a change in them cannot be seen


def _is_row(row: Mapping) -> bool:
    return (
        isinstance(row["rawText"], str)
        and isinstance(row["verdict"], str)
        and isinstance(row.get("claimType"), str | None)
        and isinstance(row.get("drug"), str | None)
    )


def runs_of(report: object) -> list[dict]:
    """The API's runs in a saved report, of `observe` or `verify`. The file may have been edited,
    so the type of every value that is compared is checked here, before anything is sent."""
    try:
        runs = [run["raw"] for run in report["runs"]] if "runs" in report else [report]
        rows = [row for run in runs for row in run["verdicts"]]
        if rows and all(_is_row(row) for row in rows):
            return runs
    except (AttributeError, KeyError, TypeError):
        pass
    raise BaselineError("not a report")


def _one_line(value: object) -> str:
    return " ".join(str(value or "").split())


def _claims(runs: Iterable[Mapping]) -> dict[tuple[str, str], dict[str, list[str]]]:
    """(text, claim type) -> drug -> the verdicts of those rows."""
    claims: dict[tuple[str, str], dict[str, list[str]]] = {}
    for run in runs:
        for row in run.get("verdicts") or []:
            key = (_one_line(row.get("rawText")), str(row.get("claimType") or ""))
            verdict = row.get("verdict")
            known = isinstance(verdict, str) and verdict in KNOWN_VERDICTS
            drugs = claims.setdefault(key, {})
            drugs.setdefault(_one_line(row.get("drug")), []).append(verdict if known else "abstain")
    return claims


def _pairs(
    old: dict[str, list[str]], new: dict[str, list[str]]
) -> Iterable[tuple[str, list[str], list[str]]]:
    """(drug to show, verdicts before, verdicts now) for the claims of one text and type."""
    before, now = ([v for verdicts in side.values() for v in verdicts] for side in (old, new))
    if len(before) == len(now) == 1:  # one claim in each: the text and type say which
        return [("", before, now)]
    drugs = sorted(old.keys() | new.keys())
    return [(d if len(drugs) > 1 else "", old.get(d, []), new.get(d, [])) for d in drugs]


def _version(runs: Iterable[Mapping], name: str) -> str | None:
    """None when any run does not record it."""
    values = [run.get(name) for run in runs]
    return None if None in values else ", ".join(sorted({str(value) for value in values}))


def compare(before: list[dict], now: list[dict]) -> Comparison:
    old, new = _claims(before), _claims(now)
    changes, same, only_now, only_before, unclear = [], 0, 0, 0, 0
    for key in old.keys() | new.keys():
        for drug, was, became in _pairs(old.get(key, {}), new.get(key, {})):
            a, b = Counter(was), Counter(became)
            same += (a & b).total()
            if len(a) > 1 and len(b) > 1:
                unclear += max(len(was), len(became))
            left = sorted((a - b).elements(), key=_ORDER.index)
            right = sorted((b - a).elements(), key=_ORDER.index)
            changed = [Change(*key, drug, *pair) for pair in zip(left, right, strict=False)]
            changes += changed
            only_before += len(left) - len(changed)
            only_now += len(right) - len(changed)
    changes.sort(key=lambda c: (_ORDER.index(c.now), c.text, c.claim_type, c.drug, c.before))
    versions = [(name, _version(before, name), _version(now, name)) for name in VERSIONS]
    return Comparison(
        changes=changes,
        same=same,
        only_now=only_now,
        only_before=only_before,
        unclear=unclear,
        versions=[v for v in versions if None not in v and v[1] != v[2]],
        unrecorded=[name for name, *both in versions if None in both],
    )
