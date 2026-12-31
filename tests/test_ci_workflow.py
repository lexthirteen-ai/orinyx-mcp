"""The CI workflow and the Dependabot file keep the properties the ruleset on main relies on.

Text checks only, with no YAML library, in the way `scripts/lint_release_workflow.py` reads the
release workflow: two-space indents, one key per line.

- Every action, in `ci.yml` and in the repository's own `action.yml`, is named by a full
  40-hex commit SHA followed by a `# <tag>` comment. A tag, a branch or a short SHA fails. An
  action in this checkout (`uses: ./`) has no version to pin.
- Every checkout step sets `persist-credentials: false`, so no later step can read the token.
- The checks keep their names. The ruleset requires them by name, so a renamed job would leave
  a pull request waiting on a check that never reports.
- The install checks cover Python 3.11 to 3.14 on Linux and Python 3.12 on macOS, with the same
  steps, and none of them may fail quietly.
- Dependabot looks at pip and GitHub Actions once a week, holds at most five open pull requests
  for each, leaves the file generated from the lock alone, and nothing in the repository merges
  a pull request by itself.
"""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "release_lint", ROOT / "scripts/lint_release_workflow.py"
)
lint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lint)

CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
ACTION = (ROOT / "action.yml").read_text(encoding="utf-8")
DEPENDABOT = (ROOT / ".github/dependabot.yml").read_text(encoding="utf-8")
JOBS = lint.jobs(CI.splitlines())
STEP = re.compile(r"^      - ")


def unpinned(text: str) -> list[str]:
    """Every `uses:` line that does not name a full commit SHA with a tag comment."""
    found = []
    for line in text.splitlines():
        match = lint.USES.match(line)
        if not match or match.group(1).startswith("./"):
            continue
        if not lint.PINNED.fullmatch(match.group(1)) or not lint.TAG_COMMENT.match(match.group(2)):
            found.append(line.strip())
    return found


def steps(job: list[str]) -> list[list[str]]:
    """The lines of each step of a job, in order."""
    out: list[list[str]] = []
    in_steps = False
    for line in job:
        if line.rstrip() == "    steps:":
            in_steps = True
        elif in_steps and STEP.match(line):
            out.append([line])
        elif in_steps and out and line.strip() and not line.lstrip().startswith("#"):
            out[-1].append(line)
    return out


def checkouts_that_keep_credentials(text: str) -> list[str]:
    kept = []
    for name, job in lint.jobs(text.splitlines()).items():
        for step in steps(job):
            if not any("uses: actions/checkout@" in line for line in step):
                continue
            if "          persist-credentials: false" not in step:
                kept.append(name)
    return kept


# --- the two checks themselves, on made-up text ---------------------------------------------

SHA = "a" * 40


@pytest.mark.parametrize(
    "line",
    [
        "      - uses: actions/checkout@v4",
        "      - uses: actions/checkout@main",
        "      - uses: actions/checkout@11d5960 # v4.4.0",
        f"      - uses: actions/checkout@{SHA}",  # no tag comment
        f"        uses: owner/action@{SHA.upper()} # v1",
    ],
)
def test_a_tag_a_branch_a_short_sha_or_a_missing_comment_is_named(line):
    assert unpinned(line) == [line.strip()]


def test_a_full_sha_with_its_tag_and_a_local_action_pass():
    assert unpinned(f"      - uses: actions/checkout@{SHA} # v4.4.0\n        uses: ./\n") == []


def test_a_checkout_without_the_setting_is_named_by_its_job():
    workflow = (
        "jobs:\n"
        "  kept:\n"
        "    steps:\n"
        f"      - uses: actions/checkout@{SHA} # v4\n"
        "\n"
        "      - name: Another step\n"
        "        with:\n"
        "          persist-credentials: false\n"
        "  dropped:\n"
        "    steps:\n"
        f"      - uses: actions/checkout@{SHA} # v4\n"
        "        with:\n"
        "          persist-credentials: false\n"
        "  explicit:\n"
        "    steps:\n"
        f"      - uses: actions/checkout@{SHA} # v4\n"
        "        with:\n"
        "          persist-credentials: true\n"
    )
    assert checkouts_that_keep_credentials(workflow) == ["kept", "explicit"]


# --- ci.yml and action.yml ------------------------------------------------------------------


def test_every_action_in_ci_and_in_the_action_file_is_pinned_to_a_full_commit_sha():
    assert unpinned(CI) == []
    assert unpinned(ACTION) == []
    assert sum(1 for line in CI.splitlines() if lint.USES.match(line)) >= 8  # the lines were read


def test_no_checkout_step_keeps_credentials():
    assert CI.count("uses: actions/checkout@") == 4
    assert checkouts_that_keep_credentials(CI) == []


def test_the_token_is_read_only_and_no_secret_is_read():
    assert "\npermissions:\n  contents: read\n" in CI
    assert CI.count("permissions:") == 1
    assert "secrets." not in CI
    assert "pull_request_target" not in CI


def test_the_checks_keep_the_names_the_ruleset_requires():
    assert set(JOBS) == {"check", "install", "install-macos", "action"}
    names = {job: next(line for line in JOBS[job] if line.startswith("    name: ")) for job in JOBS}
    assert names == {
        "check": "    name: check",
        "install": "    name: install (Python ${{ matrix.python-version }})",
        "install-macos": "    name: install (macOS, Python 3.12)",
        "action": "    name: action (stub API)",
    }


