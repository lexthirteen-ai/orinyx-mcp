"""The client-side identifier screen: a copy of the engine's, run before `orinyx observe` or
`orinyx verify` sends anything. A hit names the pattern, never the text it matched."""

import re

import pytest
from orinyx_mcp import screen


def test_pattern_names_match_the_engine_list():
    # The Orinyx API's identifier screen is the source of truth; a change there must land
    # here too, and this test is the reminder.
    assert [name for name, _ in screen.SCREEN_PATTERNS] == [
        "phone",
        "ssn",
        "date",
        "long_number",
        "mrn",
    ]


def test_each_pattern_hits():
    for text, name in (
        ("call 555-123-4567", "phone"),
        ("ssn 123-45-6789", "ssn"),
        ("seen 10/12/2026", "date"),
        ("seen 2026-10-12", "date"),
        ("acct 12345678", "long_number"),
        ("MRN pending", "mrn"),
    ):
        assert screen.screen_strings([text]) == name, text


def test_clean_orders_pass():
    assert screen.screen_strings(["warfarin 5 mg by mouth daily", None, ""]) is None


# --- structured claims (`orinyx verify`) ----------------------------------------------------

CLAIM = {
    "rawText": "warfarin 5 mg by mouth daily",
    "drug": "warfarin",
    "claimType": "dose_range",
    "structuredValue": {"dose": 5, "unit": "mg"},
}
ZERO_WIDTH_SPACE = chr(0x200B)


@pytest.mark.parametrize(
    ("change", "field", "pattern"),
    [
        ({"rawText": "warfarin 5 mg, call 555-123-4567"}, "rawText", "phone"),
        ({"rawText": "warfarin 5 mg for account 12345678"}, "rawText", "long_number"),
        ({"raw_text": "warfarin 5 mg, MRN pending"}, "rawText", "mrn"),
        # What the API would store: control characters dropped, white space collapsed.
        ({"rawText": "warfarin 5 mg 555" + " " * 3 + "123-4567"}, "rawText", "phone"),
        ({"rawText": f"warfarin 5 mg 555-{ZERO_WIDTH_SPACE}123-4567"}, "rawText", "phone"),
        ({"drug": "warfarin 123-45-6789"}, "drug", "ssn"),
        ({"drug": "warfarin 4471923"}, "drug", "long_number"),
        ({"drug": "44719230"}, "drug", "long_number"),
        # No dose exemption in the drug name: it is a name, not a dose.
        ({"drug": "heparin 5000000 units"}, "drug", "long_number"),
        ({"structuredValue": {"dose": 5, "note": "seen 2026-10-12"}}, "structuredValue", "date"),
        ({"structuredValue": {"MRN 1234": 5}}, "structuredValue", "mrn"),
        ({"structuredValue": {"patient19620304": 5}}, "structuredValue", "long_number"),
        ({"structuredValue": {"patientId": 44719230}}, "structuredValue", "long_number"),
        ({"structuredValue": {"patientId": 44719230.0}}, "structuredValue", "long_number"),
        ({"structuredValue": {"dose": "44719230"}}, "structuredValue", "long_number"),
        ({"structuredValue": {"dose": {"dose": 44719230}}}, "structuredValue", "long_number"),
        ({"structuredValue": {"a": [{"b": "555-123-4567"}]}}, "structuredValue", "phone"),
        ({"structured_value": {"patientId": 44719230}}, "structuredValue", "long_number"),
        # Only a dose claim states a dose.
        (
            {"claimType": "route", "structuredValue": {"dose": 44719230}},
            "structuredValue",
            "long_number",
        ),
        # A field the API ignores is still sent, so it is still read.
        ({"note": "seen 10/12/2026"}, "another field", "date"),
        ({"extra": {"deep": ["ssn 123-45-6789"]}}, "another field", "ssn"),
        ({"MRN 1234": "x"}, "another field", "mrn"),
    ],
)
def test_a_claim_field_that_holds_an_identifier_is_named(change, field, pattern):
    assert screen.screen_claim({**CLAIM, **change}) == (field, pattern)


