"""Hosted OAuth and PyPI/source installs keep credential and safety guidance visible."""

import re
import shlex
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# The five files this change touched, and every doc under docs/.
CHANGED = (
    "README.md",
    "docs/QUICKSTART.md",
    "docs/TROUBLESHOOTING.md",
    "SECURITY.md",
    "CHANGELOG.md",
)
DEVELOPERS_URL = "https://orinyx.io/developers"
PACKAGE_LINE = (
    "The only official package is `orinyx-mcp`, published only from "
    "`github.com/lexthirteen-ai/orinyx-mcp`. Anything else named orinyx isn't Orinyx's."
)
README_ACCESS_LINE = (
    "For a live check, sign in to the hosted connector or use [CLI login](#cli-login) "
    "on your computer. Self-serve API keys and the CLI or CI workflows that need a new key "
    "are not available yet."
)
HOSTED_URL = "https://orinyx-mcp.fly.dev/mcp"
CLAUDE_CODE_HOSTED = f"claude mcp add --transport http orinyx {HOSTED_URL}"
CURSOR_JSON = '{"mcpServers": {"orinyx": {"url": "https://orinyx-mcp.fly.dev/mcp"}}}'
WARNING = "never commit a client config file that holds a key"
WARNING_NAMES = ("claude_desktop_config.json", ".cursor/mcp.json")

# A PyPI install of any Orinyx name: pip/pip3/pipx/uv pip/uv tool install, uv add, or a
# uvx/pipx run/uv tool run, with any flags, quoted or pinned. A from-source install
# (`pip install -e .`, `pip install "git+https://...orinyx-mcp.git@<commit>"`) never matches,
# because the name does not follow the command and its flags.
PYPI_INSTALL = re.compile(
    r"\b(?:(?:pip3?|pipx|uv\s+pip|uv\s+tool)\s+install|uv\s+add|uvx|pipx\s+run|uv\s+tool\s+run)"
    r"(?:\s+-{1,2}[\w-]+(?:[= ][^\s'\"]+)?)*\s+[\"']?orinyx",
    re.I,
)
SINGULAR_DEVELOPER = re.compile(r"orinyx\.io/developer(?!s)", re.I)
# An 8-character key pattern: shorter than the 16 the tree-wide scan in
# test_config_safety.py uses.
KEY_SHAPED = re.compile(r"ork_(?:live|test|oat|ort)_[A-Za-z0-9]{8,}")
CLI_LOGIN = re.compile(r"\borinyx\s+login\b", re.I)
SUPPORT_POLICY = re.compile(
    r"support window|supported version|only the latest|latest 0\.|\bminor\b|end[ -]of[ -]life|"
    r"\beol\b|deprecat|\bpolicy\b|\blts\b|\buntil\b",
    re.I,
)
HEADING = re.compile(r"(#{1,6}) ")
INLINE_CODE = re.compile(r"`([^`]+)`")


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _collapse(text: str) -> str:
    # Collapse the Markdown line wrapping and bold markers so a phrase matches across a break.
    return " ".join(text.replace("**", "").split())


def _doc_files() -> list[str]:
    docs = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").rglob("*.md"))
    return sorted({"README.md", "SECURITY.md", "CHANGELOG.md", *docs})


