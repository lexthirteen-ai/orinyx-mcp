"""The baseline comparison of the Orinyx GitHub Action: which claims changed their verdict since
an earlier report. It compares two outputs of the API and judges neither.

A claim is known by its text, with runs of white space read as one space, and its claim type. A
reworded order is therefore a new claim and a missing one, and is counted as that. Claims that
share both are told apart by the drug their row names, where both reports name it. A claim left
over on each side is compared under two drug names, and that match is reported as uncertain."""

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
    drugs: tuple[str, str] | None = None  # (before, now), when matched under different names


@dataclass(frozen=True)
class Comparison:
    changes: list[Change]
    same: int
    only_now: int
    only_before: int
    unclear: int  # share text and type, and which one changed cannot be told
    renamed: int  # matched under different drug names, so perhaps not the same claim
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
        plain = all(
            isinstance(run.get(v), str | int | float | None) for run in runs for v in VERSIONS
        )
        if rows and plain and all(_is_row(row) for row in rows):
            return runs
    except (AttributeError, KeyError, TypeError):
        pass
    raise BaselineError("not a report")


def _one_line(value: object) -> str:
    return " ".join(str(value or "").split())


def _names(runs: Iterable[Mapping]) -> dict[str, str]:
    """Each drug in lower case -> as the API wrote it, or the first of several spellings."""
    names = {_one_line(row.get("drug")) for run in runs for row in run.get("verdicts") or []}
    return {name.casefold(): name for name in sorted(names, reverse=True)}


def _claims(runs: Iterable[Mapping]) -> dict[tuple[str, str], dict[str, list[str]]]:
    """(text, claim type) -> drug, in lower case -> the verdicts of those rows."""
    claims: dict[tuple[str, str], dict[str, list[str]]] = {}
    for run in runs:
        for row in run.get("verdicts") or []:
            key = (_one_line(row.get("rawText")), str(row.get("claimType") or ""))
            verdict = row.get("verdict")
            known = isinstance(verdict, str) and verdict in KNOWN_VERDICTS
            drugs = claims.setdefault(key, {})
            drugs.setdefault(_one_line(row.get("drug")).casefold(), []).append(
                verdict if known else "abstain"
            )
    return claims


def _pairs(
    old: dict[str, list[str]], new: dict[str, list[str]]
) -> list[tuple[str, tuple[list[str], list[str]] | None, list[str], list[str]]]:
    """(drug to show, drugs matched under different names, verdicts before, verdicts now) for the
    claims of one text and type. The drugs that both reports name are compared each on their own.
    The rest are compared together: the API can name one drug in another way after an update, and
    that must not hide a change. It can also be one claim removed and another added."""
    named = sorted(old.keys() & new.keys())
    pairs = [(drug, None, old[drug], new[drug]) for drug in named]
    rest = [[d for d in sorted(side) if d not in named] for side in (old, new)]
    if any(rest):
        verdicts = [
            [v for d in ds for v in side[d]] for ds, side in zip(rest, (old, new), strict=True)
        ]
        before, now = ([d for d in side if d] for side in rest)  # a missing name differs from none
        renamed = (before, now) if before and now else None
        pairs.append((rest[1][0] if len(rest[1]) == 1 else "", renamed, *verdicts))
    return pairs if len(pairs) > 1 else [("", *pair[1:]) for pair in pairs]


def _unclear(was: list[str], became: list[str]) -> int:
    """How many claims of one text, type and drug may each be the one that changed."""
    small, large = sorted((was, became), key=len)
    mixed = len(set(large)) > 1 and (len(small) < len(large) or len(set(small)) > 1)
    return len(large) if small and mixed else 0


def _versions(runs: Iterable[Mapping], name: str) -> tuple[set[str], bool]:
    """The recorded values, and whether every run records one."""
    values = [run.get(name) for run in runs]
    return {str(value) for value in values if value is not None}, None not in values


def _shown(values: set[str], complete: bool) -> str:
    return ", ".join([*sorted(values), *([] if complete else [NOT_RECORDED])])


def compare(before: list[dict], now: list[dict]) -> Comparison:
    old, new, names = _claims(before), _claims(now), _names(before) | _names(now)
    changes, same, only_now, only_before, unclear, renamed = [], 0, 0, 0, 0, 0
    for key in old.keys() | new.keys():
        for drug, differ, was, became in _pairs(old.get(key, {}), new.get(key, {})):
            a, b = Counter(was), Counter(became)
            same += (a & b).total()
            unclear += _unclear(was, became)
            drugs = None
            if differ:
                renamed += min(len(was), len(became))
                drugs = tuple(", ".join(names[d] for d in side) for side in differ)
            left = sorted((a - b).elements(), key=_ORDER.index)
            right = sorted((b - a).elements(), key=_ORDER.index)
            changed = [
                Change(*key, names.get(drug, drug), *pair, drugs)
                for pair in zip(left, right, strict=False)
            ]
            changes += changed
            only_before += len(left) - len(changed)
            only_now += len(right) - len(changed)
    changes.sort(key=lambda c: (_ORDER.index(c.now), c.text, c.claim_type, c.drug, c.before))
    versions = [(name, _versions(before, name), _versions(now, name)) for name in VERSIONS]
    return Comparison(
        changes=changes,
        same=same,
        only_now=only_now,
        only_before=only_before,
        unclear=unclear,
        renamed=renamed,
        versions=[
            (name, _shown(*was), _shown(*became))
            for name, was, became in versions
            if was[0] and became[0] and was[0] != became[0]
        ],
        unrecorded=[name for name, was, became in versions if not (was[1] and became[1])],
    )