@pytest.mark.parametrize(
    "change",
    [
        {},
        # The API's own exemptions, so nothing it accepts is refused here.
        {"rawText": "penicillin G 5000000 units IM"},
        {"rawText": "interferon 3000000 international units"},
        {"drug": "1049502"},  # an RxCUI: a bare number of up to seven digits
        {"drug": " 1049502 "},
        {"structuredValue": {"dose": 5000000, "unit": "units"}},
        {"structuredValue": {"amount": 5000000.0, "unit": "units"}},
        {"structuredValue": {" dose": 5000000}},  # the API tidies a key before it reads it
        {"structuredValue": {"dose": 5, "prn": True, "route": None}},
        {"structuredValue": None},
        {"structuredValue": {}},
    ],
)
def test_a_claim_the_api_accepts_passes(change):
    assert screen.screen_claim({**CLAIM, **change}) is None


def test_a_claim_that_is_not_an_object_is_still_read():
    assert screen.screen_claim("call 555-123-4567") == ("another field", "phone")
    assert screen.screen_claim(["ok", 44719230]) == ("another field", "long_number")
    assert screen.screen_claim("warfarin 5 mg") is None


def test_a_deeply_nested_claim_is_read_to_the_bottom():
    value = "call 555-123-4567"
    for _ in range(5000):  # past Python's recursion limit
        value = [value]
    hit = screen.screen_claim({**CLAIM, "extra": value})
    assert hit == ("another field", "phone")


def test_a_claim_is_read_with_the_patterns_given():
    patterns = (("lot", re.compile(r"\bLOT\b")),)
    assert screen.screen_claim({**CLAIM, "rawText": "LOT 7"}, patterns) == ("rawText", "lot")
    assert screen.screen_claim({**CLAIM, "rawText": "call 555-123-4567"}, patterns) is None


@pytest.mark.parametrize(
    ("name", "version", "expected"),
    [
        ("my-agent", "1.4.2", None),
        (None, None, None),
        # A tool name may carry its release date, and a version may be a date or a build number.
        ("scribe-2026-10-21", "2026-10-21", None),
        ("my-agent", "20261021", None),
        ("agent 555-123-4567", None, ("tool name", "phone")),
        ("agent 44719230", None, ("tool name", "long_number")),
        ("my-agent", "123-45-6789", ("tool version", "ssn")),
    ],
)
def test_the_tool_name_and_version_are_read_with_the_apis_exemptions(name, version, expected):
    assert screen.screen_tool(name, version) == expected


# The API deletes these before it reads a text, which joins the digits on either side. Python
# calls the first six white space.
@pytest.mark.parametrize("code", [0x0B, 0x0C, 0x1C, 0x1D, 0x1E, 0x1F, 0x00, 0x7F])
def test_digits_split_by_a_control_character_are_read_as_the_api_reads_them(code):
    split = f"record 4471{chr(code)}9230"
    assert screen.as_stored(split) == "record 44719230"
    assert screen.screen_claim({"rawText": split}) == ("rawText", "long_number")
    assert screen.screen_claim({"structuredValue": {"note": [split]}}) == (
        "structuredValue",
        "long_number",
    )
    assert screen.screen_tool(split, None) == ("tool name", "long_number")


def test_white_space_the_api_keeps_still_separates_numbers():
    for space in (" ", "\t", "\n", "\r"):
        assert screen.screen_claim({"rawText": f"give 4471{space}9230"}) is None


def test_a_dose_key_with_a_hidden_character_is_not_a_dose_key():
    """The API drops control characters from a key but keeps format characters, so it does not
    read this key as `dose` and screens its number."""
    claim = {"claimType": "dose_range", "structuredValue": {f"do{chr(0x200B)}se": 44719230}}
    assert screen.screen_claim(claim) == ("structuredValue", "long_number")
    claim["structuredValue"] = {f"do{chr(0)}se": 5000000}
    assert screen.screen_claim(claim) is None


@pytest.mark.parametrize("source", ["a{99999999999999}", "(" * 900 + ")" * 900, "("])
def test_a_served_pattern_that_cannot_be_compiled_is_refused_not_raised(source):
    assert screen._served({"patterns": [{"name": "long_number", "pattern": source}]}) is None


def test_a_served_pattern_with_flags_that_exclude_each_other_is_refused_not_raised():
    """Each flag is allowed alone; together they are a ValueError, not a re.error."""
    both = int(re.ASCII | re.UNICODE)
    assert screen._served({"patterns": [{"name": "x", "pattern": "a", "flags": both}]}) is None