def test_the_install_checks_cover_linux_on_four_versions_and_macos_on_one():
    linux, macos = JOBS["install"], JOBS["install-macos"]
    assert "    runs-on: ubuntu-latest" in linux
    assert '        python-version: ["3.11", "3.12", "3.13", "3.14"]' in linux
    assert "    runs-on: macos-latest" in macos
    assert "matrix" not in "\n".join(macos)
    same_steps = [
        [line.replace("${{ matrix.python-version }}", '"3.12"') for line in step]
        for step in steps(linux)
    ]
    assert steps(macos) == same_steps
    assert [step[0].strip() for step in steps(macos)[2:]] == [
        "- name: pip install . into a clean venv",
        "- name: orinyx --help",
        "- name: import check",
    ]


@pytest.mark.parametrize("job", ["check", "install", "install-macos"])
def test_a_required_check_cannot_fail_quietly(job):
    text = "\n".join(JOBS[job])
    assert "continue-on-error" not in text
    assert "    if:" not in text and "        if:" not in text


# --- dependabot.yml -------------------------------------------------------------------------


def updates(text: str) -> list[dict[str, str]]:
    """Each entry under `updates:`, as its `key: value` lines (a nested key keeps its name)."""
    entries: list[dict[str, str]] = []
    for line in text.splitlines():
        if line.lstrip().startswith("#") or not line.strip():
            continue
        if line.startswith("  - "):
            entries.append({})
            line = "    " + line[4:]
        pair = re.match(r'^\s+([a-z-]+):\s*"?([^"#]*?)"?\s*$', line)
        if entries and pair and pair.group(2):
            entries[-1][pair.group(1)] = pair.group(2)
    return entries


def test_dependabot_reads_pip_and_github_actions_weekly_with_five_open_pull_requests_each():
    assert "\nversion: 2\nupdates:\n" in DEPENDABOT
    assert updates(DEPENDABOT) == [
        {
            "package-ecosystem": "github-actions",
            "directory": "/",
            "interval": "weekly",
            "open-pull-requests-limit": "5",
        },
        {
            "package-ecosystem": "pip",
            "directory": "/",
            "interval": "weekly",
            "open-pull-requests-limit": "5",
        },
    ]


def test_the_entry_reader_sees_a_changed_value():
    changed = DEPENDABOT.replace('interval: "weekly"', 'interval: "daily"', 1)
    assert updates(changed)[0]["interval"] == "daily"
    assert len(updates(DEPENDABOT + '  - package-ecosystem: "docker"\n')) == 3


def excluded_paths(text: str, ecosystem: str) -> list[str]:
    """The `exclude-paths` list of one entry under `updates:`."""
    entry = text.split(f'  - package-ecosystem: "{ecosystem}"\n', 1)[1].split("\n  - ", 1)[0]
    block = re.search(r"^    exclude-paths:\n((?:      - .*\n?)+)", entry, re.M)
    return re.findall(r'^      - "([^"]+)"$', block.group(1), re.M) if block else []


def test_dependabot_leaves_the_file_generated_from_the_lock_alone():
    """Dependabot's pip reader takes the `.txt` and `.in` requirements files in its directory and
    in the directories directly under it. It does not read `requirements.lock`, so a pin it raised
    in a file generated from the lock would no longer match the lock, and
    `tests/test_action.py::test_the_hashed_requirements_are_the_locked_versions` would fail on
    every such pull request."""
    read = sorted(
        path.relative_to(ROOT).as_posix()
        for pattern in ("*.txt", "*.in", "*/*.txt", "*/*.in")
        for path in ROOT.glob(pattern)
        if "requirements" in path.name and not path.relative_to(ROOT).parts[0].startswith(".")
    )
    assert read == ["action/requirements.txt"]
    assert "requirements.lock" in (ROOT / read[0]).read_text(encoding="utf-8").split("\n\n")[0]
    assert excluded_paths(DEPENDABOT, "pip") == read
    assert excluded_paths(DEPENDABOT, "github-actions") == []


def test_the_exclusion_reader_sees_a_list_and_its_absence():
    with_two = DEPENDABOT.replace(
        '      - "action/requirements.txt"\n',
        '      - "action/requirements.txt"\n      - "docs/**"\n',
    )
    assert excluded_paths(with_two, "pip") == ["action/requirements.txt", "docs/**"]
    without = re.sub(r"    exclude-paths:\n(?:      - .*\n)+", "", DEPENDABOT)
    assert excluded_paths(without, "pip") == []


def test_nothing_in_the_repository_merges_a_pull_request_by_itself():
    merging = re.compile(r"auto-?merge|gh\s+pr\s+(?:merge|review)|pulls/[^\s]*/merge", re.I)
    files = sorted((ROOT / ".github").rglob("*.yml")) + [ROOT / "action.yml"]
    assert ROOT / ".github/workflows/ci.yml" in files
    for path in files:
        code = "\n".join(
            line.split(" #")[0]
            for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        )
        assert not merging.search(code), path.name
