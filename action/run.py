"""The check step of the Orinyx GitHub Action (`action.yml`): run the `orinyx` command, keep its
JSON, write the step summary, and exit with the command's own code.

It decides nothing about a claim. Verdicts, severities, reasons and citations are the API's,
shown as returned; the exit code is the CLI's. What this step adds is refusal. It exits 1 with no
key, no readable report or a record with no claim checked, so a check that did not happen never
passes, and it reads no file through a symbolic link, so a pull request cannot point it at a
credential. A repository's own policy file can turn exit code 0 or 3 into 4 (`action/policy.py`).

The inputs arrive as ORINYX_ACTION_* environment variables. Every text that came from a file or
from the API is escaped before it reaches the summary or the log.
"""

import json
import os
import re
import stat
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path

from action import baseline, policy
from orinyx_mcp.cli import _OBSERVED_SUFFIXES
from orinyx_mcp.text import (
    CONTEXT_NOT_EVALUATED_LABEL,
    FOOTER,
    INCOMPLETE_CITATION,
    UNREADABLE_LABEL,
    _citation_line,
    _one_line,
    _part,
    _unreadable_why,
)
from orinyx_mcp.verdicts import KNOWN_VERDICTS, aggregate_disagreements, count_verdicts

COMMANDS = ("observe", "verify")
MEANING = {
    0: "clean. Every claim checked agrees with the label text it cites.",
    1: "error. The check did not complete, so nothing here counts as a pass. "
    "The reason is in this step's log.",
    2: "flagged. At least one claim contradicts the label text it cites, or an order cannot be "
    "read as written.",
    3: "not verified. Nothing was flagged, but the label text did not settle at least one claim.",
    policy.BLOCKED: "blocked by policy. Nothing was flagged, but the run breaks a rule of the "
    "policy file.",
}
CLI_CODES = (0, 1, 2, 3)
NO_KEY = (
    "The api-key input is empty, so nothing was checked. Set it from a repository secret. "
    "GitHub does not pass secrets to a pull request from a fork."
)
NOTHING_CHECKED = "The API answered, but at least one record came back with no claim checked."
NO_REPORT = "The command returned no readable report."
KEY_IN_INPUT = "Another input holds the API key, so nothing was checked."
KEY_IN_REPORT = "The report or the summary held the API key, so neither was kept."
TIME_LIMIT_SECONDS = 30 * 60
LINKED = (
    "a symbolic link is not followed, because it can point at a file that was not meant to be "
    "checked. Nothing was sent."
)
TOO_SLOW = "The check ran past 30 minutes and was stopped."
# GitHub drops a step summary over 1 MiB. Shorter tables are tried until the summary fits.
MAX_SUMMARY_BYTES = 900_000
# Of a policy or baseline file.
MAX_FILE_BYTES = 10_000_000
# Characters shown of a version, or of a list of them.
MAX_VERSION = 100
ROW_LIMITS = (100, 25, 5, 0)


class ActionError(Exception):
    """The step cannot run the check. The message holds no input value."""


# --- the command ---------------------------------------------------------------------------


def _flag(value: str, name: str) -> bool:
    if value not in ("true", "false", ""):
        raise ActionError(f"The {name} input takes true or false.")
    return value == "true"


