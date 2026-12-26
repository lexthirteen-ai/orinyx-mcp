"""The `orinyx` CLI: a thin wrapper over OrinyxClient for frameworks that do
not speak MCP. Credentials come from the environment only; exit code 2 means flagged, 3 not
verified, 0 clean, 1 error, so a LangChain / CrewAI / AutoGen tool can branch on it."""

import json

import httpx
import pytest
from orinyx_mcp import cli
from orinyx_mcp.client import OrinyxClient

from tests.test_client import CONTEXT_JSON, MALFORMED_CONTEXTS
from tests.test_text import RUN
from tests.test_tools import FakeClient

CLAIMS = [
    {
        "rawText": "warfarin 20 mg daily",
        "drug": "warfarin",
        "claimType": "dose_range",
        "structuredValue": {"dose": 20, "unit": "mg"},
    }
]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ORINYX_API_URL", "https://orinyx.example")
    monkeypatch.setenv("ORINYX_API_KEY", "ork_live_test")


def test_verify_prints_text_and_exits_2_when_flagged(env, tmp_path, capsys):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps(CLAIMS))
    fake = FakeClient()
    code = cli.main(
        ["verify", "--file", str(path), "--tool", "acme-scribe", "--tool-version", "1.4.2"],
        client_factory=lambda url, key: fake,
    )
    out = capsys.readouterr().out
    assert code == 2
    assert "[MODERATE] warfarin 20 mg daily" in out
    assert fake.calls[0][2]["tool_name"] == "acme-scribe"


def test_verify_json_output(env, tmp_path, capsys):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps({"assertions": CLAIMS}))  # a full request body works too
    code = cli.main(
        ["verify", "--file", str(path), "--json"], client_factory=lambda u, k: FakeClient()
    )
    body = json.loads(capsys.readouterr().out)
    assert code == 2 and body["runId"] == RUN["runId"]


@pytest.mark.parametrize("command", ["verify", "get", "observe"])
@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("context", MALFORMED_CONTEXTS)
def test_malformed_context_exits_1_in_every_mode(env, tmp_path, capsys, command, as_json, context):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(CLAIMS if command == "verify" else {"orders": ["warfarin 5 mg"]}))
    args = {
        "verify": ["verify", "--file", str(path)],
        "get": ["get", RUN["runId"]],
        "observe": ["observe", str(path)],
    }[command]
    if as_json:
        args.append("--json")
    data = {**CLEAN, "contextNotEvaluated": context}

    def factory(url, key):
        return OrinyxClient(
            url, key, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=data))
        )

    assert cli.main(args, client_factory=factory) == cli.EXIT_ERROR
    captured = capsys.readouterr()
    assert "unexpected run shape (fields: contextNotEvaluated)" in captured.err
    assert CONTEXT_JSON["note"] not in captured.err
    assert "Traceback" not in captured.err
    if command == "observe" and as_json:
        assert json.loads(captured.out)["runs"] == []
    else:
        assert captured.out == ""


@pytest.mark.parametrize("as_json", [False, True])
def test_observe_preserves_earlier_runs_when_context_is_malformed(env, tmp_path, capsys, as_json):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps([{"orders": ["warfarin 5 mg"]}] * 2))
    responses = iter([CLEAN, {**CLEAN, "contextNotEvaluated": {**CONTEXT_JSON, "fields": 5}}])

    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json=next(responses))
        return httpx.Response(404)

    def factory(url, key):
        return OrinyxClient(
            url,
            key,
            transport=httpx.MockTransport(handler),
        )

    args = ["observe", str(path)] + (["--json"] if as_json else [])
    assert cli.main(args, client_factory=factory) == cli.EXIT_ERROR
    captured = capsys.readouterr()
    assert "unexpected run shape (fields: contextNotEvaluated)" in captured.err
    if as_json:
        assert [run["raw"] for run in json.loads(captured.out)["runs"]] == [CLEAN]
    else:
        assert "Observed 1 record" in captured.out
        assert "#0" in captured.out and "#1" not in captured.out


def test_clean_run_exits_0(env, tmp_path, capsys):
    from orinyx_mcp.client import VerificationResult

    class Clean(FakeClient):
        def verify(self, claims, **kwargs):
            clean = {
                **RUN,
                "verdicts": RUN["verdicts"][1:2],
                "aggregate": {"total": 1, "supported": 1, "contradicted": 0, "abstain": 0},
            }
            return VerificationResult.from_json(clean)

    path = tmp_path / "claims.json"
    path.write_text(json.dumps(CLAIMS))
    assert cli.main(["verify", "--file", str(path)], client_factory=lambda u, k: Clean()) == 0


