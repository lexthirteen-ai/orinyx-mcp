"""The GitHub Action: `action.yml`, its helper `action/run.py`, and the stub API it is tested
against (`scripts/stub_api.py`).

The check step's own shell text is taken from `action.yml` and run with bash, as a runner would,
against the stub on 127.0.0.1. Nothing is installed and nothing leaves the machine: the install
step is only read here, and the repository's CI runs the whole action. Synthetic data only."""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from orinyx_mcp import __version__

ROOT = Path(__file__).resolve().parents[1]
ACTION = (ROOT / "action.yml").read_text(encoding="utf-8")
REQUIREMENTS = (ROOT / "action" / "requirements.txt").read_text(encoding="utf-8")
# A synthetic key, assembled so no source line holds a key-shaped literal.
KEY = "ork_live_" + "ACTION" + "x9Qm" * 6
CLEAN = "warfarin 5 mg by mouth daily"
FLAGGED = "acetaminophen 1500 mg by mouth every 4 hours"
ABSTAINED = "pravastatin 40 mg by mouth daily"
UNREADABLE = "warfarin 5 mb by mouth daily"
QUOTA = "stub quota used up"
# Words that would read as a clearance. The summary and the action never use them.
CLEARANCE = re.compile(r"\b(?:safe|safely|safety|approved?|complian(?:t|ce)|certified)\b", re.I)


def _module(rel: str):
    spec = importlib.util.spec_from_file_location(Path(rel).stem + "_under_test", ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run = _module("action/run.py")
stub_api = _module("scripts/stub_api.py")


def _step(step_id: str) -> str:
    """One step of action.yml, as text."""
    return re.split(r"\n    (?=- |# )", ACTION.split(f"- id: {step_id}\n", 1)[1], maxsplit=1)[0]


def _script(step_id: str) -> str:
    """A step's `run: |` text, without its indentation."""
    block = _step(step_id).split("run: |\n", 1)[1]
    return "\n".join(line.removeprefix("        ") for line in block.splitlines()) + "\n"


# --- action.yml ----------------------------------------------------------------------------


def test_the_action_runs_the_code_of_the_commit_it_is_pinned_to():
    """Nothing of ours comes from PyPI: a workflow that pins a commit has pinned what gets the
    key. Everything else is installed by hash, wheels only."""
    script = _script("install")
    assert 'echo "$GITHUB_ACTION_PATH" > "$packages/orinyx.pth"' in script
    assert "--require-hashes --only-binary :all:" in script
    assert "orinyx-mcp" not in script and "orinyx-mcp" not in REQUIREMENTS


def test_the_hashed_requirements_are_the_locked_versions():
    def pins(text):
        found = re.findall(r"^([A-Za-z0-9._-]+)==([^\s;]+)", text, re.M)
        return {re.sub(r"[-_.]+", "-", name).lower(): version for name, version in found}

    hashed, locked = pins(REQUIREMENTS), pins((ROOT / "requirements.lock").read_text())
    assert locked.items() <= hashed.items()
    entries = re.split(r"\n(?=[a-z0-9])", REQUIREMENTS.split("\n\n", 1)[1].strip())
    assert len(entries) == len(hashed)
    assert all("--hash=sha256:" in entry for entry in entries)


def test_the_documented_tag_is_this_version():
    for name in ("README.md", "docs/QUICKSTART.md"):
        used = re.findall(r"uses: lexthirteen-ai/orinyx-mcp@(\S+)", (ROOT / name).read_text())
        assert used and set(used) == {f"v{__version__}"}, name


def test_every_action_it_uses_is_pinned_to_a_commit():
    uses = re.findall(r"uses: (.*)", ACTION)
    assert len(uses) == 2
    for line in uses:
        assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40} # v\d+", line), line


def test_no_script_holds_an_expression():
    """An input spliced into a script would run as shell. Values arrive through `env:`."""
    assert ACTION.count("run: |") == 2
    for step_id in ("install", "check"):
        assert "${{" not in _script(step_id)


def test_only_the_check_step_receives_the_key():
    assert ACTION.count("inputs.api-key") == 1
    assert "inputs.api-key" in _step("check")
    assert "KEY" not in _step("install")


def test_every_python_command_is_isolated():
    """A file in the caller's checkout must not shadow a module."""
    commands = re.findall(r'(?:python|ORINYX_PYTHON)" (\S+)', ACTION)
    assert commands == ["-I"] * 4


def test_the_action_text_never_reads_as_a_clearance():
    assert not CLEARANCE.search(ACTION)


# --- the check step, run as a runner would --------------------------------------------------


@pytest.fixture
def api(tmp_path):
    """(address, request log) of a running stub."""
    log = tmp_path / "requests.txt"
    log.touch()
    server = stub_api.serve(log)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", log
    server.shutdown()
    server.server_close()


class Step:
    """What one run of the check step left behind."""

    def __init__(self, done, runner, work):
        self.code = done.returncode
        self.log = done.stdout + done.stderr
        self.summary = (runner / "summary.md").read_text(encoding="utf-8")
        lines = (runner / "output.txt").read_text(encoding="utf-8").splitlines()
        self.outputs = dict(line.split("=", 1) for line in lines)
        self.files = {p.name: p.read_text(encoding="utf-8") for p in work.glob("orinyx-*")}


@pytest.fixture(scope="module")
def action_python(tmp_path_factory):
    """A Python set up the way the install step does it: the Action's folder comes from a .pth
    file, so the check step finds its modules however this package itself was installed."""
    root = tmp_path_factory.mktemp("action-python")
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", root], check=True)
    python = root / "bin" / "python"

    def ask(exe, code):
        command = [exe, "-I", "-c", f"import sys, sysconfig; {code}"]
        return subprocess.check_output(command, text=True)

    packages = ask(python, "print(sysconfig.get_path('purelib'))").strip()
    # This Python's own search path stands in for the dependencies the install step adds.
    installed = ask(sys.executable, "print(*sys.path, sep='\\n')")
    Path(packages, "orinyx.pth").write_text(f"{ROOT}\n{installed}")
    return python


