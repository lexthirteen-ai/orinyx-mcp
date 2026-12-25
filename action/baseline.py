"""The baseline comparison of the Orinyx GitHub Action: which claims changed their verdict since
an earlier report. It compares two outputs of the API and judges neither.

A claim is known by its text, with runs of white space read as one space, and its claim type. A
reworded order is therefore a new claim and a missing one, and is counted as that."""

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
    before: str
    now: str


@dataclass(frozen=True)
class Comparison:
    changes: list[Change]
    same: int
    only_now: int
    only_before: int
    versions: list[tuple[str, str, str]]  # (name, before, now), changed ones only
    unrecorded: list[str]  # in neither report, so a change in them cannot be seen


def _is_row(row: Mapping) -> bool:
    return (
        isinstance(row["rawText"], str)
        and isinstance(row["verdict"], str)
        and isinstance(row.get("claimType"), str | None)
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


def _verdicts(runs: Iterable[Mapping]) -> dict[tuple[str, str, int], str]:
    """Each claim's verdict. The same claim more than once is numbered, worst first, so the result
    does not depend on the order of records."""
    claims: dict[tuple[str, str], list[str]] = {}
    for run in runs:
        for row in run.get("verdicts") or []:
            key = (" ".join(str(row.get("rawText")).split()), str(row.get("claimType") or ""))
            verdict = row.get("verdict")
            known = isinstance(verdict, str) and verdict in KNOWN_VERDICTS
            claims.setdefault(key, []).append(verdict if known else "abstain")
    return {
        (*key, number): verdict
        for key, verdicts in claims.items()
        for number, verdict in enumerate(sorted(verdicts, key=_ORDER.index))
    }


def _version(runs: Iterable[Mapping], name: str) -> str:
    values = {NOT_RECORDED if run.get(name) is None else str(run[name]) for run in runs}
    return ", ".join(sorted(values))


def compare(before: list[dict], now: list[dict]) -> Comparison:
    old, new = _verdicts(before), _verdicts(now)
    both = old.keys() & new.keys()
    changes = [Change(*key[:2], old[key], new[key]) for key in both if old[key] != new[key]]
    changes.sort(key=lambda c: (_ORDER.index(c.now), c.text, c.claim_type, c.before))
    versions = [(name, _version(before, name), _version(now, name)) for name in VERSIONS]
    return Comparison(
        changes=changes,
        same=len(both) - len(changes),
        only_now=len(new) - len(both),
        only_before=len(old) - len(both),
        versions=[v for v in versions if v[1] != v[2]],
        unrecorded=[name for name, *both in versions if set(both) == {NOT_RECORDED}],
    )