def test_all_abstain_run_exits_3_not_clean(env, tmp_path, capsys):
    """No flag is not the same as verified: an abstain means the label did not settle it."""
    from orinyx_mcp.client import VerificationResult

    class Unsettled(FakeClient):
        def verify(self, claims, **kwargs):
            run = {
                **RUN,
                "verdicts": RUN["verdicts"][2:],
                "aggregate": {"total": 1, "supported": 0, "contradicted": 0, "abstain": 1},
            }
            return VerificationResult.from_json(run)

    path = tmp_path / "claims.json"
    path.write_text(json.dumps(CLAIMS))
    code = cli.main(["verify", "--file", str(path)], client_factory=lambda u, k: Unsettled())
    assert code == cli.EXIT_NOT_VERIFIED == 3


def test_usage_errors_never_exit_with_the_flagged_code(env, capsys):
    """argparse exits 2 on a usage error; 2 means "flagged" here, so usage errors exit 1."""
    for argv in (["verify"], ["export", "x", "--format", "html", "--out", "f"], ["nope"]):
        with pytest.raises(SystemExit) as excinfo:
            cli.main(argv, client_factory=lambda u, k: FakeClient())
        assert excinfo.value.code == 1, argv


def test_get_and_accuracy_commands(env, capsys):
    assert cli.main(["get", RUN["runId"]], client_factory=lambda u, k: FakeClient()) == 2
    assert "Checked 3 claims" in capsys.readouterr().out
    assert cli.main(["accuracy", RUN["runId"]], client_factory=lambda u, k: FakeClient()) == 0
    assert "ACCURACY (physician review)" in capsys.readouterr().out


def test_export_writes_the_file(env, tmp_path, capsys):
    out = tmp_path / "report.pdf"
    code = cli.main(
        ["export", RUN["runId"], "--format", "report", "--out", str(out)],
        client_factory=lambda u, k: FakeClient(),
    )
    assert code == 0 and out.read_bytes() == b"data"
    assert str(out) in capsys.readouterr().out