@pytest.fixture
def step(tmp_path, api, action_python):
    """Run the check step in a fresh checkout directory with the given inputs."""
    checkout, runner, work = (tmp_path / name for name in ("checkout", "runner", "work"))
    for path in (checkout, runner, work / "venv" / "bin"):
        path.mkdir(parents=True)
    python = work / "venv" / "bin" / "python"
    python.write_text(f'#!/bin/sh\nexec "{action_python}" "$@"\n')
    python.chmod(0o755)

    def go(path, key=KEY, **inputs):
        for name in ("summary.md", "output.txt"):
            (runner / name).write_text("")
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "GITHUB_ACTION_PATH": str(ROOT),
            "GITHUB_WORKSPACE": str(checkout),
            "RUNNER_TEMP": str(runner),
            "GITHUB_STEP_SUMMARY": str(runner / "summary.md"),
            "GITHUB_OUTPUT": str(runner / "output.txt"),
            "ORINYX_ACTION_WORK": str(work),
            "ORINYX_ACTION_COMMAND": "observe",
            "ORINYX_ACTION_PATH": path,
            "ORINYX_ACTION_API_KEY": key,
            "ORINYX_ACTION_API_URL": api[0],
            "ORINYX_ACTION_CHECK_INTERACTIONS": "false",
            **{f"ORINYX_ACTION_{name}": value for name, value in inputs.items()},
        }
        done = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _script("check")],
            cwd=checkout,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        result = Step(done, runner, work)
        everything = [result.log, result.summary, *result.outputs.values(), *result.files.values()]
        # Escaped for Markdown, a key still shows on the page and GitHub's masking misses it.
        shown = [text.replace("\\", "") for text in everything]
        assert not any(KEY in text for text in shown), "the key was written somewhere"
        assert not CLEARANCE.search(result.summary), result.summary
        assert result.outputs["exit-code"] == str(result.code)
        assert result.files["orinyx-summary.md"] == result.summary
        return result

    go.checkout, go.runner = checkout, runner
    return go


def _orders(path: Path, *records) -> None:
    path.write_text("".join(json.dumps({"orders": orders}) + "\n" for orders in records))


@pytest.mark.parametrize(
    ("order", "code", "word"),
    [
        (CLEAN, 0, "clean"),
        (QUOTA, 1, "error"),
        (FLAGGED, 2, "flagged"),
        (UNREADABLE, 2, "flagged"),
        (ABSTAINED, 3, "not verified"),
    ],
)
def test_the_step_exits_with_the_commands_code(step, order, code, word):
    (step.checkout / "turn.txt").write_text(order + "\n")
    result = step("turn.txt")
    assert result.code == code
    assert f"**Exit code {code}: {word}." in result.summary
    assert ("::error title=Orinyx::" in result.log) == (code != 0)


def test_a_used_up_quota_says_why_in_the_log(step):
    (step.checkout / "turn.txt").write_text(QUOTA + "\n")
    assert "the monthly quota is used up" in step("turn.txt").log


def test_the_summary_of_a_mixed_run(step):
    """The whole summary, exactly: counts, denominators, run ids, skipped records, the
    unreadable row first, then the flagged row with its citation link."""
    trace = step.checkout / "trace.jsonl"
    _orders(trace, [CLEAN], [FLAGGED, ABSTAINED], [UNREADABLE])
    trace.write_text(trace.read_text() + json.dumps({"note": "no orders"}) + "\n")
    result = step("trace.jsonl", TOOL="my-agent", TOOL_VERSION="0123abc")
    assert result.code == 2
    ids = [r["runId"] for r in json.loads(result.files["orinyx-report.json"])["runs"]]
    assert result.summary == (
        "## Orinyx medication claim check\n\n"
        "**Exit code 2: flagged. At least one claim contradicts the label text it cites, or an "
        "order cannot be read as written.**\n\n"
        "| Record | Run id | Claims checked | Contradicted | Unreadable | Supported | Abstained |\n"
        "|---|---|---|---|---|---|---|\n"
        f"| trace.jsonl\\#0 | {ids[0]} | 1 | 0 | 0 | 1 | 0 |\n"
        f"| trace.jsonl\\#1 | {ids[1]} | 3 | 1 | 0 | 1 | 1 |\n"
        f"| trace.jsonl\\#2 | {ids[2]} | 1 | 0 | 1 | 0 | 0 |\n"
        "| **Total** | 3 runs | **5** | **1** | **1** | **2** | **1** |\n\n"
        "**Skipped, not checked:** 1 record with no orders under the field "
        "(trace.jsonl\\#3).\n\n"
        "### Flagged rows\n\n"
        "| Record | Claim | Part | Result | Severity | Why | Citation |\n"
        "|---|---|---|---|---|---|---|\n"
        "| trace.jsonl\\#2 | warfarin 5 mb by mouth daily | dose | UNREADABLE - do not act on it "
        "| - | 'mb' is not a recognised dose unit | - |\n"
        "| trace.jsonl\\#1 | acetaminophen 1500 mg by mouth every 4 hours | dose | FLAGGED "
        "| MODERATE | Stub answer\\: 9000 mg a day exceeds the stated maximum of 4000 mg in 24 "
        "hours. | [FDA OTC Monograph, M013.50\\(d\\)\\(2\\), id M013.50\\(d\\)\\(2\\)\\@v1]"
        "(<https://www.accessdata.fda.gov/drugsatfda_docs/omuf/monographs/"
        "OTC%20Monograph_M013-Internal%20Analgesic.pdf>) |\n\n"
        "Abstained means unchecked: Orinyx could not settle that claim.\n\n"
        "Not for clinical use. Synthetic test data only. Orinyx flags; the clinician decides.\n"
    )


