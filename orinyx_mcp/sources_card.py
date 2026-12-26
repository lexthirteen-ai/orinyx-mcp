"""The "Cited sources" card (an MCP App) shown beside a verification result. The page holds no
credential and may reach no network: it reads the citations in the result it is given."""

from importlib import resources

from mcp.server.apps import Apps, ResourceCsp

SOURCES_URI = "ui://orinyx/sources-card"
SOURCES_META = {"ui": {"resourceUri": SOURCES_URI}}


def add_sources_card(apps: Apps) -> Apps:
    html = resources.files("orinyx_mcp").joinpath("assets/sources-card.html").read_text("utf-8")
    apps.add_html_resource(
        SOURCES_URI,
        html,
        name="Cited sources",
        description="The sources a verification result cites. Not for clinical use.",
        csp=ResourceCsp(connect_domains=[], resource_domains=[], frame_domains=[]),
        prefers_border=True,
    )
    return apps
