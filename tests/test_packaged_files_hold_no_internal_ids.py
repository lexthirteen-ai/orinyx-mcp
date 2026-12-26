"""Public distributions must contain no internal identifiers or development details.

The default run checks the sources listed in the release manifest for both archives. Set
ORINYX_TEST_DIST_DIR to scan every member of the actual sdist and wheel instead,
including build-generated metadata. Report locations without echoing the matched text.
Tests that need examples of these patterns assemble them from separate literals.
"""

import json
import os
import re
from pathlib import Path

import pytest
from orinyx_mcp import __version__
from scripts.check_dist import check_directory, read_sdist, read_wheel, strip_top

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "release" / "manifests" / f"{__version__}.json"
NAME = r"[A-Z][a-z]+(?:[ -][A-Z][a-z]+){0,2}"
BRANCH = r"(?:[\w.-]+/)+[\w.-]+|[\w.]+-[\w.-]+"
PATTERNS = {
    "internal id": re.compile(r"\bL[0-9]+[a-z]?\b|\bCHA-[0-9]+\b"),
    "ruling note": re.compile(
        r"\b(?:ruling|decision|approved)(?: on| of| by \w+ on)? 20[0-9]{2}-[0-9]{2}-[0-9]{2}\b"
        rf"|\b{NAME}(?:['’]s)? (?:ruling|decision)s?\b"
        rf"|\b(?:ruling|decision) (?:by|from) {NAME}\b"
        r"|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)*_(?:held|quarantine)\b"
    ),
    "named approval": re.compile(rf"\b(?i:approved by|approver[\"']?\s*:\s*[\"']?)\s*{NAME}\b"),
    "engine source path": re.compile(
        r"(?<![\w])(?:app/(?:[\w.-]+/|[\w.-]+\.py\b)|data/[\w.-]+\.json\b)"
    ),
    "private branch": re.compile(
        r"\bbuild/\d{4}-\d{2}-\d{2}[-/\w.]*"
        r"|(?<![\w/])(?:agent|devin|feature|fix|hotfix)/[\w-]+(?:/[\w-]+)*(?![\w./-])"
        rf"|\b(?i:branch)\b[^\n\x60\"']{{0,50}}[:=\s]\s*[\x60\"'](?:{BRANCH})[\x60\"']"
        rf"|\b(?i:branch)[\"']\s*:\s*[\"'](?:{BRANCH})[\"']"
    ),
    "local database": re.compile(
        r"\borinyx_(?:[a-z0-9]+_)*(?:baseline|dev|development|local|test|scratch)\b"
        r"|\b(?i:local|development|test) database(?: name)?\b[\s:(=]*[\x60\"'][\w-]+[\x60\"']"
        r"|\b(?i:local_database|database_name)[\"']\s*:\s*[\"'][\w-]+[\"']"
    ),
    "loopback URL": re.compile(
        r"(?i)\b(?:https?|postgres(?:ql)?(?:\+[\w-]+)?|mysql)://(?:[^\s/@]+@)?"
        r"(?:localhost|127(?:\.\d{1,3}){3}|\[::1\])(?::\d+)?"
        r"(?=$|[/\s'\"\x60<>,;?#!)\]}]|\.(?![\w.-]))"
    ),
}


def internal_details(data: bytes) -> list[str]:
    """Find internal detail by line and category in a file's bytes, including mixed data."""
    return [
        f"{number}: {category}"
        for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1)
        for category, pattern in PATTERNS.items()
        if pattern.search(line)
    ]


def test_packaged_files_hold_no_internal_details():
    dist_dir = os.getenv("ORINYX_TEST_DIST_DIR")
    if dist_dir:
        sdist_path, wheel_path, problems = check_directory(Path(dist_dir), wheel_only=False)
        assert not problems, problems
        sdist = read_sdist(sdist_path)
        wheel = read_wheel(wheel_path)
        sdist_files = strip_top(sdist, f"orinyx_mcp-{__version__}")
        assert not sdist.problems, sdist.problems
        assert not wheel.problems, wheel.problems
        assert "PKG-INFO" in sdist_files
        assert f"orinyx_mcp-{__version__}.dist-info/METADATA" in wheel.files
        packages = {"sdist": sdist_files, "wheel": wheel.files}
    else:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        packages = {
            kind: {
                path: (ROOT / path).read_bytes()
                for path in manifest[kind]
                if path != "PKG-INFO" and ".dist-info/" not in path
            }
            for kind in ("sdist", "wheel")
        }

    assert {
        "README.md",
        "CHANGELOG.md",
        "tests/fixtures/clinical/uti-001.json",
        "tests/fixtures/check_lines_goldens.json",
        "tests/test_packaged_files_hold_no_internal_ids.py",
    } <= packages["sdist"].keys()
    assert "orinyx_mcp/server.py" in packages["wheel"]
    failures = [
        f"{kind}/{path}:{detail}"
        for kind, files in packages.items()
        for path, data in sorted(files.items())
        for detail in internal_details(data)
    ]
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("waits on the L" + "9 engine update", "internal id"),
        ("(L" + "5b)", "internal id"),
        ("see L" + "12.", "internal id"),
        ("tracker CHA" + "-5555", "internal id"),
        ("Sample Reviewer" + "’s ruling", "ruling note"),
        ("owner decision " + "2099-01-02", "ruling note"),
        ("stays as approved " + "on 2099-01-02", "ruling note"),
        ("synthetic_rule_" + "held", "ruling note"),
        ("approved by " + "Sample Reviewer", "named approval"),
        ('"approver": "' + 'Sample Reviewer"', "named approval"),
        ("\x60app/" + "sample.py\x60", "engine source path"),
        ("app/" + "sample_engine/routes/", "engine source path"),
        ("data/" + "sample_catalog.json", "engine source path"),
        ("build/" + "2099-01-02-sample", "private branch"),
        ("engine branch: \x60" + "sample-engine-run\x60", "private branch"),
        ('"branch": "' + 'sample/sample-run"', "private branch"),
        ("feature/" + "sample-run", "private branch"),
        ("orinyx_sample_" + "baseline", "local database"),
        ("development database (\x60" + "sample_fixture_db\x60)", "local database"),
        ("http://" + "localhost:4321/mcp", "loopback URL"),
        ("https://" + "127.0.0.1:4321/mcp", "loopback URL"),
        ("http://" + "[::1]:4321/mcp", "loopback URL"),
        ("http://" + "synthetic@localhost:4321", "loopback URL"),
    ],
)
def test_pattern_finds_internal_detail(text, category):
    assert f"2: {category}" in internal_details(b"ordinary text\n\xff" + text.encode())


@pytest.mark.parametrize(
    "text",
    [
        "HTML5 and CSS3, level 9, L-arginine 500 mg, 5 mL every 8 hours, Lisinopril 10 mg",
        "Copyright 2099 Sample Reviewer, without an owner decision, released on 2099-01-02",
        "approved by the maintainer",
        "https://localhost.example/mcp",
        "The CLI starts a server on localhost.",
        "The development database is temporary.",
        "See the files under release/manifests and agent/examples.md.",
        "A public link to the main branch.",
    ],
)
def test_patterns_leave_public_text_alone(text):
    assert internal_details(text.encode()) == []