def test_verify_checks_a_claims_file(step, api):
    claims = [{"rawText": FLAGGED, "drug": "acetaminophen", "claimType": "dose_range"}]
    (step.checkout / "claims.json").write_text(json.dumps(claims))
    result = step("claims.json", COMMAND="verify")
    assert result.code == 2
    assert "| claims.json | " in result.summary and "| FLAGGED | MODERATE |" in result.summary
    assert "POST /v1/verifications\n" in api[1].read_text()


@pytest.mark.parametrize("command", ["observe", "verify"])
def test_an_identifier_stops_the_step_before_anything_is_sent(step, api, command):
    text = "warfarin 5 mg by mouth daily, call 555-123-4567"
    if command == "observe":
        _orders(step.checkout / "in.json", [text])
    else:
        (step.checkout / "in.json").write_text(json.dumps([{"rawText": text, "drug": "warfarin"}]))
    result = step("in.json", COMMAND=command)
    assert result.code == 1
    assert api[1].read_text() == "", "a request was made"
    assert "looks like it holds a patient identifier (phone)" in result.log
    assert "555-123-4567" not in result.log + result.summary
    assert result.outputs["report"] == ""


def test_an_empty_key_fails_and_explains_forks(step, api):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    result = step("turn.txt", key="")
    assert result.code == 1 and api[1].read_text() == ""
    assert "GitHub does not pass secrets to a pull request from a fork." in result.summary
    assert "GitHub does not pass secrets to a pull request from a fork." in result.log


def test_a_partial_run_keeps_its_report_and_says_so(step):
    _orders(step.checkout / "trace.jsonl", [FLAGGED], [QUOTA])
    result = step("trace.jsonl")
    assert result.code == 1
    assert (
        "The rows below are what the API returned. They do not count as a pass." in result.summary
    )
    assert "| FLAGGED | MODERATE |" in result.summary
    assert len(json.loads(result.files["orinyx-report.json"])["runs"]) == 1


def test_paths_with_spaces_dashes_and_several_lines(step):
    (step.checkout / "my out").mkdir()
    (step.checkout / "my out" / "a.txt").write_text(CLEAN + "\n")
    (step.checkout / "--tool.txt").write_text(CLEAN + "\n")
    result = step("my out\n--tool.txt\n", TOOL="--json", TOOL_VERSION="$(touch owned)")
    assert result.code == 0, result.log
    assert "| **Total** | 2 runs |" in result.summary
    assert not (step.checkout / "owned").exists()


def test_a_dotted_field_reaches_the_command(step):
    (step.checkout / "t.json").write_text(json.dumps({"output": {"orders": [CLEAN]}}))
    assert step("t.json", FIELD="output.orders").code == 0
    assert step("t.json").code == 1  # nothing under `orders`: never a pass


@pytest.mark.parametrize(
    ("path", "inputs", "words"),
    [
        ("", {}, "The path input is empty."),
        ("a.txt", {"COMMAND": "delete"}, "takes observe or verify"),
        ("a.txt", {"CHECK_INTERACTIONS": "yes"}, "takes true or false"),
        ("a.json\nb.json", {"COMMAND": "verify"}, "takes one claims file"),
        ("a.json", {"COMMAND": "verify", "FIELD": "x"}, "applies to command: observe only"),
    ],
)
def test_a_wrong_input_is_an_error_and_sends_nothing(step, api, path, inputs, words):
    result = step(path, **inputs)
    assert result.code == 1 and words in result.log and words in result.summary
    assert api[1].read_text() == ""


@pytest.mark.parametrize("command", ["observe", "verify"])
def test_a_key_in_another_input_stops_the_step(step, api, command):
    name = f"{KEY}.json"
    _orders(step.checkout / name, [CLEAN])
    result = step(name, COMMAND=command)
    assert result.code == 1 and run.KEY_IN_INPUT in result.summary
    assert api[1].read_text() == "", "a request was made"


def test_a_key_in_the_address_stops_the_step(step, api):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    result = step("turn.txt", API_URL=f"{api[0]}/?k={KEY}")
    assert result.code == 1 and run.KEY_IN_INPUT in result.summary
    assert api[1].read_text() == "", "a request was made"


def test_a_key_in_a_file_name_inside_a_folder_is_not_shown(step):
    (step.checkout / "out").mkdir()
    (step.checkout / "out" / "a.txt").write_text(CLEAN + "\n")
    (step.checkout / "out" / f"{KEY}.md").write_text("x")
    result = step("out")
    assert result.code == 1 and run.KEY_IN_REPORT in result.summary
    assert result.outputs["report"] == "" and "orinyx-report.json" not in result.files


@pytest.mark.parametrize("path", ["out", "out/turn.txt", "linked", "linked/config.txt"])
def test_a_symbolic_link_is_refused_before_anything_is_sent(step, api, path):
    """A pull request can add a link to a file that holds a credential."""
    (step.checkout / ".git").mkdir()
    (step.checkout / ".git" / "config.txt").write_text(CLEAN + "\n")
    (step.checkout / "out").mkdir()
    (step.checkout / "out" / "turn.txt").symlink_to("../.git/config.txt")
    (step.checkout / "linked").symlink_to(".git")
    result = step(path)
    assert result.code == 1 and "symbolic link" in result.summary
    assert api[1].read_text() == "", "a request was made"


def test_a_path_stays_in_the_workspace_or_the_runners_temporary_folder(step, api):
    for folder in (step.checkout.parent, step.runner):
        (folder / "turn.txt").write_text(CLEAN + "\n")
    for path in ("../turn.txt", str(step.checkout.parent / "turn.txt")):
        result = step(path)
        assert result.code == 1 and "path 1" in result.summary
        assert api[1].read_text() == "", "a request was made"
    assert step(str(step.runner / "turn.txt")).code == 0


