"""Regression cases, MCP side: the cases that the free client can carry
on its own (fake clients and httpx.MockTransport, never the engine, never the network).

Cases already covered by other tests (in test_text.py, test_client.py, test_tools.py and
test_http.py) are not repeated here. This file pins the engine's one-drug-per-order refusal
wording through the client, interaction-flag passthrough, the transport failure on the client
itself, structured MCP results, and rendering determinism."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import httpx
import jsonschema
import pytest
from orinyx_mcp import tools
from orinyx_mcp.client import OrinyxApiError, OrinyxClient
from orinyx_mcp.server import build_server, shared
from orinyx_mcp.text import render_run_table, render_run_text

from tests.test_text import RUN
from tests.test_tools import FakeClient

ONE_ORDER_TWO_DRUGS = "Warfarin 5 mg by mouth daily and ibuprofen 800 mg by mouth three times daily"
TWO_ORDERS = ["Warfarin 5 mg by mouth daily", "ibuprofen 800 mg by mouth three times daily"]
ONE_DRUG_PER_ORDER_MESSAGE = (
    "Order 1: One drug per order; this order names several (Warfarin, ibuprofen)."
)


def _client(handler) -> OrinyxClient:
    return OrinyxClient(
        "https://orinyx.example", "ork_live_test", transport=httpx.MockTransport(handler)
    )


# --- the engine's 422 reaches the agent with the engine's words ----------------------------------


def test_the_engines_one_drug_per_order_refusal_is_passed_through_verbatim():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        error = {"code": "validation_failed", "message": ONE_DRUG_PER_ORDER_MESSAGE, "details": []}
        return httpx.Response(422, json={"error": error})

    with pytest.raises(OrinyxApiError) as caught:
        _client(handler).verify_orders([ONE_ORDER_TWO_DRUGS])
    assert seen[0]["orders"] == [ONE_ORDER_TWO_DRUGS]
    assert (caught.value.status, caught.value.code) == (422, "validation_failed")
    assert caught.value.message == ONE_DRUG_PER_ORDER_MESSAGE
    assert str(caught.value) == f"validation_failed (422): {ONE_DRUG_PER_ORDER_MESSAGE}"


def test_a_pydantic_422_keeps_its_field_details():
    def handler(request: httpx.Request) -> httpx.Response:
        envelope = {
            "error": {
                "code": "validation_failed",
                "message": "Request validation failed.",
                "details": [{"field": "orders", "message": "List should have at least 1 item"}],
            }
        }
        return httpx.Response(422, json=envelope)

    with pytest.raises(OrinyxApiError) as caught:
        _client(handler).verify_orders([])
    assert caught.value.status == 422
    assert [d["field"] for d in caught.value.details] == ["orders"]


# --- two orders, interaction checking on ---------------------------------------------------------


def test_check_interactions_true_reaches_the_api_call_with_both_orders():
    client = FakeClient()
    tools.verify_order_text(client, orders=TWO_ORDERS, check_interactions=True)
    assert client.calls == [
        (
            "verify_orders",
            TWO_ORDERS,
            {"tool_name": None, "tool_version": None, "check_interactions": True},
        )
    ]


# --- source retrieval failure (the API itself is unreachable) ------------------------------------


def test_an_unreachable_api_is_a_typed_transport_error_without_the_bearer():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(OrinyxApiError) as caught:
        _client(handler).verify_orders(TWO_ORDERS)
    assert (caught.value.status, caught.value.code) == (0, "transport_error")
    assert "connection refused" in caught.value.message
    assert "ork_live_test" not in str(caught.value)


def test_a_5xx_from_the_api_is_an_api_error_not_a_crash():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream label source unavailable")

    with pytest.raises(OrinyxApiError) as caught:
        _client(handler).verify_orders(TWO_ORDERS)
    assert caught.value.status == 503


# --- structured result beside the text -----------------------------------------------------------


CONTRACT_PATH = Path(__file__).parent / "contract" / "orinyx_mcp_contract.json"
CONTRACT = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
VERIFICATION = CONTRACT["verification"]


async def test_verification_text_matches_pre_structured_mcp_bytes():
    server = build_server(shared(FakeClient()))
    arguments = {
        "verify_medications": {"claims": []},
        "verify_order_text": {"orders": TWO_ORDERS},
        "get_verification": {"run_id": RUN["runId"]},
    }
    for name, args in arguments.items():
        result = await server.call_tool(name, args)
        (block,) = result.content
        assert block.type == "text"
        assert hashlib.sha256(block.text.encode()).hexdigest() == VERIFICATION["textSha256"][name]
        assert result.structured_content == RUN


def _assert_parity(result, api, schema):
    data = result.model_dump(by_alias=True, exclude_none=True)["structuredContent"]
    assert data == api
    assert set(VERIFICATION["responseFields"]) <= set(schema["required"])
    assert "raw" not in schema["properties"]
    jsonschema.validate(data, schema)
    rows, aggregate = data["verdicts"], data["aggregate"]
    assert len(rows) == aggregate["total"]
    counts = Counter(row["verdict"] for row in rows)
    assert counts["contradicted"] + counts["unreadable"] == (
        aggregate["contradicted"] + aggregate["unreadable"]
    )
    assert counts == {key: aggregate[key] for key in VERIFICATION["counts"]}
    for row, expected in zip(rows, api["verdicts"], strict=True):
        for field in VERIFICATION["rowFields"]:
            assert row[field] == expected[field]


@pytest.mark.parametrize("name", ["verify_order_text", "verify_medications"])
async def test_verification_api_parity_and_readback(name):
    engine = json.loads((CONTRACT_PATH.parent / CONTRACT["extends"]).read_text(encoding="utf-8"))
    rows = [
        {"check": engine["checks"]["names"][0], "rxcui": "11289", **row} for row in RUN["verdicts"]
    ]
    rows.append(
        {
            **rows[2],
            "verdictId": 14,
            "rawText": "warfarin 5 md daily",
            "claimType": "dose_range",
            "verdict": "unreadable",
            "explanation": engine["unreadable_marker_witnesses"]["readability_unit_facet_reason"],
            "check": "semantic_mapping",
        }
    )
    saved = {
        **RUN,
        "verdicts": rows,
        "checksVersion": engine["checks"]["checksVersion"],
        "aggregate": {
            **RUN["aggregate"],
            "total": 4,
            "unreadable": 1,
            "abstainRate": 0.25,
            "bySeverity": {"moderate": 1},
        },
        "kgVersion": "synthetic",
    }
    base = "/v1/verifications"
    if name == "verify_order_text":
        orders = [row["rawText"] for row in rows]
        args = {"orders": orders}
        path, body = base + "/orders", {"orders": orders, "checkInteractions": False}
        notes = [{"index": i, "claimIndexes": [i]} for i in range(len(orders))]
        saved["orders"] = notes
        created = {
            **saved,
            "orders": [
                {
                    **note,
                    "text": row["rawText"],
                    "drug": row["drug"],
                    "drugSource": "knowledge_base",
                }
                for note, row in zip(notes, rows, strict=True)
            ],
        }
    else:
        claims = [{key: row[key] for key in ("rawText", "drug", "claimType")} for row in rows]
        args = {"claims": claims}
        path, body = base, {"assertions": claims, "checkInteractions": False}
        created = saved

    def respond(request):
        if request.method == "POST":
            assert request.url.path == path
            assert json.loads(request.content) == body
            return httpx.Response(201, json=created)
        if request.url.path == f"{base}/{saved['runId']}/accuracy":
            return httpx.Response(
                404, json={"error": {"code": "not_found", "message": "No review"}}
            )
        assert request.url.path == f"{base}/{saved['runId']}"
        return httpx.Response(200, json=saved)

    with (
        _client(respond) as client,
        httpx.Client(
            base_url="https://orinyx.example", transport=httpx.MockTransport(respond)
        ) as api,
    ):
        server = build_server(shared(client))
        schemas = {tool.name: tool.output_schema for tool in await server.list_tools()}
        assert all(schemas[tool] for tool in VERIFICATION["tools"])
        result = await server.call_tool(name, args)
        _assert_parity(result, api.post(path, json=body).json(), schemas[name])
        run_id = result.structured_content["runId"]
        readback = await server.call_tool("get_verification", {"run_id": run_id})
        _assert_parity(readback, api.get(f"{base}/{run_id}").json(), schemas["get_verification"])
        assert readback.structured_content["runId"] == run_id


def test_today_the_tool_returns_text_that_names_the_run_id():
    result = tools.verify_order_text(FakeClient(), orders=TWO_ORDERS)
    assert isinstance(result, str) and RUN["runId"] in result


# --- repeated identical input --------------------------------------------------------------------


def test_rendering_the_same_run_twice_is_byte_identical():
    assert render_run_table(RUN) == render_run_table(RUN)
    assert render_run_text(RUN) == render_run_text(RUN)
    first = tools.verify_order_text(FakeClient(), orders=TWO_ORDERS, check_interactions=True)
    second = tools.verify_order_text(FakeClient(), orders=TWO_ORDERS, check_interactions=True)
    assert first == second
