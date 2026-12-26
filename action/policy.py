"""The release policy file of the Orinyx GitHub Action: `fail_on` rules that a repository keeps
beside its workflow.

A rule reads only counts and versions of a finished check. It decides nothing about a claim, and
it can only make the step stricter: a run the command failed stays failed with the same code.

The file is a small, fixed part of YAML, read here line by line so that nothing in it is guessed:

    fail_on:
      skipped_over: 0
      claims_under: 20

Anything else in the file is an error, never a rule that is quietly ignored."""

import hashlib
import re
import unicodedata
from collections.abc import Collection, Mapping
from dataclasses import dataclass

# The step's exit code when the command's own code was 0 or 3 and a rule is broken.
BLOCKED = 4
# Rule -> the count it reads. `_over` breaks above its limit, `_under` below it.
_COUNTS = {
    "contradicted_over": "contradicted",
    "unreadable_over": "unreadable",
    "abstained_over": "abstained",
    "skipped_over": "skipped",
    "claims_under": "claims",
}
_VERSION_RULE = "kg_version_not"
RULES = (*_COUNTS, _VERSION_RULE)
# These rows always fail the step, so a higher limit would promise something it cannot do.
_ONLY_ZERO = ("contradicted_over", "unreadable_over")

_HEAD = re.compile(r"fail_on:(?: *| +#.*)")
_RULE = re.compile(r"( +)([a-z_]+): +([^\s#]+)(?: *| +#.*)")
# No leading zero: some YAML readers take 010 as 8.
_NUMBER = re.compile(r"0|[1-9][0-9]{0,8}")
# Control and format characters, and the separators that some readers show as a new line. A rule
# after one could look like part of a comment.
_HIDDEN = {"Cc", "Cf", "Zl", "Zp"}
_VERSION = re.compile(r"""(['"]?)([A-Za-z0-9][A-Za-z0-9._-]{0,63})\1""")


class PolicyError(ValueError):
    """The file is not a policy. The message names a line, never its text."""


@dataclass(frozen=True)
class Policy:
    rules: dict[str, int | str]
    sha256: str


@dataclass(frozen=True)
class Check:
    rule: str
    limit: str
    found: str
    met: bool


def _value(rule: str, text: str, number: int) -> int | str:
    if rule == _VERSION_RULE:
        version = _VERSION.fullmatch(text)
        if not version:
            raise PolicyError(f"line {number}: takes one version, such as kg-2026.12.9")
        return version.group(2)
    if not _NUMBER.fullmatch(text):
        raise PolicyError(f"line {number}: takes a whole number, 0 or more")
    value = int(text)
    if rule in _ONLY_ZERO and value:
        raise PolicyError(f"line {number}: takes only 0, because such a row always fails the step")
    if rule == "claims_under" and not value:
        raise PolicyError(f"line {number}: takes 1 or more")
    return value


def read(data: bytes) -> Policy:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PolicyError("not UTF-8 text") from None
    rules: dict[str, int | str] = {}
    started, indent = False, None
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.removesuffix("\r")
        if any(unicodedata.category(character) in _HIDDEN for character in line):
            raise PolicyError(
                f"line {number}: holds a tab, a control character or an invisible character"
            )
        if not line.strip(" ") or line.lstrip(" ").startswith("#"):
            continue
        if not started:
            if not _HEAD.fullmatch(line):
                raise PolicyError(f"line {number}: expected `fail_on:` alone on the line")
            started = True
            continue
        found = _RULE.fullmatch(line)
        if not found or found.group(1) != (indent or found.group(1)):
            raise PolicyError(
                f"line {number}: expected `rule: value`, indented with the same spaces as the "
                "other rules"
            )
        indent, rule, value = found.groups()
        if rule not in RULES:
            raise PolicyError(f"line {number}: unknown rule. The rules are {', '.join(RULES)}")
        if rule in rules:
            raise PolicyError(f"line {number}: this rule is given twice")
        rules[rule] = _value(rule, value, number)
    if not rules:
        raise PolicyError("it holds no rule")
    return Policy(rules, hashlib.sha256(data).hexdigest())


def evaluate(policy: Policy, found: Mapping[str, int], kg_versions: Collection[str]) -> list[Check]:
    """Each rule in the file's order. A run with no recorded version, or runs with more than one,
    break the version rule."""
    checks = []
    for rule, limit in policy.rules.items():
        if rule == _VERSION_RULE:
            shown = ", ".join(sorted(kg_versions)) or "not recorded"
            checks.append(Check(rule, str(limit), shown, set(kg_versions) == {limit}))
            continue
        count = found[_COUNTS[rule]]
        met = count >= limit if rule.endswith("_under") else count <= limit
        checks.append(Check(rule, str(limit), str(count), met))
    return checks


def decide(code: int, checks: Collection[Check]) -> tuple[str, int]:
    """("allow" or "block", the step's exit code). Never a lower bar than the command's own: a
    flag or an error blocks whatever the rules say, and 3 (not verified) never becomes 0."""
    met = all(check.met for check in checks)
    if code not in (0, 3):
        return "block", code
    return ("allow", code) if met else ("block", BLOCKED)