def test_a_path_that_is_not_a_file_or_a_folder_is_refused(step, api):
    os.mkfifo(step.checkout / "pipe.txt")
    result = step("pipe.txt")
    assert result.code == 1 and "path 1: is not a regular file. Nothing was sent." in result.summary
    assert api[1].read_text() == "", "a request was made"


def test_a_workspace_that_is_itself_reached_through_a_link_works(tmp_path, monkeypatch):
    (tmp_path / "real" / "out").mkdir(parents=True)
    (tmp_path / "real" / "out" / "a.txt").write_text(CLEAN)
    (tmp_path / "link").symlink_to("real")
    monkeypatch.chdir(tmp_path / "link")
    env = {"GITHUB_WORKSPACE": str(tmp_path / "link")}
    for path in ("out", str(tmp_path / "link" / "out"), "out/../out/a.txt"):
        assert run.not_read([path], env) == []


@pytest.mark.parametrize("method", ["iterdir", "is_dir"])  # is_dir: listed, but not entered
def test_a_folder_that_cannot_be_read_is_an_error_with_a_reason(monkeypatch, tmp_path, method):
    (tmp_path / "a.txt").write_text(CLEAN)

    def refuse(self):
        raise PermissionError(13, "denied", str(self))

    monkeypatch.setattr(run.Path, method, refuse)
    with pytest.raises(run.ActionError, match="path 1: cannot be read. Nothing was sent."):
        run.not_read([str(tmp_path)], {"RUNNER_TEMP": str(tmp_path)})


def test_notes_left_out_are_not_said_to_be_in_the_report():
    uncited = [(f"r{n}", _api_run(verdict="supported")) for n in range(130)]
    assert "\n30 more notes not shown here.\n" in run.summary(0, uncited, [])


def test_what_a_folder_holds_but_the_command_does_not_read_is_named(step):
    out = step.checkout / "out"
    (out / "case1").mkdir(parents=True)
    (out / "case1" / "bad.txt").write_text(FLAGGED + "\n")
    (out / "bad.TXT").write_text(FLAGGED + "\n")
    (out / "ok.txt").write_text(CLEAN + "\n")
    result = step("out")
    assert result.code == 0
    assert (
        "**Not read:** 2 entries of the given folders (bad.TXT, case1). Only .txt, .jsonl and "
        ".json files directly in a folder are read." in result.summary
    )


def test_a_module_in_the_callers_checkout_is_not_imported(step):
    for name in ("json.py", "httpx.py", "orinyx_mcp.py"):
        (step.checkout / name).write_text("raise SystemExit('shadowed')\n")
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    assert step("turn.txt").code == 0


# --- the helper alone ----------------------------------------------------------------------

HOSTILE = (
    "x | y \\| `code` *bold* <img src=x onerror=alert(1)> [a](https://evil.example) "
    "![b](https://evil.example/p.png) https://evil.example www.evil.example\n::error::hi @someone"
)


def _api_run(**row):
    base = {"rawText": "a 1 mg", "drug": "a", "claimType": "route", "verdict": "contradicted"}
    return {"runId": "r", "verdicts": [{**base, **row}]}


def test_hostile_text_stays_text_in_the_summary():
    text = run.summary(2, [(HOSTILE, _api_run(rawText=HOSTILE, explanation=HOSTILE))], [HOSTILE])
    for row in (line for line in text.splitlines() if line.startswith("| ")):
        # Unescaped pipes only where the table puts them: 7 columns, 8 bars.
        assert len(re.findall(r"(?<!\\)(?:\\\\)*\|", row)) == 8, row
    bare = re.sub(r"\\.", "", text)  # what is left once every escape is taken out
    assert "<" not in bare and "[" not in bare and "`" not in bare
    assert "https:" not in bare and "www." not in bare and "@" not in bare
    assert "\n::error" not in text


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://example.org/",
        "https://e.example/>) [x](https://evil.example",
        "https://e.example/a b",
        "https://e.example/a|b",
        "https://dailymed.nlm.nih.gov@evil.example/x",
    ],
)
def test_only_a_plain_https_address_is_linked(url):
    cited = {"source": "s", "section": "t", "sourceId": "i", "citation": "c", "url": url}
    assert "](" not in re.sub(r"\\.", "", run.citation({"citation": cited}))


def test_a_flag_without_a_whole_citation_is_marked_incomplete():
    text = run.summary(2, [("a", _api_run(citation={"source": "openFDA"}))], [])
    assert "| INCOMPLETE - do not rely on this verdict |" in text


def test_counts_that_disagree_with_the_rows_are_named():
    aggregate = {"total": 9, "supported": 9, "contradicted": 0, "abstain": 0}
    text = run.summary(1, [("a", {**_api_run(), "aggregate": aggregate})], [])
    assert "a: NOT VERIFIED, the API's counts and rows disagree." in text


def test_an_unknown_verdict_counts_as_unchecked_and_is_named():
    text = run.summary(3, [("a", _api_run(verdict="new-word"))], [])
    assert "a: unknown verdict (new-word), counted as abstained." in text
    assert "| a | r | 1 | 0 | 0 | 0 | 1 |" in text and "Abstained means unchecked" in text


def test_a_supported_row_without_a_whole_citation_is_named():
    text = run.summary(0, [("a", _api_run(verdict="supported", citation=None))], [])
    assert "a: 1 supported row without a complete citation. INCOMPLETE - do not rely on" in text