def arguments(env: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """(the `orinyx` arguments, the paths among them) for the inputs. Values are attached with
    `=`, and paths follow `--`, so a value that starts with a dash is never read as an option."""

    def get(name: str) -> str:
        return env.get(f"ORINYX_ACTION_{name}", "").strip()

    command = get("COMMAND") or "observe"
    if command not in COMMANDS:
        raise ActionError("The command input takes observe or verify.")
    paths = [line.strip() for line in get("PATH").splitlines() if line.strip()]
    if not paths:
        raise ActionError("The path input is empty.")
    options = [
        f"--{name}={value}"
        for name, value in (("tool", get("TOOL")), ("tool-version", get("TOOL_VERSION")))
        if value
    ]
    if _flag(get("CHECK_INTERACTIONS"), "check-interactions"):
        options.append("--check-interactions")
    field = get("FIELD")
    if command == "verify":
        if len(paths) != 1:
            raise ActionError("With command: verify, the path input takes one claims file.")
        if field:
            raise ActionError("The field input applies to command: observe only.")
        return ["verify", "--json", *options, f"--file={paths[0]}"], paths
    if field:
        options.append(f"--field={field}")
    return ["observe", "--json", *options, "--", *paths], paths


def _linked(path: str, roots: list[str]) -> bool:
    """True when `path` is reached through a symbolic link below its root. The roots themselves
    may be links, as a runner's temporary folder can be."""
    full = os.path.abspath(path)
    for root in roots:
        if os.path.commonpath([full, root]) == root:
            real = os.path.join(os.path.realpath(root), os.path.relpath(full, root))
            return os.path.realpath(path) != os.path.normpath(real)
    raise ValueError("outside every root")


def _roots(env: Mapping[str, str]) -> list[str]:
    """Where a file may be read: the workspace and the runner's temporary folder."""
    given = [env[name] for name in ("GITHUB_WORKSPACE", "RUNNER_TEMP") if env.get(name)]
    return [form(root) for root in given for form in (os.path.abspath, os.path.realpath)]


def _refuse_link(where: str, path: str, roots: list[str]) -> None:
    try:
        linked = _linked(path, roots)
    except ValueError:
        raise ActionError(
            f"{where}: it must be inside the workspace or the runner's temporary folder. "
            "Nothing was sent."
        ) from None
    if linked:
        raise ActionError(f"{where}: {LINKED}")


def _refuse_special(where: str, path: str | Path) -> None:
    """Refuse a pipe or a device: reading one could wait until the job's own time limit."""
    mode = os.stat(path).st_mode
    if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
        raise ActionError(f"{where}: is not a regular file. Nothing was sent.")


def file_input(name: str, env: Mapping[str, str]) -> bytes | None:
    """The bytes of the one file an optional input names, or None without the input."""
    path = env.get(f"ORINYX_ACTION_{name.upper()}", "").strip()
    if not path:
        return None
    where = f"{name} input"
    if "\n" in path:
        raise ActionError(f"{where}: takes one file. Nothing was sent.")
    _refuse_link(where, path, _roots(env))
    try:
        _refuse_special(where, path)
        with open(path, "rb") as file:
            data = file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ActionError(f"{where}: larger than 10 MB. Nothing was sent.")
        return data
    except OSError:
        raise ActionError(f"{where}: cannot be read. Nothing was sent.") from None


def policy_input(env: Mapping[str, str]) -> policy.Policy | None:
    data = file_input("policy", env)
    try:
        return None if data is None else policy.read(data)
    except policy.PolicyError as exc:
        raise ActionError(f"policy input: {exc}. Nothing was sent.") from None


def baseline_input(env: Mapping[str, str], key: str) -> list[dict] | None:
    data = file_input("baseline", env)
    if data is None:
        return None
    try:
        runs = baseline.runs_of(json.loads(data))
        # A version is cut before it is shown, so the key is looked for here, in all of it.
        held = key in json.dumps(runs, ensure_ascii=False)
    except (ValueError, RecursionError):  # BaselineError is a ValueError
        raise ActionError(
            "baseline input: not the JSON report of an earlier check. Nothing was sent."
        ) from None
    if held:
        raise ActionError("baseline input: it holds the API key. Nothing was sent.")
    return runs


def not_read(paths: list[str], env: Mapping[str, str]) -> list[str]:
    """The names inside the given folders that `orinyx observe` does not read. Raises when a path
    is outside the workspace and the runner's temporary folder, or when it, or a file the command
    would read, is a symbolic link. A message names a path by its number, never its text."""
    roots = _roots(env)
    names: list[str] = []
    for number, path in enumerate(paths, start=1):
        _refuse_link(f"path {number}", path, roots)
        linked = False
        try:
            if os.path.exists(path):  # the command itself reports a missing one
                _refuse_special(f"path {number}", path)
            for entry in sorted(Path(path).iterdir()) if os.path.isdir(path) else []:
                if entry.suffix not in _OBSERVED_SUFFIXES or entry.is_dir():
                    names.append(entry.name)
                elif entry.is_symlink():
                    linked = True
                else:
                    _refuse_special(f"path {number}", entry)
        except OSError:
            raise ActionError(f"path {number}: cannot be read. Nothing was sent.") from None
        if linked:
            raise ActionError(f"path {number}: {LINKED}")
    return names


def shared_names(paths: list[str]) -> list[str]:
    """A note for each file name that more than one file to be read has. The command names a record
    by its file's name alone, so the rows of two such files look the same."""
    files: set[Path] = set()
    for path in map(Path, paths):
        found = path.iterdir() if path.is_dir() else [path]
        files |= {p.absolute() for p in found if p.suffix in _OBSERVED_SUFFIXES and p.is_file()}
    counts = Counter(file.name for file in files)
    return [
        f"{count} files are named {plain(name)}, so a row does not say which one it is from. "
        "Give each file its own name."
        for name, count in sorted(counts.items())
        if count > 1
    ]


def run_cli(args: list[str], env: Mapping[str, str], key: str) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of the CLI. Only this process gets the key, and no other
    ORINYX_* setting of the job reaches it: an address left there would receive the key."""
    child = {k: v for k, v in env.items() if not k.startswith("ORINYX_")}
    child["ORINYX_API_KEY"] = key
    url = env.get("ORINYX_ACTION_API_URL", "").strip()
    if url:
        child["ORINYX_API_URL"] = url
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-m", "orinyx_mcp.cli", *args],
            env=child,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=TIME_LIMIT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise ActionError(TOO_SLOW) from None
    code = done.returncode if done.returncode in CLI_CODES else 1
    return code, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def log_lines(text: str, key: str) -> list[str]:
    """The command's messages for the log. Each line gets a prefix and is made printable, so no
    file name or API message can start a GitHub workflow command."""
    lines = []
    for line in text.splitlines():
        shown = _one_line(line.replace(key, "***") if key else line).replace("##[", "# #[")
        if shown:
            lines.append(f"  {shown}" if not shown.startswith("::") else f"  | {shown}")
    return lines


# --- the report ----------------------------------------------------------------------------


def runs_in(report: object, command: str, source: str) -> tuple[list[tuple[str, dict]], list[str]]:
    """([(source, the API's run)], skipped records) from the CLI's JSON."""
    if not isinstance(report, dict):
        raise ValueError("not an object")
    if command == "verify":
        return [(source, report)], []
    runs = [(str(run["source"]), run["raw"]) for run in report["runs"]]
    if not all(isinstance(raw, dict) for _, raw in runs):
        raise ValueError("a run is not an object")
    return runs, [str(name) for name in report["skipped"]]


# --- the summary ---------------------------------------------------------------------------

# Every character GitHub's Markdown gives a meaning inside a line, HTML and links included.
_ACTIVE = re.compile(r"([\\`*_{}\[\]<>()#!|~&@:$])")
_WWW = re.compile(r"\bwww\.", re.I)
# The characters a link target may hold here. Anything else is shown as text, not linked.
# No `@` before the path: what stands in front of it only looks like the host.
_LINKABLE = re.compile(
    r"https://[A-Za-z0-9\-.]+(?::\d+)?(?:[/?#][A-Za-z0-9\-._~:/?#@!$&'()*+,;=%]*)?"
)


def plain(value: object) -> str:
    """Text as Markdown that shows exactly that text and does nothing else."""
    text = _ACTIVE.sub(r"\\\1", _one_line("" if value is None else value))
    return _WWW.sub(lambda match: match.group(0)[:-1] + "\\.", text) or "-"


def citation(row: Mapping) -> str:
    cited = row.get("citation")
    if not isinstance(cited, Mapping) or _citation_line(cited) == INCOMPLETE_CITATION:
        return INCOMPLETE_CITATION
    label = plain(f"{cited['source']}, {cited['section']}, id {cited['sourceId']}")
    url = str(cited["url"])
    return f"[{label}](<{url}>)" if _LINKABLE.fullmatch(url) else f"{label}, {plain(url)}"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return [
        "| " + " | ".join(header) + " |",
        "|" + "---|" * len(header),
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def _left_out(count: int, limit: int, what: str) -> list[str]:
    if count <= limit:
        return []
    return ["", f"{count - limit} more {what} not shown here. The JSON report has all of them."]


def found_in(runs: list[tuple[str, dict]], skipped: list[str]) -> tuple[dict[str, int], set[str]]:
    """What the policy's rules read: the summary's own totals, and the knowledge-base versions."""
    rows = [row for _, run in runs for row in run.get("verdicts") or []]
    counts = count_verdicts(rows)
    unreadable = sum(row.get("verdict") == "unreadable" for row in rows)
    found = {
        "contradicted": counts.flagged - unreadable,
        "unreadable": unreadable,
        "abstained": counts.not_verified,
        "skipped": len(skipped),
        "claims": counts.total,
    }
    return found, {str(run.get("kgVersion") or baseline.NOT_RECORDED) for _, run in runs}


def _version_text(text: str) -> str:
    """A version from a file or an API answer, cut so that it cannot crowd out the rows."""
    return plain(text if len(text) <= MAX_VERSION else text[:MAX_VERSION] + "...")


def meaning(code: int, runs: list[tuple[str, dict]]) -> str:
    text = MEANING[code]
    if code == policy.BLOCKED and found_in(runs, [])[0]["abstained"]:
        text += " The run is also not verified: the label text did not settle at least one claim."
    return text


def unevaluated_lines(rules: policy.Policy | None) -> list[str]:
    """The policy's lines when the check did not complete, so that no rule looks met."""
    lines = ["**Policy: block**", "", "Not evaluated, because the check did not complete.", ""]
    return [*lines, f"Policy file sha256: {rules.sha256}.", ""] if rules else lines


def policy_lines(word: str, code: int, checks: list[policy.Check], sha256: str) -> list[str]:
    rows = [
        [plain(c.rule), plain(c.limit), _version_text(c.found), "met" if c.met else "broken"]
        for c in checks
    ]
    lines = [f"**Policy: {word}**", "", *_table(["Rule", "Limit", "Found", "Result"], rows), ""]
    if code == 2:
        lines += [f"Exit code {code} always blocks.", ""]
    if code == 3:
        lines += ["The step still fails with exit code 3: no policy lets an abstain pass.", ""]
    return [
        *lines,
        f"Policy file sha256: {sha256}. A policy can only make this step stricter. It never "
        "changes a verdict.",
        "",
    ]


def _changed_claim(change: baseline.Change) -> str:
    """The claim, with what is needed to tell which one it is."""
    if change.drugs:
        before, now = change.drugs
        return f"{change.text} (drug: {before} in the baseline, {now} now)"
    return f"{change.text} ({change.drug})" if change.drug else change.text


def baseline_lines(result: baseline.Comparison | None, limit: int) -> list[str]:
    """The changes since the baseline; None when the check did not complete."""
    lines = ["### Changes since the baseline", ""]
    if result is None:
        return [*lines, "Not compared, because the check did not complete.", ""]
    if result.versions:
        named = "; ".join(
            f"{n} from {_version_text(a)} to {_version_text(b)}" for n, a, b in result.versions
        )
        lines += [
            f"**The evaluator changed too:** {named}. A change below can come from that and not "
            "from your agent.",
            "",
        ]
    if result.changes:
        rows = [
            [
                plain(_changed_claim(c)),
                plain(_part({"claimType": c.claim_type})),
                c.before,
                c.now,
            ]
            for c in result.changes[:limit]
        ]
        lines += _table(["Claim", "Part", "Baseline", "Now"], rows)
        if len(result.changes) > limit:
            lines += ["", f"{len(result.changes) - limit} more changed claims not shown here."]
        lines += [""]
    lines += [
        f"Claims in both reports: {result.same + len(result.changes)}. Changed: "
        f"{len(result.changes)}. Only in this run: {result.only_now}. Only in the baseline: "
        f"{result.only_before}. A reworded order counts as one in each, not as a change.",
        "",
    ]
    if result.renamed:
        lines += [
            f"Matched under different drug names: {result.renamed}. Each can be one drug written "
            "another way, or one claim removed and another added.",
            "",
        ]
    if result.unclear:
        lines += [
            f"{result.unclear} claims share their text and part with a claim of another "
            "verdict, so which of them changed cannot be told.",
            "",
        ]
    if result.unrecorded:
        lines += [
            "Not recorded in at least one of the reports, so a change in it may not show here: "
            f"{', '.join(result.unrecorded)}.",
            "",
        ]
    return lines


def summary(
    code: int,
    runs: list[tuple[str, dict]],
    skipped: list[str],
    problem: str | None = None,
    unread: list[str] | None = None,
    shared: list[str] | None = None,
    ruled: list[str] | None = None,
    compared: Callable[[int], list[str]] | None = None,
    limit: int = ROW_LIMITS[0],
) -> str:
    """The step summary, with at most `limit` rows in each table. `ruled` holds the policy's
    lines, and `compared` gives the baseline's for a row limit."""
    lines = [
        "## Orinyx medication claim check",
        "",
        f"**Exit code {code}: {meaning(code, runs)}**",
        "",
    ]
    if problem:
        lines += [problem, ""]
    if code == 1 and runs:
        lines += [
            "The rows below are what the API returned. They do not count as a pass.",
            "",
        ]

    lines += ruled or []

    records: list[list[str]] = []
    flagged: list[tuple[bool, list[str]]] = []
    notes: list[str] = list(shared or [])
    totals = [0] * 5
    for source, run in runs:
        rows = [row for row in run.get("verdicts") or [] if isinstance(row, Mapping)]
        counts = count_verdicts(rows)
        unreadable = sum(row.get("verdict") == "unreadable" for row in rows)
        numbers = [
            counts.total,
            counts.flagged - unreadable,
            unreadable,
            counts.supported,
            counts.not_verified,
        ]
        totals = [a + b for a, b in zip(totals, numbers, strict=True)]
        run_id = plain(run.get("runId"))
        records.append([plain(source), run_id, *map(str, numbers)])
        aggregate = run.get("aggregate")
        if isinstance(aggregate, Mapping) and aggregate_disagreements(counts, aggregate):
            notes.append(f"{plain(source)}: NOT VERIFIED, the API's counts and rows disagree.")
        if not rows:
            notes.append(f"{plain(source)}: no claim was checked.")
        words = sorted({str(row.get("verdict")) for row in rows} - KNOWN_VERDICTS)
        if words:
            named = ", ".join(plain(word) for word in words[:5])
            notes.append(f"{plain(source)}: unknown verdict ({named}), counted as abstained.")
        uncited = sum(
            row.get("verdict") == "supported" and citation(row) == INCOMPLETE_CITATION
            for row in rows
        )
        if uncited:
            notes.append(
                f"{plain(source)}: {uncited} supported row{'s' if uncited != 1 else ''} without a "
                f"complete citation. {INCOMPLETE_CITATION}."
            )
        context = run.get("contextNotEvaluated")
        if isinstance(context, Mapping) and context.get("note"):
            label = CONTEXT_NOT_EVALUATED_LABEL
            notes.append(f"{plain(source)}: {label}. {plain(context['note'])}")
        for row in rows:
            start = [plain(source), plain(row.get("rawText")), plain(_part(row))]
            if row.get("verdict") == "unreadable":
                why = plain(_unreadable_why(row))
                flagged.append((False, [*start, UNREADABLE_LABEL, "-", why, "-"]))
            elif row.get("verdict") == "contradicted":
                severity = plain(str(row.get("severity") or "").upper())
                why = plain(row.get("explanation"))
                flagged.append((True, [*start, "FLAGGED", severity, why, citation(row)]))

    if records:
        header = ["Record", "Run id", "Claims checked", "Contradicted", "Unreadable", "Supported"]
        total = ["**Total**", f"{len(records)} run{'s' if len(records) != 1 else ''}"]
        lines += _table(
            [*header, "Abstained"], [*records[:limit], [*total, *(f"**{n}**" for n in totals)]]
        )
        lines += [*_left_out(len(records), limit, "records"), ""]
    if skipped:
        names = ", ".join(plain(name) for name in skipped[:limit])
        lines.append(
            f"**Skipped, not checked:** {len(skipped)} record{'s' if len(skipped) != 1 else ''} "
            f"with no orders under the field{f' ({names})' if names else ''}."
        )
        lines += [*_left_out(len(skipped), limit, "skipped records"), ""]
    if unread:
        names = ", ".join(plain(name) for name in unread[:limit])
        lines.append(
            f"**Not read:** {len(unread)} entr{'ies' if len(unread) != 1 else 'y'} of the given "
            f"folders{f' ({names})' if names else ''}. Only .txt, .jsonl and .json files directly "
            "in a folder are read."
        )
        lines += [""]
    for note in notes[:limit]:
        lines += [note, ""]
    if len(notes) > limit:
        lines += [f"{len(notes) - limit} more notes not shown here.", ""]
    if flagged:
        ordered = [cells for _, cells in sorted(flagged, key=lambda item: item[0])]
        header = ["Record", "Claim", "Part", "Result", "Severity", "Why", "Citation"]
        lines += ["### Flagged rows", "", *_table(header, ordered[:limit])]
        lines += [*_left_out(len(ordered), limit, "flagged rows"), ""]
    if compared:
        lines += compared(limit)
    if totals[4]:
        lines += ["Abstained means unchecked: Orinyx could not settle that claim.", ""]
    lines += [f"Not for clinical use. Synthetic test data only. {FOOTER}", ""]
    return "\n".join(lines)


def fitted_summary(*args) -> str:
    text = ""
    for limit in ROW_LIMITS:
        text = summary(*args, limit=limit)
        if len(text.encode("utf-8")) <= MAX_SUMMARY_BYTES:
            break
    return text


# --- the step ------------------------------------------------------------------------------


def _append(path: str | None, text: str) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as file:
            file.write(text)


def main(env: Mapping[str, str]) -> int:
    work = Path(env["ORINYX_ACTION_WORK"])
    key = env.get("ORINYX_ACTION_API_KEY", "").strip()
    code, runs, skipped, unread, shared, problem = 1, [], [], [], [], None
    rules, before, ruled, compared, word = None, None, [], None, ""
    report_path = ""
    try:
        args, paths = arguments(env)
        if not key:
            raise ActionError(NO_KEY)
        others = {k: v for k, v in env.items() if k != "ORINYX_ACTION_API_KEY"}
        if any(key in v for k, v in others.items() if k.startswith("ORINYX_ACTION_")):
            raise ActionError(KEY_IN_INPUT)
        unread = not_read(paths, env)
        shared = shared_names(paths)
        rules = policy_input(env)
        before = baseline_input(env, key)
        code, out, err = run_cli(args, env, key)
        print(*log_lines(err, key), sep="\n", flush=True)
        if key in out:
            raise ActionError(KEY_IN_REPORT)
        try:
            # observe names each record itself; verify has the one file.
            runs, skipped = runs_in(json.loads(out), args[0], Path(paths[0]).name)
        except (ValueError, KeyError, TypeError):
            if code != 1:
                raise ActionError(NO_REPORT) from None
        else:
            report = work / "orinyx-report.json"
            report.write_text(out, encoding="utf-8")
            report_path = str(report)
        if code != 1 and not (runs and all(run.get("verdicts") for _, run in runs)):
            raise ActionError(NOTHING_CHECKED)
    except ActionError as exc:
        code, problem = 1, str(exc)
    if rules and code != 1:
        checks = policy.evaluate(rules, *found_in(runs, skipped))
        word, code = policy.decide(code, checks)
        ruled = policy_lines(word, code, checks, rules.sha256)
    wanted = bool(env.get("ORINYX_ACTION_POLICY", "").strip())
    if wanted and code == 1:
        word, ruled = "block", unevaluated_lines(rules)
    if before is not None:
        now = [raw for _, raw in runs]
        result = None if code == 1 else baseline.compare(before, now)
        compared = partial(baseline_lines, result)
    text = fitted_summary(code, runs, skipped, problem, unread, shared, ruled, compared)
    # Escaped for Markdown, a key would still show on the page, and GitHub masks only its exact
    # text.
    if key and key in text.replace("\\", ""):
        code, problem = 1, KEY_IN_REPORT
        if report_path:
            Path(report_path).unlink()
            report_path = ""
        runs = []
        if wanted:  # whatever it said of the report that is now gone
            word, ruled = "block", unevaluated_lines(rules)
        text = summary(code, [], [], problem, ruled=ruled)
    summary_path = work / "orinyx-summary.md"
    summary_path.write_text(text, encoding="utf-8")
    _append(env.get("GITHUB_STEP_SUMMARY"), text)
    _append(
        env.get("GITHUB_OUTPUT"),
        f"exit-code={code}\npolicy={word}\nreport={report_path}\nsummary={summary_path}\n",
    )
    message = f"Exit code {code}: {problem or meaning(code, runs)}"
    print(message if code == 0 else f"::error title=Orinyx::{message}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(os.environ))
