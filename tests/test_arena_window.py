"""The Arena window as a connected MCP client sees it, and its reading rules.

The rules are tested by `arena_window_harness.mjs`, which runs the script the window ships.
Nothing here proves that a real chat app draws the window.
"""

import json
import os
import shutil
import subprocess
from importlib import resources
from pathlib import Path

import httpx
import pytest
from orinyx_mcp.client import OrinyxClient

URI = "ui://orinyx/arena-window"
BATTLE = "97e5f2f9-0f10-471e-8bdd-5ac4a1438746"
SECRET_TEXT = "Synthetic claim nobody asked to see"
SNAPSHOT = {
    "battleId": BATTLE,
    "domain": "arena_source_challenge",
    "clinicalVerdict": False,
    "status": "open",
    "cursor": 2,
    "challenge": {"id": "EGH-001", "version": "1", "title": "T", "assertion": SECRET_TEXT},
    "attempts": [],
}
PAGE = {
    "data": [{"battleId": BATTLE, "challengeTitle": "T", "status": "open"}],
    "pagination": {"limit": 20, "offset": 0, "total": 1},
}


def _html() -> str:
    return resources.files("orinyx_mcp").joinpath("assets/arena-window.html").read_text("utf-8")


def _server(handler):
    pytest.importorskip("mcp")
    from mcp import Client
    from orinyx_mcp.server import build_server, shared

    api = OrinyxClient(
        "https://api.orinyx.example", "ork_live_test", transport=httpx.MockTransport(handler)
    )
    return Client(build_server(shared(api)), mode="legacy")


@pytest.fixture
def arena_on(monkeypatch):
    monkeypatch.setenv("ORINYX_ARENA_ENABLED", "true")
    monkeypatch.delenv("ORINYX_ARENA_URL", raising=False)


@pytest.mark.parametrize("value", [None, "", "false", "TRUE", "1"])
async def test_without_the_exact_flag_there_is_no_window_and_no_tool(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("ORINYX_ARENA_ENABLED", raising=False)
    else:
        monkeypatch.setenv("ORINYX_ARENA_ENABLED", value)
    async with _server(lambda _: pytest.fail("listing reached the API")) as client:
        assert "watch_arena_battle" not in {t.name for t in (await client.list_tools()).tools}
        assert URI not in {str(r.uri) for r in (await client.list_resources()).resources}


async def test_one_tool_opens_the_window_and_the_window_may_reach_no_network(arena_on):
    from orinyx_mcp.server import NOT_FOR_CLINICAL_USE

    async with _server(lambda _: pytest.fail("listing reached the API")) as client:
        tools = (await client.list_tools()).tools
        linked = [tool for tool in tools if (tool.meta or {}).get("ui")]
        linked = [tool for tool in linked if tool.meta["ui"]["resourceUri"] == URI]
        assert [tool.name for tool in linked] == ["watch_arena_battle"]
        assert linked[0].meta["ui"] == {"resourceUri": URI}
        assert linked[0].description.startswith(NOT_FOR_CLINICAL_USE)
        (page,) = (await client.read_resource(URI)).contents
    assert page.mime_type == "text/html;profile=mcp-app"
    assert page.meta["ui"]["csp"] == {
        "connectDomains": [],
        "resourceDomains": [],
        "frameDomains": [],
    }
    assert page.text == _html()


async def test_a_battle_id_answers_with_its_status_and_never_the_challenge_text(arena_on):
    paths = []

    def handler(request):
        paths.append((request.method, request.url.path, request.headers["Authorization"]))
        return httpx.Response(200, json=SNAPSHOT)

    async with _server(handler) as client:
        result = await client.call_tool("watch_arena_battle", {"battle_id": BATTLE})
    assert not result.is_error
    assert json.loads(result.content[0].text) == {
        "battleId": BATTLE,
        "clinicalVerdict": False,
        "domain": "arena_source_challenge",
        "status": "open",
    }
    assert result.meta["ui"] == {"resourceUri": URI}
    assert SECRET_TEXT not in result.model_dump_json()
    assert paths == [("GET", f"/v1/arena/battles/{BATTLE}", "Bearer ork_live_test")]


async def test_no_battle_id_answers_with_the_callers_own_list(arena_on):
    paths = []

    def handler(request):
        paths.append((request.method, request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=PAGE)

    async with _server(handler) as client:
        result = await client.call_tool("watch_arena_battle", {})
    assert json.loads(result.content[0].text) == PAGE
    assert paths == [("GET", "/v1/arena/battles", {"limit": "20", "offset": "0"})]


async def test_a_refused_battle_is_an_error_and_never_an_empty_one(arena_on):
    body = {"error": {"code": "not_found", "message": "Battle not found."}}
    async with _server(lambda _: httpx.Response(404, json=body)) as client:
        result = await client.call_tool("watch_arena_battle", {"battle_id": BATTLE})
    assert result.is_error and "(404)" in result.content[0].text


def test_the_window_is_self_contained_and_calls_read_tools_only():
    html = _html()
    assert len(html) < 60_000
    for banned in ("http://", "https://", "src=", "@import", "innerHTML", "fetch(", "ork_live_"):
        assert banned not in html, banned
    for write in ("start_arena_challenge", "submit_arena_answer", "start_arena_rematch"):
        assert write not in html
    assert "Synthetic challenge" in html and "Not a clinical verdict" in html


def test_the_reading_rules_hold_in_the_script_the_window_ships():
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is missing, so the window's reading rules were not tested")
        pytest.skip("node is not installed")
    harness = Path(__file__).with_name("arena_window_harness.mjs")
    html = resources.files("orinyx_mcp").joinpath("assets/arena-window.html")
    ran = subprocess.run(
        [node, "--test", "--test-reporter=tap", str(harness)],
        env={**os.environ, "ARENA_WINDOW_HTML": str(html)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "# fail 0" in ran.stdout and "# pass 0" not in ran.stdout