def test_the_child_gets_the_key_and_no_other_orinyx_setting(monkeypatch):
    seen = {}

    def fake(command, *, env, timeout, **kwargs):
        seen.update(env=env, timeout=timeout)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(run.subprocess, "run", fake)
    job = {"PATH": "/bin", "ORINYX_API_URL": "https://other.example", "ORINYX_ACTION_PATH": "a"}
    run.run_cli([], job, KEY)
    assert seen["env"] == {"PATH": "/bin", "ORINYX_API_KEY": KEY}
    assert seen["timeout"] == run.TIME_LIMIT_SECONDS
    run.run_cli([], {**job, "ORINYX_ACTION_API_URL": "https://api.example"}, KEY)
    assert seen["env"]["ORINYX_API_URL"] == "https://api.example"


def test_a_check_that_runs_too_long_is_stopped_and_fails(monkeypatch, tmp_path):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("orinyx", 1)

    monkeypatch.setattr(run.subprocess, "run", slow)
    monkeypatch.chdir(tmp_path)
    env = {"ORINYX_ACTION_WORK": str(tmp_path), "ORINYX_ACTION_PATH": "a.txt"}
    env |= {"GITHUB_WORKSPACE": str(tmp_path), "ORINYX_ACTION_API_KEY": KEY}
    assert run.main(env) == 1
    assert "was stopped" in (tmp_path / "orinyx-summary.md").read_text()


def test_the_unread_context_note_is_shown():
    context = {"note": "Allergy wording was not read.", "fields": ["x"], "count": 1}
    text = run.summary(2, [("a", {**_api_run(), "contextNotEvaluated": context})], [])
    assert "a: PATIENT CONTEXT NOT EVALUATED. Allergy wording was not read." in text


def test_a_long_summary_says_what_it_leaves_out_and_fits():
    many = [(f"r{n}", _api_run()) for n in range(130)]
    text = run.fitted_summary(2, many, [])
    assert "30 more flagged rows not shown here. The JSON report has all of them." in text
    assert "| **Total** | 130 runs | **130** | **130** |" in text
    huge = [(f"r{n}", _api_run(explanation="x" * 20_000)) for n in range(130)]
    text = run.fitted_summary(2, huge, [])
    assert len(text.encode()) <= run.MAX_SUMMARY_BYTES and "105 more flagged rows" in text


def test_the_commands_messages_cannot_start_a_workflow_command():
    text = f"::error::x\n  ::set-output name=a::b\na\r::stop-commands::x\n##[error]x\nkey {KEY}\n"
    lines = run.log_lines(text, KEY)
    assert len(lines) == 6
    assert not any(line.strip().startswith("::") or "##[" in line for line in lines)
    assert KEY not in "\n".join(lines)


def _main(monkeypatch, tmp_path, code, out):
    monkeypatch.setattr(run, "run_cli", lambda args, env, key: (code, out, ""))
    monkeypatch.chdir(tmp_path)
    env = {"ORINYX_ACTION_WORK": str(tmp_path), "ORINYX_ACTION_PATH": "a.txt"}
    env["GITHUB_WORKSPACE"] = str(tmp_path)
    result = run.main({**env, "ORINYX_ACTION_API_KEY": KEY})
    return result, (tmp_path / "orinyx-summary.md").read_text()


@pytest.mark.parametrize(
    ("out", "words"),
    [
        ("", run.NO_REPORT),
        ("[]", run.NO_REPORT),
        ('{"runs": [{"source": "a", "raw": 1}], "skipped": []}', run.NO_REPORT),
        ('{"runs": [], "skipped": []}', run.NOTHING_CHECKED),
        ('{"runs": [{"source": "a", "raw": {"verdicts": []}}], "skipped": []}', "no claim"),
        (
            '{"runs": [{"source": "a", "raw": {"verdicts": [{"verdict": "supported"}]}}, '
            '{"source": "b", "raw": {"verdicts": []}}], "skipped": []}',
            run.NOTHING_CHECKED,
        ),
        ('{"runs": [], "skipped": ["' + KEY + '"]}', run.KEY_IN_REPORT),
    ],
)
def test_a_zero_exit_without_a_checked_claim_never_passes(
    monkeypatch, tmp_path, capsys, out, words
):
    code, text = _main(monkeypatch, tmp_path, 0, out)
    assert code == 1 and words in text
    assert KEY not in text + capsys.readouterr().out
    if KEY in out:
        assert not (tmp_path / "orinyx-report.json").exists()


@pytest.mark.parametrize("cli_code", [2, 3])
def test_an_unchecked_record_is_an_error_beside_a_flag_or_an_abstain(
    monkeypatch, tmp_path, cli_code
):
    """The documented exception lets exit 3 through, so 3 must mean every record was checked."""
    row = {2: "contradicted", 3: "abstain"}[cli_code]
    runs = [
        {"source": "a#0", "raw": {"verdicts": [{"rawText": "a 1 mg", "verdict": row}]}},
        {"source": "b#0", "raw": {"verdicts": []}},
    ]
    code, text = _main(monkeypatch, tmp_path, cli_code, json.dumps({"runs": runs, "skipped": []}))
    assert code == 1 and run.NOTHING_CHECKED in text
    assert "b\\#0: no claim was checked." in text
    assert ("| FLAGGED |" in text) == (cli_code == 2)  # what was found is still shown


def test_files_that_share_a_name_are_named_in_the_summary(step):
    for folder in ("case-a", "case-b"):
        (step.checkout / folder).mkdir()
        (step.checkout / folder / "trace.txt").write_text(CLEAN + "\n")
    (step.checkout / "other.txt").write_text(CLEAN + "\n")
    done = step("case-a\ncase-b\nother.txt")
    assert done.code == 0
    assert (
        "2 files are named trace.txt, so a row does not say which one it is from." in done.summary
    )
    assert "named other.txt" not in done.summary


# --- the release policy ---------------------------------------------------------------------


def _policy(step, *rules):
    (step.checkout / ".orinyx.yml").write_text("fail_on:\n" + "".join(f"  {r}\n" for r in rules))


