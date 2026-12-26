"""The sources card as a connected MCP client sees it, and its reading rules.

The rules are tested by `sources_card_harness.mjs`, which runs the script the card ships.
Nothing here proves that a real chat app draws the card.
"""

import os
import shutil
import subprocess
from importlib import resources
from pathlib import Path

import pytest

from tests.test_text import RUN
from tests.test_tools import FakeClient

URI = "ui://orinyx/sources-card"
ARENA_URI = "ui://orinyx/arena-window"
CALLS = {
    "verify_medications": {"claims": []},
    "verify_order_text": {"orders": ["warfarin 20 mg daily"]},
    "get_verification": {"run_id": RUN["runId"]},
}


def _page():
    return resources.files("orinyx_mcp").joinpath("assets/sources-card.html")


def _server(**options):
    pytest.importorskip("mcp")
    from mcp import Client
    from orinyx_mcp.server import build_server, shared

    return Client(build_server(shared(FakeClient()), **options), mode="legacy")


@pytest.mark.parametrize("arena", [False, True])
async def test_every_verification_tool_links_the_card_with_or_without_the_arena(monkeypatch, arena):
    from orinyx_mcp.server import NOT_FOR_CLINICAL_USE

    monkeypatch.setenv("ORINYX_ARENA_ENABLED", "true" if arena else "false")
    async with _server() as client:
        tools = (await client.list_tools()).tools
        linked = {tool.name: tool for tool in tools if (tool.meta or {}).get("ui")}
        links = {name: tool.meta["ui"]["resourceUri"] for name, tool in linked.items()}
        assert links == dict.fromkeys(CALLS, URI) | (
            {"watch_arena_battle": ARENA_URI} if arena else {}
        )
        assert all(t.description.startswith(NOT_FOR_CLINICAL_USE) for t in linked.values())
        served = {str(r.uri) for r in (await client.list_resources()).resources}
        assert {uri for uri in served if uri.startswith("ui://")} == set(links.values())
        (page,) = (await client.read_resource(URI)).contents
    assert page.mime_type == "text/html;profile=mcp-app"
    assert page.meta["ui"]["csp"] == {
        "connectDomains": [],
        "resourceDomains": [],
        "frameDomains": [],
    }
    assert page.text == _page().read_text("utf-8")


async def test_the_card_joins_an_apps_extension_the_caller_already_has():
    pytest.importorskip("mcp")
    from mcp.server.apps import Apps

    apps = Apps()
    apps.add_html_resource("ui://example/other", "<p>x</p>", name="Other")
    async with _server(extensions=[apps]) as client:
        served = {str(r.uri) for r in (await client.list_resources()).resources}
    assert {"ui://example/other", URI} <= served


@pytest.mark.parametrize(("name", "arguments"), CALLS.items())
async def test_a_result_links_the_card_and_changes_nothing_else(name, arguments):
    from orinyx_mcp import tools

    async with _server() as client:
        result = await client.call_tool(name, arguments)
    assert not result.is_error
    assert result.meta["ui"] == {"resourceUri": URI}
    assert [block.text for block in result.content] == [
        getattr(tools, name)(FakeClient(), **arguments)
    ]
    assert result.structured_content == RUN


def test_the_card_is_self_contained_and_calls_no_tool():
    html = _page().read_text("utf-8")
    assert len(html) < 20_000
    for banned in ("http://", "src=", "@import", "innerHTML", "fetch(", "ork_live_", "tools/call"):
        assert banned not in html, banned


def test_the_reading_rules_hold_in_the_script_the_card_ships():
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is missing, so the card's reading rules were not tested")
        pytest.skip("node is not installed")
    harness = Path(__file__).with_name("sources_card_harness.mjs")
    ran = subprocess.run(
        [node, "--test", "--test-reporter=tap", str(harness)],
        env={**os.environ, "SOURCES_CARD_HTML": str(_page())},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "# fail 0" in ran.stdout and "# pass 0" not in ran.stdout