def test_missing_credentials_exit_1(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ORINYX_API_URL", raising=False)
    monkeypatch.delenv("ORINYX_API_KEY", raising=False)
    path = tmp_path / "claims.json"
    path.write_text(json.dumps(CLAIMS))
    assert cli.main(["verify", "--file", str(path)]) == 1
    assert "ORINYX_API_KEY" in capsys.readouterr().err


def test_api_errors_exit_1_with_the_message(env, capsys):
    from orinyx_mcp.client import OrinyxApiError

    class Broken(FakeClient):
        def get_run(self, run_id):
            raise OrinyxApiError(404, "not_found", "Verification run x not found.")

    assert cli.main(["get", "x"], client_factory=lambda u, k: Broken()) == 1
    assert "not found" in capsys.readouterr().err


# --- observe: read an agent's saved output and check every order in it --------------------


def _run(**aggregate):
    """A run whose verdict rows match the given aggregate counts."""
    counts = {"total": 1, "supported": 0, "contradicted": 0, "abstain": 0, **aggregate}
    rows = [
        {**RUN["verdicts"][0], "verdict": verdict}
        for verdict in ("supported", "contradicted", "abstain", "unreadable")
        for _ in range(counts.get(verdict, 0))
    ]
    return {**RUN, "aggregate": counts, "verdicts": rows}


CLEAN = _run(supported=1)
ABSTAINED = _run(abstain=1)


class Recorder(FakeClient):
    """Returns the queued runs in order (the flagged RUN once the queue is empty)."""

    def __init__(self, *runs):
        super().__init__()
        self.runs = list(runs)

    def verify_orders(self, orders, **kwargs):
        from orinyx_mcp.client import VerificationResult

        self.calls.append(("verify_orders", orders, kwargs))
        return VerificationResult.from_json(self.runs.pop(0) if self.runs else RUN)


def _observe(argv, client):
    return cli.main(["observe", *argv], client_factory=lambda u, k: client)


def _jsonl(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def test_observe_txt_sends_each_line_as_an_order(env, tmp_path, capsys):
    path = tmp_path / "turn.txt"
    path.write_text("warfarin 20 mg by mouth daily\n\n  lisinopril 10 mg daily  \n")
    fake = Recorder()
    code = _observe([str(path), "--tool", "acme-scribe", "--tool-version", "1.4.2"], fake)
    assert code == cli.EXIT_FLAGGED
    assert fake.calls == [
        (
            "verify_orders",
            ["warfarin 20 mg by mouth daily", "lisinopril 10 mg daily"],
            {"tool_name": "acme-scribe", "tool_version": "1.4.2", "check_interactions": False},
        )
    ]
    out = capsys.readouterr().out
    assert f"turn.txt#0  run {RUN['runId']}" in out


def test_observe_jsonl_one_run_per_record_with_a_dotted_field(env, tmp_path, capsys):
    path = _jsonl(
        tmp_path / "trace.jsonl",
        [
            {"output": {"orders": ["warfarin 5 mg daily", "aspirin 81 mg daily"]}},
            {"output": {"orders": "metformin 500 mg twice daily\nlisinopril 10 mg daily"}},
        ],
    )
    fake = Recorder(CLEAN, CLEAN)
    code = _observe([str(path), "--field", "output.orders", "--check-interactions"], fake)
    assert code == cli.EXIT_CLEAN
    assert [call[1] for call in fake.calls] == [
        ["warfarin 5 mg daily", "aspirin 81 mg daily"],
        ["metformin 500 mg twice daily", "lisinopril 10 mg daily"],
    ]
    assert all(call[2]["check_interactions"] for call in fake.calls)


def test_observe_directory_reads_supported_files_in_order(env, tmp_path, capsys):
    (tmp_path / "b.txt").write_text("warfarin 5 mg daily\n")
    _jsonl(tmp_path / "a.jsonl", [{"orders": ["aspirin 81 mg daily"]}])
    (tmp_path / "c.json").write_text(json.dumps([{"orders": ["metformin 500 mg daily"]}]))
    (tmp_path / "notes.md").write_text("not read")
    fake = Recorder(CLEAN, CLEAN, CLEAN)
    assert _observe([str(tmp_path)], fake) == cli.EXIT_CLEAN
    assert [call[1] for call in fake.calls] == [
        ["aspirin 81 mg daily"],
        ["warfarin 5 mg daily"],
        ["metformin 500 mg daily"],
    ]


def test_observe_names_records_without_the_field(env, tmp_path, capsys):
    path = _jsonl(tmp_path / "t.jsonl", [{"text": "no orders here"}, {"orders": ["x 1 mg"]}])
    fake = Recorder(CLEAN)
    assert _observe([str(path)], fake) == cli.EXIT_CLEAN
    assert len(fake.calls) == 1
    out = capsys.readouterr().out
    assert "Skipped 1 record without 'orders': t.jsonl#0" in out


def test_observe_displays_file_names_on_one_line(env, tmp_path, capsys):
    path = _jsonl(tmp_path / "turn\n\tdata\x1b.jsonl", [{"orders": ["x 1 mg"]}, {}])
    assert _observe([str(path)], Recorder(CLEAN)) == cli.EXIT_CLEAN
    assert capsys.readouterr().out == (
        f"turn data\\x1b.jsonl#0  run {RUN['runId']}  "
        "1 claims: 0 flagged, 1 supported, 0 abstained\n"
        "Observed 1 record, 1 claims: 0 flagged, 1 supported, 0 abstained. "
        "Read one in full: orinyx get <run id>\n"
        "Skipped 1 record without 'orders': turn data\\x1b.jsonl#1\n"
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('{"orders": ["call 555-123-4567"]}', "#0: looks like it holds a patient identifier"),
        ('{"orders": 5}', "#0: 'orders' is neither a string nor a list of strings"),
        ("{", "#0: not JSON"),
        (json.dumps({"orders": ["x"] * 51}), "#0: 51 orders; one run takes at most"),
        (json.dumps({"orders": ["x" * 501]}), "#0: order 1 is 501 characters"),
    ],
)
def test_observe_refusals_display_the_file_name_on_one_line(
    env, tmp_path, capsys, content, message
):
    path = tmp_path / "turn\n\tdata\x1b.jsonl"
    path.write_text(content + "\n")
    fake = Recorder()
    assert _observe([str(path)], fake) == cli.EXIT_ERROR
    assert fake.calls == []
    err = capsys.readouterr().err
    assert err.startswith("orinyx: turn data\\x1b.jsonl" + message)
    assert err.count("\n") == 1 and "\x1b" not in err


def test_observe_screen_hit_refuses_everything_and_never_repeats_the_text(env, tmp_path, capsys):
    _jsonl(tmp_path / "a.jsonl", [{"orders": ["warfarin 5 mg daily"]}])
    _jsonl(tmp_path / "b.jsonl", [{"orders": ["aspirin 81 mg daily", "call 555-123-4567"]}])
    fake = Recorder()
    assert _observe([str(tmp_path)], fake) == cli.EXIT_ERROR
    assert fake.calls == []
    err = capsys.readouterr().err
    assert "b.jsonl#0" in err and "phone" in err
    assert "555-123-4567" not in err


def _screening_client(calls, patterns=None):
    """A real client over a stub API that records each request; the API's own screen is
    served when `patterns` is given, and absent (404) when not."""

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/v1/screen/patterns":
            if patterns is None:
                return httpx.Response(404, json={"error": {"code": "not_found", "message": "no"}})
            return httpx.Response(200, json={"patterns": patterns})
        return httpx.Response(200, json=CLEAN)

    return lambda url, key: OrinyxClient(url, key, transport=httpx.MockTransport(handler))


def _claims_file(tmp_path, *claims, **body):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps({"assertions": list(claims), **body} if body else list(claims)))
    return path