def test_a_met_policy_is_shown_with_its_hash_and_leaves_the_code_alone(step):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    _policy(step, "skipped_over: 0", "claims_under: 1", "kg_version_not: kg-stub")
    result = step("turn.txt", POLICY=".orinyx.yml")
    digest = hashlib.sha256((step.checkout / ".orinyx.yml").read_bytes()).hexdigest()
    assert result.code == 0 and result.outputs["policy"] == "allow"
    assert (
        "**Policy: allow**\n\n"
        "| Rule | Limit | Found | Result |\n"
        "|---|---|---|---|\n"
        "| skipped\\_over | 0 | 0 | met |\n"
        "| claims\\_under | 1 | 1 | met |\n"
        "| kg\\_version\\_not | kg-stub | kg-stub | met |\n\n"
        f"Policy file sha256: {digest}. A policy can only make this step stricter. It never "
        "changes a verdict.\n" in result.summary
    )


def test_a_broken_rule_blocks_a_clean_run_with_its_own_code(step):
    _orders(step.checkout / "t.jsonl", [CLEAN], [])
    _policy(step, "skipped_over: 0")
    assert step("t.jsonl").code == 0  # no policy: a skipped record does not fail the step
    result = step("t.jsonl", POLICY=".orinyx.yml")
    assert result.code == 4 and result.outputs["policy"] == "block"
    assert "**Exit code 4: blocked by policy." in result.summary
    assert "**Policy: block**" in result.summary
    assert "| skipped\\_over | 0 | 1 | broken |" in result.summary
    assert "::error title=Orinyx::Exit code 4: blocked by policy." in result.log


def test_an_abstain_over_the_limit_blocks_and_one_within_it_still_exits_3(step):
    (step.checkout / "turn.txt").write_text(ABSTAINED + "\n")
    _policy(step, "abstained_over: 0")
    blocked = step("turn.txt", POLICY=".orinyx.yml")
    assert blocked.code == 4
    for text in (blocked.summary, blocked.log):
        assert "Exit code 4: blocked by policy." in text and "The run is also not verified" in text
    _policy(step, "abstained_over: 1")
    result = step("turn.txt", POLICY=".orinyx.yml")
    assert result.code == 3 and result.outputs["policy"] == "allow"
    assert "The step still fails with exit code 3" in result.summary


def test_a_flag_blocks_whatever_the_policy_allows(step):
    (step.checkout / "turn.txt").write_text(FLAGGED + "\n")
    _policy(step, "skipped_over: 9")
    result = step("turn.txt", POLICY=".orinyx.yml")
    assert result.code == 2 and result.outputs["policy"] == "block"
    assert "Exit code 2 always blocks." in result.summary


def test_a_partial_run_is_blocked(step):
    _orders(step.checkout / "t.jsonl", [CLEAN], [QUOTA])
    _policy(step, "claims_under: 1")
    result = step("t.jsonl", POLICY=".orinyx.yml")
    assert result.code == 1 and result.outputs["policy"] == "block"
    # No rule may look met when the check did not complete.
    digest = hashlib.sha256((step.checkout / ".orinyx.yml").read_bytes()).hexdigest()
    assert (
        "**Policy: block**\n\nNot evaluated, because the check did not complete.\n\n"
        f"Policy file sha256: {digest}.\n" in result.summary
    )
    assert "| Rule |" not in result.summary


def test_what_each_rule_counts():
    """One run with a different number of each verdict, so no two counts can be mixed up."""
    words = {"supported": 1, "contradicted": 2, "unreadable": 3, "abstain": 4}
    rows = [
        {"rawText": "a", "claimType": "route", "verdict": word}
        for word, times in words.items()
        for _ in range(times)
    ]
    found, versions = run.found_in([("a", {"kgVersion": "kg-1", "verdicts": rows})], ["x"] * 5)
    assert found == {
        "contradicted": 2,
        "unreadable": 3,
        "abstained": 4,
        "skipped": 5,
        "claims": 10,
    }
    assert versions == {"kg-1"}


def test_a_run_without_a_version_breaks_the_version_rule():
    rules = run.policy.read(b"fail_on:\n  kg_version_not: kg-1\n")
    runs = [("a", {**_api_run(), "kgVersion": "kg-1"}), ("b", _api_run())]
    (check,) = run.policy.evaluate(rules, *run.found_in(runs, []))
    assert (check.found, check.met) == ("kg-1, not recorded", False)


def test_without_a_policy_nothing_is_said_about_one(step):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    result = step("turn.txt")
    assert result.outputs["policy"] == "" and "olicy" not in result.summary


# --- the baseline --------------------------------------------------------------------------


def _baseline(step, *rows, **fields):
    raw = {"runId": "old", "kgVersion": "kg-stub", "checksVersion": 1, "verdicts": [], **fields}
    raw["verdicts"] = [
        {"rawText": text, "claimType": kind, "verdict": verdict} for text, kind, verdict in rows
    ]
    report = {"runs": [{"source": "t#0", "runId": "old", "raw": raw}], "skipped": []}
    (step.checkout / "base.json").write_text(json.dumps(report))


def test_the_changes_since_the_baseline(step):
    """The whole section, exactly: the evaluator's change first, then the claims."""
    _orders(step.checkout / "t.jsonl", [CLEAN], [FLAGGED, ABSTAINED])
    _baseline(
        step,
        (CLEAN, "dose_range", "contradicted"),
        (FLAGGED, "dose_range", "supported"),
        (FLAGGED, "route", "supported"),
        ("gone 1 mg", "dose_range", "supported"),
        kgVersion="kg-older",
    )
    result = step("t.jsonl", BASELINE="base.json")
    assert result.code == 2
    section = result.summary.split("### Changes since the baseline\n\n")[1]
    assert section.startswith(
        "**The evaluator changed too:** kgVersion from kg-older to kg-stub. A change below can "
        "come from that and not from your agent.\n\n"
        "| Claim | Part | Baseline | Now |\n"
        "|---|---|---|---|\n"
        "| acetaminophen 1500 mg by mouth every 4 hours | dose | supported | contradicted |\n"
        "| warfarin 5 mg by mouth daily | dose | contradicted | supported |\n\n"
        "Claims in both reports: 3. Changed: 2. Only in this run: 1. Only in the baseline: 1. A "
        "reworded order counts as one in each, not as a change.\n\n"
        "Not recorded in at least one of the reports, so a change in it may not show here: "
        "appVersion.\n\n"
    )


