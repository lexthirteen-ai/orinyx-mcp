"""The Action's baseline comparison (`action/baseline.py`): two saved reports in, a deterministic
list of what changed out. Synthetic data only."""

import random

import pytest
from action import baseline


def _row(text, verdict, claim_type="dose_range", **more):
    return {"rawText": text, "claimType": claim_type, "verdict": verdict, **more}


def _run(*rows, **fields):
    return {"runId": "r", "kgVersion": "kg-1", "checksVersion": 1, "verdicts": [*rows], **fields}


def _changes(before, now):
    return [(c.text, c.before, c.now) for c in baseline.compare([before], [now]).changes]


def test_every_kind_of_change_worst_first():
    words = ("supported", "contradicted", "unreadable", "abstain")
    pairs = [(a, b) for a in words for b in words]
    before = _run(*(_row(f"{a} {b}", a) for a, b in pairs))
    now = _run(*(_row(f"{a} {b}", b) for a, b in pairs))
    result = baseline.compare([before], [now])
    assert [(c.before, c.now) for c in result.changes] == [
        ("abstain", "contradicted"),
        ("supported", "contradicted"),
        ("unreadable", "contradicted"),
        ("abstain", "unreadable"),
        ("contradicted", "unreadable"),
        ("supported", "unreadable"),
        ("contradicted", "abstain"),
        ("supported", "abstain"),
        ("unreadable", "abstain"),
        ("abstain", "supported"),
        ("contradicted", "supported"),
        ("unreadable", "supported"),
    ]
    assert (result.same, result.only_now, result.only_before) == (4, 0, 0)


def test_the_order_of_runs_and_rows_does_not_matter():
    before = [_run(_row(f"a {n}", "supported")) for n in range(9)]
    now = [_run(_row(f"a {n}", "contradicted" if n % 2 else "abstain")) for n in range(9)]
    first = baseline.compare(before, now)
    for seed in range(5):
        random.Random(seed).shuffle(before)
        random.Random(seed + 1).shuffle(now)
        assert baseline.compare(before, now) == first


def test_the_key_is_the_text_with_plain_spacing_and_the_claim_type():
    before = _run(_row("a  1 mg\t daily ", "supported"), _row("a 1 mg daily", "abstain", "route"))
    now = _run(_row("a 1 mg daily", "contradicted"), _row("a 1 mg daily", "abstain", "route"))
    assert _changes(before, now) == [("a 1 mg daily", "supported", "contradicted")]


def test_a_reworded_order_is_one_new_and_one_missing_claim_not_a_change():
    result = baseline.compare(
        [_run(_row("a 1 mg", "supported"))], [_run(_row("A 1 mg", "abstain"))]
    )
    assert result.changes == [] and (result.only_now, result.only_before) == (1, 1)


def test_the_same_claim_more_than_once():
    one = _run(_row("a", "supported"), _row("a", "contradicted"))
    both = _run(_row("a", "contradicted"), _row("a", "contradicted"))
    assert _changes(one, both) == [("a", "supported", "contradicted")]
    assert _changes(both, both) == []
    more = baseline.compare([one], [_run(*one["verdicts"], _row("a", "supported"))])
    assert more.changes == [] and more.only_now == 1


def test_claims_with_the_same_text_are_told_apart_by_their_drug():
    """One sentence can name two drugs. Two verdicts trading places is two changes."""

    def run(metformin, warfarin):
        rows = [_row("m and w", metformin, drug="m"), _row("m and w", warfarin, drug="w")]
        return _run(*rows)

    result = baseline.compare(
        [run("contradicted", "supported")], [run("supported", "contradicted")]
    )
    assert [(c.drug, c.before, c.now) for c in result.changes] == [
        ("w", "supported", "contradicted"),
        ("m", "contradicted", "supported"),
    ]
    assert (result.same, result.only_now, result.only_before, result.unclear) == (0, 0, 0, 0)