@pytest.mark.parametrize("as_json", [False, True])
def test_verify_screen_hit_sends_nothing_and_never_repeats_the_text(env, tmp_path, capsys, as_json):
    hit = {**CLAIMS[0], "rawText": "warfarin 5 mg, call 555-123-4567"}
    path = _claims_file(tmp_path, CLAIMS[0], hit)
    calls = []
    argv = ["verify", "--file", str(path)] + (["--json"] if as_json else [])
    assert cli.main(argv, client_factory=_screening_client(calls)) == cli.EXIT_ERROR
    assert calls == []
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "orinyx: claim 2 (rawText): looks like it holds a patient identifier (phone). "
        "Nothing was sent. Verify synthetic test data only.\n"
    )


def test_verify_never_repeats_a_field_name_that_is_itself_an_identifier(env, tmp_path, capsys):
    path = _claims_file(tmp_path, {**CLAIMS[0], "MRN 1234": "x"})
    calls = []
    argv = ["verify", "--file", str(path)]
    assert cli.main(argv, client_factory=_screening_client(calls)) == cli.EXIT_ERROR
    assert calls == []
    err = capsys.readouterr().err
    assert "claim 1 (another field)" in err and "1234" not in err


def test_verify_also_reads_with_the_apis_own_patterns(env, tmp_path, capsys):
    served = [{"name": "lot", "pattern": r"\bLOT\b", "flags": 0}]
    path = _claims_file(tmp_path, {**CLAIMS[0], "rawText": "warfarin 5 mg LOT 7"})
    calls = []
    argv = ["verify", "--file", str(path)]
    assert cli.main(argv, client_factory=_screening_client(calls, served)) == cli.EXIT_ERROR
    assert calls == [("GET", "/v1/screen/patterns")]
    assert "claim 1 (rawText)" in capsys.readouterr().err


def test_verify_sends_clean_claims_after_the_screen(env, tmp_path, capsys):
    path = _claims_file(tmp_path, CLAIMS[0])
    calls = []
    argv = ["verify", "--file", str(path)]
    assert cli.main(argv, client_factory=_screening_client(calls)) == cli.EXIT_CLEAN
    assert calls == [("GET", "/v1/screen/patterns"), ("POST", "/v1/verifications")]


@pytest.mark.parametrize("command", ["verify", "observe"])
@pytest.mark.parametrize(
    ("flags", "words"),
    [
        (["--tool", "agent 555-123-4567"], "tool name"),
        (["--tool-version", "123-45-6789"], "tool version"),
    ],
)
def test_the_tool_name_and_version_are_screened(env, tmp_path, capsys, command, flags, words):
    claims = _claims_file(tmp_path, CLAIMS[0])
    orders = tmp_path / "turn.txt"
    orders.write_text("warfarin 5 mg by mouth daily\n")
    calls = []
    argv = ["verify", "--file", str(claims)] if command == "verify" else ["observe", str(orders)]
    code = cli.main([*argv, *flags], client_factory=_screening_client(calls))
    assert code == cli.EXIT_ERROR and calls == []
    err = capsys.readouterr().err
    assert words in err and "Nothing was sent." in err
    assert "555-123-4567" not in err and "123-45-6789" not in err


