"""The Action's release policy file (`action/policy.py`): its strict format, each rule, and that a
policy can only make the step stricter. Synthetic data only."""

import hashlib

import pytest
from action import policy

FOUND = {"contradicted": 0, "unreadable": 0, "abstained": 2, "skipped": 1, "claims": 10}
KG = {"kg-1"}


def _read(*rules: str) -> policy.Policy:
    return policy.read("\n".join(["fail_on:", *(f"  {rule}" for rule in rules)]).encode())


@pytest.mark.parametrize(
    ("rule", "met"),
    [
        ("contradicted_over: 0", True),
        ("unreadable_over: 0", True),
        ("abstained_over: 2", True),
        ("abstained_over: 1", False),
        ("skipped_over: 1", True),
        ("skipped_over: 0", False),
        ("claims_under: 10", True),
        ("claims_under: 11", False),
        ("kg_version_not: kg-1", True),
        ("kg_version_not: kg-2", False),
    ],
)
def test_each_rule(rule, met):
    (check,) = policy.evaluate(_read(rule), FOUND, KG)
    assert check.met is met
    assert rule == f"{check.rule}: {check.limit}"


@pytest.mark.parametrize("word", ["contradicted", "unreadable"])
def test_a_flag_breaks_its_rule(word):
    (check,) = policy.evaluate(_read(f"{word}_over: 0"), {**FOUND, word: 1}, KG)
    assert not check.met and check.found == "1"


@pytest.mark.parametrize("versions", [set(), {"kg-1", "kg-2"}, {"not recorded"}])
def test_a_missing_or_mixed_version_breaks_the_version_rule(versions):
    (check,) = policy.evaluate(_read("kg_version_not: kg-1"), FOUND, versions)
    assert not check.met


def test_every_known_rule_is_evaluated():
    values = {"kg_version_not": "kg-1", "contradicted_over": 0, "unreadable_over": 0}
    rules = [f"{name}: {values.get(name, 1)}" for name in policy.RULES]
    assert [c.rule for c in policy.evaluate(_read(*rules), FOUND, KG)] == list(policy.RULES)


@pytest.mark.parametrize("code", [0, 1, 2, 3])
@pytest.mark.parametrize("met", [True, False])
def test_a_policy_only_tightens(code, met):
    word, after = policy.decide(code, [policy.Check("skipped_over", "0", "0", met)])
    assert word == ("allow" if met and code in (0, 3) else "block")
    if code in (1, 2) or met:
        assert after == code  # a failed run keeps its own code, and nothing ever becomes 0
    else:
        assert after == policy.BLOCKED == 4


def test_the_hash_is_of_the_files_bytes():
    data = b"# ours\r\nfail_on:\r\n    skipped_over: 0  # every record\r\n\r\n"
    read = policy.read(data)
    assert read.sha256 == hashlib.sha256(data).hexdigest()
    assert read.rules == {"skipped_over": 0}


def test_a_quoted_version_reads_as_the_version():
    for text in ("'kg-1'", '"kg-1"', "kg-1"):
        assert _read(f"kg_version_not: {text}").rules == {"kg_version_not": "kg-1"}


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("", "holds no rule"),
        ("# only a comment\n", "holds no rule"),
        ("fail_on:\n", "holds no rule"),
        ("skipped_over: 0\n", "line 1"),
        ("fail_on:\n  skiped_over: 0\n", "line 2: unknown rule"),
        ("fail_on:\n  skipped_over: 0\n  skipped_over: 5\n", "line 3: this rule is given twice"),
        ("fail_on:\n  skipped_over: 0\nfail_on:\n  claims_under: 1\n", "line 3"),
        ("fail_on:\n  skipped_over: 0\n    claims_under: 1\n", "line 3"),
        ("fail_on:\n\tskipped_over: 0\n", "line 2"),
        ("fail_on:\n  skipped_over: -1\n", "line 2: takes a whole number"),
        ("fail_on:\n  skipped_over: many\n", "line 2: takes a whole number"),
        ("fail_on:\n  skipped_over: 1.5\n", "line 2: takes a whole number"),
        ("fail_on:\n  skipped_over:\n", "line 2"),
        ("fail_on:\n  claims_under: 0\n", "line 2: takes 1 or more"),
        ("fail_on:\n  contradicted_over: 3\n", "line 2: takes only 0"),
        ("fail_on:\n  unreadable_over: 1\n", "line 2: takes only 0"),
        ("fail_on:\n  kg_version_not: a b\n", "line 2"),
        ("fail_on:\n  kg_version_not: 'kg-1\n", "line 2"),
        ("fail_on: {skipped_over: 0}\n", "line 1"),
        ("allow_on:\n  skipped_over: 0\n", "line 1"),
        ("fail_on:\n  skipped_over: 010\n", "line 2: takes a whole number"),
        ("\ufefffail_on:\n  skipped_over: 0\n", "line 1: holds a tab, a control"),
    ],
)
def test_a_file_that_is_not_exactly_a_policy_is_refused(text, words):
    with pytest.raises(policy.PolicyError, match=words):
        policy.read(text.encode())


def test_a_message_never_repeats_the_files_text():
    with pytest.raises(policy.PolicyError) as error:
        policy.read(b"fail_on:\n  secretword: 0\n")
    assert "secretword" not in str(error.value)


def test_bytes_that_are_not_text_are_refused():
    with pytest.raises(policy.PolicyError, match="not UTF-8"):
        policy.read(b"fail_on:\n  \xff: 0\n")


@pytest.mark.parametrize("code", [0x2028, 0x2029, 0x85, 0x0B, 0x0C, 0x0D, 0x202E, 0x200B])
def test_a_rule_cannot_hide_behind_a_comment(code):
    """Some readers show these as nothing, or as part of the comment."""
    text = f"fail_on:\n  # every record counts{chr(code)}  skipped_over: 999\n  claims_under: 1\n"
    with pytest.raises(policy.PolicyError, match="line 2: holds a tab, a control"):
        policy.read(text.encode())