def test_a_claim_that_is_alone_in_both_reports_does_not_need_its_drug():
    before, now = (
        _run(_row("a", "supported", drug="x")),
        _run(_row("a", "contradicted", drug="X y")),
    )
    (change,) = baseline.compare([before], [now]).changes
    assert (change.drug, change.before, change.now) == ("", "supported", "contradicted")


def test_a_drug_written_another_way_does_not_hide_a_change():
    """The API reads the drug from the order, so its wording can change with the knowledge base."""

    def twice(drug, verdict):
        return _run(*[_row("a", verdict, drug=drug)] * 2)

    result = baseline.compare([twice("x tab", "abstain")], [twice("x", "contradicted")])
    assert [(c.drug, c.before, c.now) for c in result.changes] == [
        ("", "abstain", "contradicted")
    ] * 2
    assert (result.only_now, result.only_before) == (0, 0)

    def two(second, verdict):
        return _run(_row("a", "supported", drug="m"), _row("a", verdict, drug=second))

    for name in ("W", "w sodium"):  # another case, and another name
        result = baseline.compare([two("w", "supported")], [two(name, "contradicted")])
        assert [(c.before, c.now) for c in result.changes] == [("supported", "contradicted")]
        assert (result.same, result.only_now, result.only_before) == (1, 0, 0)


def test_a_drug_is_shown_as_the_api_wrote_it():
    before = _run(_row("a", "supported", drug="M"), _row("a", "supported", drug="W"))
    now = _run(_row("a", "supported", drug="M"), _row("a", "contradicted", drug="W"))
    assert [c.drug for c in baseline.compare([before], [now]).changes] == ["W"]


@pytest.mark.parametrize("now", ["supported", "contradicted"])
def test_a_claim_matched_under_another_drug_is_said_to_be_uncertain(now):
    """One drug's claim removed and another's added looks the same as one drug written another
    way. The two are compared, so that no change is hidden, and the match is not stated as fact."""
    before = _run(_row("a", "supported", drug="M"), _row("a", "contradicted", drug="B"))
    after = _run(_row("a", "supported", drug="M"), _row("a", now, drug="C"))
    result = baseline.compare([before], [after])
    assert result.renamed == 1
    assert [c.drugs for c in result.changes] == ([("B", "C")] if now == "supported" else [])


def test_the_same_drug_in_another_case_is_not_uncertain():
    before = _run(_row("a", "supported", drug="W"), _row("b", "supported"))
    now = _run(_row("a", "contradicted", drug="w"), _row("b", "contradicted"))
    result = baseline.compare([before], [now])
    assert result.renamed == 0 and [c.drugs for c in result.changes] == [None, None]


def test_only_matched_claims_are_counted_as_uncertain():
    before = _run(_row("a", "supported", drug="x"), _row("a", "supported", drug="y"))
    now = _run(_row("a", "contradicted", drug="z"))
    result = baseline.compare([before], [now])
    assert (result.renamed, result.only_before) == (1, 1)
    assert [c.drugs for c in result.changes] == [("x, y", "z")]
    assert baseline.compare([before], [_run(_row("b", "supported", drug="z"))]).renamed == 0


def test_several_renamed_drugs_are_compared_together_worst_first():
    before = _run(_row("a", "supported", drug="m"), _row("a", "supported", drug="n"))
    now = _run(_row("a", "contradicted", drug="x"), _row("a", "supported", drug="y"))
    result = baseline.compare([before], [now])
    assert [(c.before, c.now) for c in result.changes] == [("supported", "contradicted")]
    assert (result.same, result.only_now, result.only_before) == (1, 0, 0)


@pytest.mark.parametrize(
    ("before", "now", "unclear"),
    [
        ("CS", "CS", 2),  # the two may have traded verdicts
        ("CS", "C", 2),  # either may be the one that is left
        ("S", "SC", 2),
        ("SS", "SC", 0),  # one supported claim became contradicted, whichever it was
        ("CS", "CC", 0),
        ("SS", "C", 0),
        ("CS", "SSS", 0),
        ("CS", "", 0),
    ],
)
def test_when_claims_cannot_be_told_apart(before, now, unclear):
    words = {"C": "contradicted", "S": "supported"}
    runs = [_run(*(_row("a", words[v], drug="x") for v in side)) for side in (before, now)]
    assert baseline.compare([runs[0]], [runs[1]]).unclear == unclear