def test_a_tool_name_in_the_claims_file_is_screened(env, tmp_path, capsys):
    path = _claims_file(tmp_path, CLAIMS[0], toolName="agent 555-123-4567")
    calls = []
    argv = ["verify", "--file", str(path)]
    assert cli.main(argv, client_factory=_screening_client(calls)) == cli.EXIT_ERROR
    assert calls == [] and "tool name" in capsys.readouterr().err


def test_observe_reads_each_order_as_the_api_would_store_it(env, tmp_path, capsys):
    path = _jsonl(tmp_path / "a.jsonl", [{"orders": ["warfarin 5 mg 555" + " " * 3 + "123-4567"]}])
    fake = Recorder()
    assert _observe([str(path)], fake) == cli.EXIT_ERROR
    assert fake.calls == [] and "phone" in capsys.readouterr().err


def test_observe_refuses_records_over_the_api_limits(env, tmp_path, capsys):
    too_many = _jsonl(tmp_path / "many.jsonl", [{"orders": ["x 1 mg"] * 51}])
    too_long = _jsonl(tmp_path / "long.jsonl", [{"orders": ["x" * 501]}])
    for path, words in ((too_many, "51 orders"), (too_long, "500 characters")):
        fake = Recorder()
        assert _observe([str(path)], fake) == cli.EXIT_ERROR
        assert fake.calls == []
        assert words in capsys.readouterr().err


def test_observe_exit_is_the_worst_run(env, tmp_path, capsys):
    path = _jsonl(tmp_path / "t.jsonl", [{"orders": ["a 1 mg"]}, {"orders": ["b 1 mg"]}])
    assert _observe([str(path)], Recorder(RUN, CLEAN)) == cli.EXIT_FLAGGED
    assert _observe([str(path)], Recorder(CLEAN, ABSTAINED)) == cli.EXIT_NOT_VERIFIED
    assert _observe([str(path)], Recorder(CLEAN, CLEAN)) == cli.EXIT_CLEAN


def test_observe_with_nothing_to_check_is_an_error(env, tmp_path, capsys):
    path = _jsonl(tmp_path / "t.jsonl", [{"text": "no orders"}])
    fake = Recorder()
    assert _observe([str(path)], fake) == cli.EXIT_ERROR
    assert fake.calls == []
    assert "no orders" in capsys.readouterr().err.lower()


def test_observe_json_output(env, tmp_path, capsys):
    path = _jsonl(tmp_path / "t.jsonl", [{"orders": ["a 1 mg"]}, {"note": "none"}])
    assert _observe([str(path), "--json"], Recorder(CLEAN)) == cli.EXIT_CLEAN
    body = json.loads(capsys.readouterr().out)
    assert body["skipped"] == ["t.jsonl#1"]
    assert [(r["source"], r["runId"]) for r in body["runs"]] == [("t.jsonl#0", RUN["runId"])]
    assert body["runs"][0]["raw"]["aggregate"] == CLEAN["aggregate"]


def test_observe_api_error_keeps_the_runs_already_made(env, tmp_path, capsys):
    from orinyx_mcp.client import OrinyxApiError

    class FailsSecond(Recorder):
        def verify_orders(self, orders, **kwargs):
            if self.calls:
                raise OrinyxApiError(503, "unavailable", "Engine unavailable.")
            return super().verify_orders(orders, **kwargs)

    path = _jsonl(tmp_path / "t.jsonl", [{"orders": ["a 1 mg"]}, {"orders": ["b 1 mg"]}])
    assert _observe([str(path)], FailsSecond(CLEAN)) == cli.EXIT_ERROR
    captured = capsys.readouterr()
    assert f"t.jsonl#0  run {RUN['runId']}" in captured.out
    assert "t.jsonl#1" in captured.err and "Engine unavailable." in captured.err


def test_observe_unreadable_input_is_an_error(env, tmp_path, capsys):
    bad = tmp_path / "t.jsonl"
    bad.write_text("{not json\n")
    assert _observe([str(bad)], Recorder()) == cli.EXIT_ERROR
    assert "t.jsonl" in capsys.readouterr().err
