"""The watch-only Arena window (an MCP App). The page holds no credential and may reach no
network: the chat app makes each read for it, as the signed-in caller."""

from importlib import resources

from mcp.server.apps import Apps, ResourceCsp
from mcp.types import CallToolResult, TextContent

WINDOW_URI = "ui://orinyx/arena-window"
WINDOW_META = {"ui": {"resourceUri": WINDOW_URI}}


def add_arena_window(apps: Apps) -> Apps:
    html = resources.files("orinyx_mcp").joinpath("assets/arena-window.html").read_text("utf-8")
    apps.add_html_resource(
        WINDOW_URI,
        html,
        name="Orinyx Arena",
        description="Watch a synthetic Arena battle. Not a clinical verdict.",
        csp=ResourceCsp(connect_domains=[], resource_domains=[], frame_domains=[]),
        prefers_border=True,
    )
    return apps


def in_window(text: str) -> CallToolResult:
    """A text result that also opens the window in a chat app that can show one."""
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content={"result": text},
        _meta=WINDOW_META,
    )