def _sections(text: str) -> list[tuple[str, str]]:
    """Each heading (any level) with the text up to the next heading of any level. A `#` line
    inside a code fence (a shell comment) is not a heading."""
    sections: list[tuple[str, str]] = []
    heading, lines, in_fence = "", [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and HEADING.match(line):
            sections.append((heading, "\n".join(lines)))
            heading, lines = line, []
        else:
            lines.append(line)
    sections.append((heading, "\n".join(lines)))
    return sections


def _section(text: str, heading: str) -> str:
    """The text under one heading up to the next heading of the same or a higher level."""
    level = len(HEADING.match(heading).group(1))
    out, inside, in_fence = [], False, False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else HEADING.match(line)
        if match and inside and len(match.group(1)) <= level:
            break
        if inside:
            out.append(line)
        if line == heading:
            inside = True
    assert inside, f"no heading {heading!r}"
    return "\n".join(out)


def _shows_the_key(body: str) -> bool:
    """True if a section shows a config or command holding ORINYX_API_KEY: the name inside a
    code fence, or inside an inline code span that is more than the bare name (for example
    `--header "Authorization: Bearer $ORINYX_API_KEY"`). A table or a sentence naming the
    variable (`ORINYX_API_KEY`) is not a config or a command."""
    in_fence, prose = False, []
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence and "ORINYX_API_KEY" in line:
            return True
        if not in_fence:
            prose.append(line)
    # Inline spans are read outside the fences, so a fence's backticks never pair with them.
    for span in INLINE_CODE.findall(" ".join(" ".join(prose).split())):
        if "ORINYX_API_KEY" in span and span.strip() != "ORINYX_API_KEY":
            return True
    return False


def _warns(body: str) -> bool:
    text = _collapse(body).lower()
    return WARNING in text and all(name in text for name in WARNING_NAMES)


def _unwarned_key_sections(text: str) -> tuple[set[str], list[str]]:
    shown: set[str] = set()
    missing: list[str] = []
    for heading, body in _sections(text):
        if _shows_the_key(body):
            shown.add(heading)
            if not _warns(body):
                missing.append(heading)
    return shown, missing


# --- detectors -----------------------------------------------------------------------------


def test_the_detectors_tell_a_violation_from_an_allowed_form():
    for bad in (
        "pip install orinyx-mcp",
        "pip install orinyx",
        "pip3 install -U orinyx-mcp",
        'pip install "orinyx-mcp==0.1.3"',
        "pip install --upgrade orinyx-mcp==0.1.3",
        "pipx install orinyx-mcp",
        "uv pip install orinyx-mcp",
        "uv tool install orinyx-mcp",
        "uv add orinyx-mcp",
        "uvx orinyx-mcp",
        "uvx orinyx",
        "uvx --from orinyx-mcp orinyx verify",
        "uvx orinyx-mcp@0.1.3",
    ):
        assert PYPI_INSTALL.search(bad), bad
    for good in (
        "pip install -e .",
        'pip install -e ".[dev]"',
        'pip install "git+https://github.com/lexthirteen-ai/orinyx-mcp.git@<commit>"',
        "Claude Desktop: `spawn <command> ENOENT` (for example `spawn uvx ENOENT`)",
        "The package is not published to PyPI; install it from a checkout.",
    ):
        assert not PYPI_INSTALL.search(good), good
    assert SINGULAR_DEVELOPER.search("https://orinyx.io/developer")
    assert SINGULAR_DEVELOPER.search("[x](https://orinyx.io/developer/)")
    assert not SINGULAR_DEVELOPER.search(DEVELOPERS_URL)
    assert KEY_SHAPED.search("ork_live_" + "Ab3dEf7h")  # 8 characters is enough
    assert not KEY_SHAPED.search("ork_live_" + "Ab3dEf7")  # 7 is not
    assert not KEY_SHAPED.search("<your ork_live_ key>")
    assert not KEY_SHAPED.search("a key (`ork_live_...`)")
    assert CLI_LOGIN.search("run `orinyx login`")
    assert SUPPORT_POLICY.search("During the beta, only the latest 0.x minor is supported.")


def test_the_warning_check_finds_a_key_section_without_the_warning():
    text = (
        "## Fenced\n\n```bash\nexport ORINYX_API_KEY=<key>\n```\n\n"
        '## Inline\n\nAdd `--header "Authorization: Bearer $ORINYX_API_KEY"`.\n\n'
        '## Warned\n\n```json\n{"ORINYX_API_KEY": "<key>"}\n```\n\n'
        "**Never commit a client config file that holds a key**, such as\n"
        "`claude_desktop_config.json` or `.cursor/mcp.json`.\n\n"
        "## Named only\n\nCredentials come from `ORINYX_API_KEY` only.\n\n"
        "## Fence comment\n\n```bash\n# not a heading\nexport ORINYX_API_KEY=<key>\n```\n"
    )
    shown, missing = _unwarned_key_sections(text)
    assert shown == {"## Fenced", "## Inline", "## Warned", "## Fence comment"}
    assert missing == ["## Fenced", "## Inline", "## Fence comment"]


# --- the docs ------------------------------------------------------------------------------


def test_staging_deploy_names_its_app_and_supplies_the_image_revision_to_the_build():
    lines = _read("docs/DEPLOY.md").replace("\\\n", " ").splitlines()
    staging = [
        line for line in lines if line.startswith("fly deploy ") and "fly.staging.toml" in line
    ]
    assert len(staging) == 1
    command = shlex.split(staging[0])
    # An exported FLY_APP would otherwise win over the app in fly.staging.toml.
    assert command[command.index("-a") + 1] == "orinyx-mcp-staging"
    assert command[command.index("--image-label") + 1] == "$release_sha"
    assert command[command.index("--label") + 1] == "org.opencontainers.image.revision=$release_sha"
    assert command[command.index("--build-arg") + 1] == "COMMIT_SHA=$release_sha"


def test_the_installation_section_opens_with_the_hosted_self_serve_path():
    readme = _read("README.md")
    installation = _section(readme, "## Installation")
    subsections = [line for line in installation.splitlines() if line.startswith("### ")]
    assert subsections[0] == "### Hosted connector (the self-serve path)"
    rows = [line for line in installation.splitlines() if line.startswith("| [")]
    assert rows[0].startswith(
        "| [Hosted connector](#hosted-connector-the-self-serve-path) | the self-serve path |"
    )
    hosted = _section(readme, "### Hosted connector (the self-serve path)")
    assert HOSTED_URL in hosted and "OAuth" in hosted
    claude_code = _section(readme, "#### Claude Code")
    assert f"```bash\n{CLAUDE_CODE_HOSTED}\n```" in claude_code
    assert "run `/mcp` inside Claude Code and authenticate" in _collapse(claude_code)
    desktop = _collapse(_section(readme, "#### Claude Desktop"))
    assert f"Add `{HOSTED_URL}` as a custom connector and sign in" in desktop
    cursor = _section(readme, "#### Cursor")
    assert "`~/.cursor/mcp.json`" in cursor and f"```json\n{CURSOR_JSON}\n```" in cursor
    assert "sign in" in cursor


def test_the_old_access_line_is_replaced():
    first_part = _read("README.md").split("\n## ", 1)[0]
    assert "Access to the API is arranged with Orinyx." not in _collapse(_read("README.md"))
    assert README_ACCESS_LINE in _collapse(first_part)


@pytest.mark.parametrize(
    ("rel", "heading"),
    [
        ("README.md", "### Local stdio (from source)"),
        ("README.md", "#### Claude Code (stdio)"),
        ("README.md", "#### Claude Desktop (stdio)"),
        ("README.md", "## CLI in CI"),
        ("docs/QUICKSTART.md", "## Install"),
        ("docs/QUICKSTART.md", "### Claude Code"),
        ("docs/QUICKSTART.md", "### Claude Desktop"),
        ("docs/QUICKSTART.md", "### Check the connection"),
        ("docs/QUICKSTART.md", "## Check from the shell"),
        ("docs/QUICKSTART.md", "## CI recipe"),
        ("docs/QUICKSTART.md", "## Observe a test run"),
    ],
)
def test_every_stdio_cli_and_ci_path_says_its_key_is_issued_by_orinyx(rel, heading):
    body = _collapse(_section(_read(rel), heading))
    assert re.search(r"issued (?:to you )?by Orinyx", body), (rel, heading)


@pytest.mark.parametrize("rel", ["README.md", "docs/QUICKSTART.md"])
def test_every_section_showing_the_key_warns_never_to_commit_a_config(rel):
    shown, missing = _unwarned_key_sections(_read(rel))
    expected = {
        "README.md": {
            "#### Claude Code",
            "### Local stdio (from source)",
            "#### Claude Code (stdio)",
            "#### Claude Desktop (stdio)",
            "## CLI in CI",
        },
        "docs/QUICKSTART.md": {"### Claude Code", "### Claude Desktop", "## CI recipe"},
    }[rel]
    assert expected <= shown  # the check found the sections it must guard
    assert not missing


@pytest.mark.parametrize("rel", ["README.md", "SECURITY.md"])
def test_the_official_package_line_is_stated_once(rel):
    text = _collapse(_read(rel))
    assert text.count(PACKAGE_LINE) == 1
    where = _section(_read(rel), "## Installation" if rel == "README.md" else "## Official package")
    assert PACKAGE_LINE in _collapse(where)


@pytest.mark.parametrize("rel", [rel for rel in CHANGED if rel != "README.md"])
def test_other_docs_link_to_the_canonical_install_instructions(rel):
    hits = [line for line in _read(rel).splitlines() if PYPI_INSTALL.search(line)]
    assert not hits


def test_pypi_stdio_cli_and_existing_key_instructions():
    readme = _read("README.md")
    install = _section(readme, "### Install from PyPI")
    for command in (
        "pip install orinyx-mcp",
        "orinyx-mcp --version",
        "orinyx --help",
        "orinyx-mcp stdio",
        "uvx orinyx-mcp stdio",
        "uvx --from orinyx-mcp orinyx --help",
        "orinyx verify --file claims.json",
    ):
        assert command in install
    assert "Once the first PyPI release is published" not in install
    assert "Before the first PyPI upload" not in install
    assert "HTTP server, not stdio" in _collapse(install)
    keys = _collapse(_section(readme, "### Get an API key"))
    assert "Not available yet: self-serve API keys for beta developers." in keys
    assert "API access with your own key is a paid product and is not open yet." in keys
    assert "We are looking for beta testers for it" in keys
    assert "[orinyx.io/developers](https://orinyx.io/developers) to hear when it opens" in keys
    assert "an account for browser sign-in, not an API key" in keys
    assert "coming soon" not in keys.lower()
    assert "use the hosted connector or [CLI login](#cli-login)" in keys
    assert "already have an `ork_live_` key issued by Orinyx" in keys
    assert "`ORINYX_API_KEY` in the client process or CI secret store" in keys
    assert "Set `ORINYX_API_URL` if the key is for an API other than the hosted default" in keys
    for rel, availability in (
        ("README.md", README_ACCESS_LINE),
        (
            "docs/QUICKSTART.md",
            "Self-serve keys and CLI or CI verification paths that require a new key "
            "are not available yet.",
        ),
        (
            "docs/TROUBLESHOOTING.md",
            "[Self-serve keys](../README.md#get-an-api-key) and CI verification for users "
            "who need a key are not available yet.",
        ),
    ):
        text = _collapse(_read(rel))
        assert availability in text, rel
        assert "/v1/auth/api-keys/self" not in text, rel


def test_the_from_source_install_stays():
    assert "pip install -e ." in _section(_read("README.md"), "### Local stdio (from source)")
    assert "pip install -e ." in _section(_read("docs/QUICKSTART.md"), "## Install")


@pytest.mark.parametrize("rel", _doc_files())
def test_every_developer_page_link_is_the_plural_form(rel):
    text = _read(rel)
    assert not SINGULAR_DEVELOPER.search(text)
    for target in re.findall(r"\]\(([^)\s]*orinyx\.io/developer[^)\s]*)\)", text):
        assert target == DEVELOPERS_URL, target


def test_the_readme_links_the_developer_page():
    assert f"[orinyx.io/developers]({DEVELOPERS_URL})" in _read("README.md")


@pytest.mark.parametrize("rel", CHANGED)
def test_no_changed_file_shows_a_key_shaped_value(rel):
    assert not KEY_SHAPED.search(_read(rel))


def test_cli_login_docs_explain_secure_storage_scope_and_release_dependency():
    readme = _read("README.md")
    login = _section(readme, "### CLI login")
    assert CLI_LOGIN.search(login)
    for requirement in (
        "New in 0.1.5",
        "Keychain",
        "Secret Service",
        "never exam scopes",
        "ORINYX_API_KEY",
        "always wins",
        "no-browser",
        "same device",
    ):
        assert requirement in login


def test_troubleshooting_exists_and_is_linked_from_installation():
    installation = _section(_read("README.md"), "## Installation")
    assert "blob/main/docs/TROUBLESHOOTING.md)" in installation
    lines = _read("docs/TROUBLESHOOTING.md").splitlines()
    assert "| Symptom | Cause | Fix |" in lines
    body = [line for line in lines if line.startswith("| ") and line != "| Symptom | Cause | Fix |"]
    # Every symptom row of the troubleshooting table, in order.
    for row, symptom in zip(
        body,
        (
            "`Set ORINYX_API_URL and ORINYX_API_KEY in the environment.`",
            "`Set MCP_PUBLIC_URL and ORINYX_API_URL`",
            "`ORINYX_API_URL must use https (plain http only for localhost).`",
            "401 `Invalid or revoked API key.`",
            "403 `... does not cover this surface`",
            "429 `quota_exceeded`",
            "429 `arena_quota_exceeded`",
            "The hosted sign-in loops or is refused",
            "asks for a client ID or client secret",
            "ENOENT",
            "A run is refused before sending",
            "Exit code 3 in CI",
            "Exit code 4 from the GitHub Action",
        ),
        strict=True,
    ):
        assert symptom in row.split(" | ")[0], (symptom, row)
    unauthorized = body[3]
    assert "Check the API origin and contact the operator who issued the key" in unauthorized
    assert "self-serve API" not in unauthorized
    assert "`python -m orinyx_mcp`" in body[1]


def test_troubleshooting_never_repairs_a_uvx_or_pipx_launch():
    # The from-source ENOENT fix must still name the installed executable explicitly.
    text = _read("docs/TROUBLESHOOTING.md")
    assert not re.search(r"\b(?:uvx|pipx)\b", text, re.I)
    enoent = [line for line in text.splitlines() if line.startswith("| ") and "ENOENT" in line]
    assert len(enoent) == 1
    assert "which " not in enoent[0]
    assert '/.venv/bin/orinyx-mcp` with `"args": ["stdio"]`' in enoent[0].split(" | ")[2]


def test_supported_environments_is_linked_and_states_facts_only():
    readme = _read("README.md")
    assert "(#supported-environments)" in _section(readme, "## Installation")
    section = _section(readme, "### Supported environments")
    for row in (
        "| Python 3.11, 3.12, 3.13 and 3.14 | tested in CI on Linux |",
        "| macOS | clean install tested in CI on Python 3.12; used in development |",
        "| Windows | untested |",
        "| Transports | stdio (local) and Streamable HTTP (hosted) |",
    ):
        assert row in section, row
    assert "`https://orinyx-mcp.fly.dev/health`" in section
    assert not SUPPORT_POLICY.search(section), SUPPORT_POLICY.search(section)


def test_the_ci_python_versions_match_the_supported_environments_row():
    workflow = _read(".github/workflows/ci.yml")
    assert 'python-version: ["3.11", "3.12", "3.13", "3.14"]' in workflow
    assert "    name: install (macOS, Python 3.12)\n    runs-on: macos-latest\n" in workflow


FIRST_RUN = ROOT / "examples" / "first-run"
FIRST_RUN_ORDERS = ["clean", "planted", "abstain", "known-limit"]


@pytest.mark.parametrize("name", FIRST_RUN_ORDERS)
def test_each_first_run_order_passes_the_identifier_screen(name):
    from orinyx_mcp.screen import screen_orders

    orders = (FIRST_RUN / f"{name}.txt").read_text(encoding="utf-8").splitlines()
    assert orders and screen_orders(orders) is None


@pytest.mark.parametrize("name", [*FIRST_RUN_ORDERS, "claims"])
def test_each_expected_output_names_its_capture_date_and_versions(name):
    text = (FIRST_RUN / "expected" / f"{name}.txt").read_text(encoding="utf-8")
    head = text.split("\n\n", 1)[0]
    assert "Captured 2026-" in head
    assert "Orinyx API 0.4.0" in head and "kg-2026.11.6" in head
    assert "orinyx-mcp 0.1.5" in head
    assert "Verdict fields" in text and "| Part | Verdict | Severity |" in text
    assert not re.search(r"Run id: [0-9a-f]{8}-", text)


def test_the_first_run_claims_file_has_the_documented_claim_shape():
    from orinyx_mcp.cli import _load_claims

    claims, _ = _load_claims(FIRST_RUN / "claims.json")
    assert claims
    for claim in claims:
        assert set(claim) == {"rawText", "drug", "claimType", "structuredValue"}
        assert claim["claimType"] in {"dose_range", "route", "frequency"}
        assert isinstance(claim["structuredValue"], dict)


def test_the_first_run_reference_names_the_abstain_and_known_limit():
    text = (FIRST_RUN / "README.md").read_text(encoding="utf-8")
    assert "### The abstain" in text and "### The known limit" in text
    assert "RELEASE_NOTES_2026-11-02.md#known-limits" in text
    assert "not evidence of accuracy" in text


def test_the_cli_docs_name_login_as_a_cli_credential():
    readme = _read("README.md")
    assert "hosted connector OAuth is not a CLI credential" not in readme
    assert "`ORINYX_API_KEY` only. Today the CLI" not in readme
    assert "The CLI uses a saved [CLI login](#cli-login) or `ORINYX_API_KEY`" in readme
    quickstart = _read("docs/QUICKSTART.md")
    assert "hosted connector OAuth is not a CLI credential" not in quickstart
    assert "CI has no browser or keychain for `orinyx login`" in quickstart