def test_a_removed_claim_is_not_reported_as_a_change():
    both = _run(_row("a", "contradicted"), _row("a", "supported"))
    result = baseline.compare([both], [_run(_row("a", "supported"))])
    assert result.changes == [] and (result.same, result.only_before) == (1, 1)


def test_claims_that_cannot_be_told_apart_are_counted_as_unclear():
    mixed = _run(_row("a", "contradicted", drug="x"), _row("a", "supported", drug="x"))
    result = baseline.compare([mixed], [mixed])
    assert result.changes == [] and result.unclear == 2
    same = _run(_row("a", "supported"), _row("a", "supported"))
    assert baseline.compare([same], [mixed]).unclear == 0


def test_an_unknown_verdict_counts_as_an_abstain():
    assert _changes(_run(_row("a", "supported")), _run(_row("a", "new-word"))) == [
        ("a", "supported", "abstain")
    ]
    assert _changes(_run(_row("a", "abstain")), _run(_row("a", None))) == []
    assert _changes(_run(_row("a", "abstain")), _run(_row("a", {}))) == []


def test_changed_versions_are_named():
    before = _run(_row("a", "supported"))
    now = _run(_row("a", "supported"), kgVersion="kg-2", checksVersion=2, appVersion="0.5.0")
    result = baseline.compare([before], [now, _run(_row("b", "supported"), appVersion="0.5.0")])
    assert result.versions == [
        ("kgVersion", "kg-1", "kg-1, kg-2"),
        ("checksVersion", "1", "1, 2"),
    ]
    assert result.unrecorded == ["appVersion"]  # new in this report is not a change


def test_a_version_that_some_runs_do_not_record_is_unrecorded():
    run, bare = _run(_row("a", "supported")), {"verdicts": [_row("b", "supported")]}
    result = baseline.compare([run], [run, bare])
    assert result.versions == []
    newer = _run(_row("a", "supported"), kgVersion="kg-2")
    changed = baseline.compare([run], [newer, bare])
    assert changed.versions == [("kgVersion", "kg-1", "kg-2, not recorded")]
    assert result.unrecorded == ["appVersion", "kgVersion", "checksVersion"]


def test_a_version_in_neither_report_is_named_as_unrecorded():
    run = _run(_row("a", "supported"))
    result = baseline.compare([run], [run])
    assert result.versions == [] and result.unrecorded == ["appVersion"]


@pytest.mark.parametrize("shape", ["observe", "verify"])
def test_both_report_shapes_are_read(shape):
    run = _run(_row("a", "supported"))
    report = {"runs": [{"source": "s", "raw": run}], "skipped": []} if shape == "observe" else run
    assert baseline.runs_of(report) == [run]


@pytest.mark.parametrize(
    "report",
    [
        None,
        [],
        {},
        {"runs": []},
        {"runs": [{"source": "s"}]},
        {"runs": [{"raw": {"verdicts": []}}]},
        {"runs": 3},
        {"verdicts": "x"},
        {"verdicts": [1]},
        {"verdicts": [{"verdict": "supported"}]},
        {"verdicts": [{"rawText": "a", "verdict": {}}]},
        {"verdicts": [{"rawText": "a", "verdict": []}]},
        {"verdicts": [{"rawText": "a", "verdict": None}]},
        {"verdicts": [{"rawText": "a", "verdict": "supported", "claimType": {}}]},
        {"verdicts": [{"rawText": "a", "verdict": "supported", "drug": []}]},
        {"kgVersion": ["kg-1"], "verdicts": [{"rawText": "a", "verdict": "supported"}]},
    ],
)
def test_anything_else_is_not_a_report(report):
    with pytest.raises(baseline.BaselineError):
        baseline.runs_of(report)