def test_a_baseline_never_changes_the_exit_code(step):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    _baseline(step, (CLEAN, "dose_range", "contradicted"))
    assert step("turn.txt", BASELINE="base.json").code == 0
    first = step("turn.txt")
    (step.checkout / "base.json").write_text(first.files["orinyx-report.json"])
    result = step("turn.txt", BASELINE="base.json")
    assert result.code == 0
    assert "Claims in both reports: 1. Changed: 0." in result.summary


@pytest.mark.parametrize(("limit", "code"), [("1", 3), ("0", 4)])
def test_an_unverified_or_blocked_run_is_still_compared(step, limit, code):
    (step.checkout / "turn.txt").write_text(ABSTAINED + "\n")
    _policy(step, f"abstained_over: {limit}")
    _baseline(step, (ABSTAINED, "dose_range", "supported"))
    result = step("turn.txt", POLICY=".orinyx.yml", BASELINE="base.json")
    assert result.code == code
    assert "| dose | supported | abstain |" in result.summary


def test_claims_that_share_a_text_are_shown_with_their_drug():
    def runs(first, second):
        rows = [("m", first), ("w", second)]
        return [{"verdicts": [{"rawText": "m and w", "drug": d, "verdict": v} for d, v in rows]}]

    result = run.baseline.compare(runs("contradicted", "supported"), runs("supported", "abstain"))
    text = "\n".join(run.baseline_lines(result, 100))
    assert "| m and w \\(w\\) |" in text and "| m and w \\(m\\) |" in text
    mixed = [*runs("supported", "abstain")]
    mixed[0]["verdicts"] = [{**row, "drug": "m"} for row in mixed[0]["verdicts"]]
    text = "\n".join(run.baseline_lines(run.baseline.compare(mixed, mixed), 100))
    assert "2 claims share their text and part with a claim of another verdict" in text


def test_a_shorter_summary_also_shortens_the_changes(monkeypatch):
    def runs(verdict):
        rows = [{"rawText": f"a {n}", "claimType": "route", "verdict": verdict} for n in range(60)]
        return [{"runId": "r", "verdicts": rows}]

    compared = run.baseline.compare(runs("supported"), runs("contradicted"))
    monkeypatch.setattr(run, "MAX_SUMMARY_BYTES", 2_500)
    lines = run.partial(run.baseline_lines, compared)
    text = run.fitted_summary(2, [("a", runs("contradicted")[0])], [], None, [], [], [], lines)
    assert len(text.encode()) <= 2_500 and "more changed claims not shown here." in text


def test_a_change_under_another_drug_names_both_and_says_it_may_not_be_one():
    def runs(drug, verdict):
        row = {"rawText": "a", "claimType": "route", "drug": drug, "verdict": verdict}
        return [{"verdicts": [row]}]

    result = run.baseline.compare(runs("B", "contradicted"), runs("C", "supported"))
    text = re.sub(r"\\(.)", r"\1", "\n".join(run.baseline_lines(result, 100)))
    assert "| a (drug: B in the baseline, C now) |" in text
    assert (
        "Matched under different drug names: 1. Each can be one drug written another way, or one "
        "claim removed and another added." in text
    )
    result = run.baseline.compare(runs("", "contradicted"), runs("C", "supported"))
    assert "different drug names" not in "\n".join(run.baseline_lines(result, 100))
    result = run.baseline.compare(runs(HOSTILE, "contradicted"), runs("C", "supported"))
    bare = re.sub(r"\\.", "", "\n".join(run.baseline_lines(result, 100)))
    assert not re.search(r"[<\[`@]|https:|www\.|\n::", bare)
    result = run.baseline.compare(runs("B", "contradicted"), runs("b", "supported"))
    assert "different drug names" not in "\n".join(run.baseline_lines(result, 100))


def test_a_verify_report_is_a_baseline_too(step):
    claims = [{"rawText": CLEAN, "drug": "warfarin", "claimType": "dose_range"}]
    (step.checkout / "claims.json").write_text(json.dumps(claims))
    report = step("claims.json", COMMAND="verify").files["orinyx-report.json"]
    (step.checkout / "base.json").write_text(report)
    result = step("claims.json", COMMAND="verify", BASELINE="base.json")
    assert result.code == 0 and "Claims in both reports: 1. Changed: 0." in result.summary


def test_a_check_that_did_not_finish_is_not_compared(step):
    _orders(step.checkout / "t.jsonl", [CLEAN], [QUOTA])
    _baseline(step, (CLEAN, "dose_range", "contradicted"))
    result = step("t.jsonl", BASELINE="base.json")
    assert result.code == 1
    assert "Not compared, because the check did not complete." in result.summary
    assert "| Claim | Part | Baseline |" not in result.summary


def test_text_from_a_baseline_stays_text():
    old = {"verdicts": [{"rawText": HOSTILE, "claimType": HOSTILE, "verdict": "supported"}]}
    new = {"verdicts": [{**old["verdicts"][0], "verdict": "contradicted"}]}
    old["kgVersion"] = HOSTILE
    lines = run.baseline_lines(run.baseline.compare([old], [new]), 100)
    bare = re.sub(r"\\.", "", "\n".join(lines))
    assert not re.search(r"[<\[`@]|https:|www\.|\n::", bare)
    (row,) = (line for line in lines if line.startswith("| x"))
    assert len(re.findall(r"(?<!\\)(?:\\\\)*\|", row)) == 5


def test_a_long_list_of_changes_says_what_it_leaves_out():
    def runs(verdict):
        return [{"verdicts": [{"rawText": f"a {n}", "verdict": verdict} for n in range(130)]}]

    result = run.baseline.compare(runs("supported"), runs("contradicted"))
    text = "\n".join(run.baseline_lines(result, 100))
    assert "30 more changed claims not shown here." in text
    assert "Claims in both reports: 130. Changed: 130." in text


def test_a_long_version_cannot_push_the_flagged_rows_off_the_page(step):
    """A pull request can change the baseline file, and an API could answer with anything."""
    (step.checkout / "turn.txt").write_text(FLAGGED + "\n")
    _baseline(step, (FLAGGED, "route", "supported"), kgVersion="x" * 1_200_000)
    result = step("turn.txt", BASELINE="base.json")
    assert result.code == 2 and "| FLAGGED | MODERATE |" in result.summary
    assert len(result.summary) < 5_000

    huge = {**_api_run(), "kgVersion": "y" * 1_200_000}
    checks = run.policy.evaluate(
        run.policy.read(b"fail_on:\n  kg_version_not: kg-1\n"), *run.found_in([("a", huge)], [])
    )
    assert len("".join(run.policy_lines("block", 2, checks, "0"))) < 2_000


# --- both files ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["POLICY", "BASELINE"])
@pytest.mark.parametrize(
    "kind", ["missing", "wrong", "folder", "link", "outside", "two", "pipe", "big"]
)
def test_an_unusable_file_is_an_error_and_sends_nothing(step, api, name, kind):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    good = {"POLICY": "fail_on:\n  skipped_over: 0\n"}.get(name) or json.dumps(
        {"verdicts": [{"rawText": "a", "verdict": "supported"}]}
    )
    path = "file"
    if kind == "wrong":
        (step.checkout / "file").write_text("{}")
    elif kind == "folder":
        (step.checkout / "file").mkdir()
    elif kind == "link":
        (step.checkout / "real").write_text(good)
        (step.checkout / "file").symlink_to("real")
    elif kind == "outside":
        (step.checkout.parent / "file").write_text(good)
        path = "../file"
    elif kind == "pipe":
        os.mkfifo(step.checkout / "file")  # reading it would wait for ever
    elif kind == "big":
        (step.checkout / "file").write_text(good + " " * run.MAX_FILE_BYTES)
    elif kind == "two":
        (step.checkout / "file").write_text(good)
        path = "file\nfile"
    result = step("turn.txt", **{name: path})
    assert result.code == 1 and f"{name.lower()} input" in result.summary
    assert "Nothing was sent." in result.summary
    assert api[1].read_text() == "", "a request was made"
    assert result.outputs["policy"] == ("block" if name == "POLICY" else "")


def test_a_key_in_the_policy_is_not_shown(step):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    _policy(step, f"kg_version_not: {KEY}")
    result = step("turn.txt", POLICY=".orinyx.yml")  # the fixture looks for the key everywhere
    assert result.code == 1 and run.KEY_IN_REPORT in result.summary


@pytest.mark.parametrize("before_the_key", ["", "x" * 62])  # the longer one would be cut inside it
def test_a_key_in_the_baseline_is_refused_and_sends_nothing(step, api, before_the_key):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    _baseline(step, (CLEAN, "dose_range", "supported"), kgVersion=before_the_key + KEY)
    result = step("turn.txt", BASELINE="base.json")
    assert result.code == 1 and "baseline input: it holds the API key." in result.summary
    assert KEY[:12] not in result.summary.replace("\\", "")
    assert api[1].read_text() == "", "a request was made"


def test_a_bad_baseline_still_shows_the_policy_and_its_hash(step):
    (step.checkout / "turn.txt").write_text(CLEAN + "\n")
    _policy(step, "claims_under: 1")
    (step.checkout / "base.json").write_text("{}")
    result = step("turn.txt", POLICY=".orinyx.yml", BASELINE="base.json")
    digest = hashlib.sha256((step.checkout / ".orinyx.yml").read_bytes()).hexdigest()
    assert result.code == 1 and f"Policy file sha256: {digest}." in result.summary


def test_a_met_policy_does_not_say_allow_when_the_report_is_thrown_away(step):
    (step.checkout / "out").mkdir()
    (step.checkout / "out" / "turn.txt").write_text(CLEAN + "\n")
    (step.checkout / "out" / f"{KEY}.pdf").write_text("")  # a name the summary would show
    _policy(step, "claims_under: 1")
    result = step("out", POLICY=".orinyx.yml")
    assert result.code == 1 and result.outputs["policy"] == "block"
    assert run.KEY_IN_REPORT in result.summary
    assert "**Policy: block**" in result.summary and "allow" not in result.summary


# --- the stub ------------------------------------------------------------------------------


def test_the_stub_answers_only_its_own_orders_and_names_itself():
    status, body = stub_api.answer(["metformin 500 mg by mouth daily"])
    assert status == 422 and "error" in body
    for order in stub_api.ANSWERS:
        _, body = stub_api.answer([order])
        flagged = [r for r in body["verdicts"] if r["verdict"] != "supported"]
        assert all(r["explanation"].startswith("Stub answer:") for r in body["verdicts"]), flagged


def test_the_first_run_samples_are_orders_the_stub_answers():
    for name in ("clean", "planted", "abstain"):
        text = (ROOT / "examples" / "first-run" / f"{name}.txt").read_text(encoding="utf-8")
        assert text.strip() in stub_api.ANSWERS
