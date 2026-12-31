# Changelog

All notable changes to this project are recorded here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- **License.** From the next version, orinyx-mcp is licensed under the Apache License 2.0 and the
  MIT + No Capture License 1.1 (MITNC-1.1) together: you must comply with both. MITNC-1.1 is
  source-available, not an OSI open source license. Versions 0.1.13 and earlier stay under
  Apache-2.0 alone. The package's license field is now `Apache-2.0 AND LicenseRef-MITNC-1.1`, and
  both texts are in `LICENSE`.

## [0.1.13] - 2026-12-26

The first package with the changes listed under 0.1.12, which was tagged but not published to PyPI:
its release tests failed because of how they were set up, not because of a fault in the package or
the GitHub Action.

### Added

- Chat apps that support MCP Apps can show a **Cited sources** card beside the results of
  `verify_order_text`, `verify_medications` and `get_verification`. It lists the citations already
  in the result. The text and structured results are unchanged.

### Fixed

- The GitHub Action's tests no longer depend on how the package was installed.

## [0.1.12] - 2026-12-25

Not published to PyPI. The GitHub Action runs from its tag, so `@v0.1.12` works.

### Added

- The GitHub Action takes a `policy` file, such as `.orinyx.yml`, with your team's own rules: how
  many records may be skipped, how few claims may be checked, how many may abstain, and which
  knowledge-base version is expected. A policy can only make the step stricter. A run with nothing
  flagged that breaks a rule exits 4, and the summary shows each rule and the file's SHA-256. See
  [Release policy file](docs/QUICKSTART.md#release-policy-file).
- The GitHub Action takes a `baseline`, the JSON report of an earlier check, and its summary lists
  the claims whose verdict changed since, after any change of the evaluator's own versions. It
  never changes the exit code. See
  [Compare with a baseline](docs/QUICKSTART.md#compare-with-a-baseline).

### Changed

- The MCP tools `verify_medications`, `verify_order_text` and `get_verification` also return the
  API's result as structured content, beside the same readable table, and declare its output
  schema. The table's text is unchanged. If the API's answer holds text that is not valid Unicode,
  the tool returns the table with an error in place of the structured content.
- `orinyx observe` prints a file name on one line, with its control characters escaped, so a file
  name can no longer add or change lines in the output.

The exit codes and `--json` output of the `orinyx` command are unchanged.

## [0.1.11] - 2026-12-23

### Added

- A GitHub Action, `uses: lexthirteen-ai/orinyx-mcp@v0.1.11`, for existing key holders. It runs
  `orinyx observe` or `orinyx verify` in a workflow, writes a summary with the count of each
  verdict and every flagged row with its citation, uploads the JSON report, and exits with the
  command's own code, or 1 when the check did not fully happen. See the
  [CI recipe](docs/QUICKSTART.md#ci-recipe).

### Changed

- `orinyx verify` now runs the identifier screen that `orinyx observe` already ran: a claim that
  looks like it holds a patient identifier refuses the whole file before anything is sent, and
  exits 1. Until now the claims were sent and the API refused them. The message names the claim
  number and the pattern, never the text. Every field of a claim is read, also one the API would
  ignore, because it is sent too.
- Both commands also screen the tool name and version, and `orinyx observe` reads each order with
  its control characters dropped and its white space collapsed, as well as written.

## [0.1.10] - 2026-12-18

### Added

- An Arena tool, `watch_arena_battle`, opens a watch-only window on one of your battles, or on
  your list of battles, in a chat app that supports MCP Apps. The window only reads, never starts,
  answers or changes a battle, and keeps challenge text hidden until you press "Show challenge".
  Where no window opens, the tool answers in text. Like the other Arena tools, it is off unless
  `ORINYX_ARENA_ENABLED=true`. See
  [Watch a battle in the chat](docs/arena-integration.md#watch-a-battle-in-the-chat).

## [0.1.9] - 2026-12-18

### Added

- The Arena tools can start every Season Zero challenge: the case files EGH-001 to EGH-005 with
  context `source`, and the missions EGM-001 to EGM-003 with context `mission`. A rematch works for
  any of them.
- Two Arena tools: `list_arena_challenges` lists the Season Zero challenges and whether your
  account has played each one, and `call_arena_mission_tool` lists, searches and opens a mission's
  synthetic documents before you answer it. Like the other Arena tools, they are off unless
  `ORINYX_ARENA_ENABLED=true`.

## [0.1.8] - 2026-12-15

### Added

- Two read-only Arena tools: `list_arena_battles` lists the battles your account can access, and
  `get_arena_battle_events` reads one battle's events in order. Like the other Arena tools, they
  are off unless `ORINYX_ARENA_ENABLED=true`. See
  [Arena tools](docs/arena-integration.md#follow-a-battle).

### Changed

- The package author and the LICENSE copyright line now name Orinyx Inc.

## [0.1.7] - 2026-12-13

### Changed

- Verifying free-text orders now shows a medication identity row for each order beside its dose,
  route and frequency rows, with how the name was matched and its citation: the FDA label's SPL
  set ID and effective date. Saved runs show it the same way.
- The package author is now listed as Orinyx.
- The README, quickstart and troubleshooting page no longer describe creating your own API key.
  API access with a key is a paid product and is not open yet; sign up at
  [orinyx.io/developers](https://orinyx.io/developers) to hear when it opens. For a live check,
  use the hosted connector or `orinyx login`.
- The welcome-email step describes the set-password link as it works today: it keeps working
  until you set a password or it expires, two days after it was sent.
- The hosted connector section says that your client registers itself and that Orinyx does not
  issue client IDs or client secrets. The troubleshooting page has a row for a client that asks
  for one.

### Fixed

- With `ORINYX_API_KEY` set and `ORINYX_API_URL` unset, `orinyx-mcp stdio` and the `orinyx`
  commands now use the default API, `https://orinyx-api.fly.dev`, as a saved login already did.
  Before, they stopped with `Set ORINYX_API_URL and ORINYX_API_KEY in the environment.`, which
  did not match the MCP Registry entry's note that the URL can be left unset.
- A not-verified (abstain) row now shows its citation when the API returns one, in the MCP
  table and in the `orinyx` commands' plain text. Before, it showed its reason without the
  source. The row is still not verified; the citation names the source behind the reason.
- A backslash typed straight before a pipe can no longer break a row of the MCP results
  table. Before, such text could push a row's cells out of their columns, so a not-verified
  row could read as supported in the table. The counts above the table and the warnings
  under it were not affected.

## [0.1.6] - 2026-11-23

The tools, verdicts and API client are unchanged from 0.1.5.

### Added

- The MCP Registry `mcp-name` marker in the README, so this PyPI release can be listed in the
  MCP Registry with a local stdio install beside the hosted connector.
- An [evaluation methodology page](docs/METHODOLOGY.md).
- One [reference example](examples/first-run/README.md) with expected results, captured on
  the Orinyx API 0.4.0.
- A Feedback section in the README.
- On a terminal, `orinyx -h` opens with a banner. Set `ORINYX_NO_BANNER` or pass
  `--no-banner` to turn it off.

### Changed

- The README's first screen walks through a first verification and names `orinyx login` as a
  CLI credential.
- The UTI-001 clinical-suite docs and shipped test fixtures no longer carry private engine
  detail or internal notes. Each evidence entry now says what its source is cited for and
  leaves regimens, doses and thresholds to the source. No fixture, check or expected outcome
  changed.

## [0.1.5] - 2026-11-15

### Added

- `orinyx login`, `logout`, and `status`: browser OAuth with native keychain storage,
  rotating refresh, and CLI/stdio credential resolution. Verification and Arena are included
  according to account permissions; exams remain excluded. Explicit environment keys win.

- Tag-driven PyPI publishing through GitHub OIDC and the protected `pypi` environment.
  The workflow tests and builds the package, requires a matching version tag, and publishes
  only the resulting wheel and source distribution without a long-lived PyPI token.
- [Local package/stdio setup and CLI examples](README.md#installation), alongside the engine's
  session-only self-serve key flow. The engine must be deployed first;
  developer keys carry only `verify:read` and `verify:write` and expire within 90 days.
  An account can have at most two active keys; a revoked or expired key does not count.

- Every tool now has a human-readable title and MCP behaviour hints in `tools/list`
  (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), set from what each
  call does on the Orinyx API. The reads and lookups are read-only. `finish_exam` is marked
  destructive, since it closes a sitting for good. The verifications and exports are
  additive and not idempotent, since each adds a run or an audit-chain entry. Tool names,
  input schemas and descriptions are unchanged.
- Nine new tests hold rules the code already followed, so a later change cannot loosen them
  unnoticed: which credential a request carries, what the sign-in callback refuses, what the
  CLI accepts from the token endpoint, the sign-in metadata and the keychain, the lock that
  keeps sign-in renewals apart, the two scope lists, the credential module's imports, and the
  match between the release manifest and the tracked files.

### Changed

- Onboarding docs: the README includes the welcome-email password step before connecting,
  the README and Quickstart include help for a missing email, and troubleshooting correctly
  permits developer FDA reference lookups. The README notes that the hosted connector's running
  build can differ from the latest repository release.
- Packaging for PyPI: the package metadata is complete (authors, keywords, classifiers and
  project URLs), dependency ranges stop before the next major version, the build backend has
  a bounded range, the source distribution holds a reviewed list of files, and the README's
  links and logo are absolute so they work on the PyPI page. The lowest allowed versions rise
  to `httpx` 0.28, `pydantic` 2.12, `starlette` 1.3.1 and `uvicorn` 0.31.1.
- Before it sends orders, `orinyx observe` asks the Orinyx API for the current identifier
  screen. If the API serves a different list, `observe` screens with that list. If the API
  says its screen differs but does not send it, `observe` refuses rather than screen with a
  stale list. If the API does not serve the list or cannot answer, the local copy is used; a
  failed request is logged.
- On the first tool call, the MCP server checks its copies of the label sections and the
  identifier screen against the API's, in the background, when the API serves those lists. A
  difference is logged. The API does not serve them yet, so for now the local copies are used.

### Fixed

- Reports no longer obey characters inside the text they show. In what `orinyx verify` and
  `orinyx get` print, and in the tables the MCP tools return, a line break or tab inside a
  claim, an explanation or a citation is shown as one space, and a control, format or
  bidirectional character is shown as an escape such as `\x1b` or `\u202e`. Before this, an
  AI tool under test could write an order that added lines of its own to the report, or hid
  part of it on a terminal. Exit codes and `--json` output are unchanged, and text made of
  ordinary characters and single spaces prints exactly as before.
- The HTTP app keeps an explicitly supplied client pool even when it is empty. Previously,
  an empty pool was treated as missing and replaced by the default, discarding its custom
  transport and idle-client limit. Omitting the pool or passing `None` still selects the
  default; the selected pool is closed when the app shuts down.
- The network server refuses to start when `MCP_PUBLIC_URL` contains a username or password,
  which it would otherwise publish in its protected-resource document and in the challenge of
  every 401.
- The network server refuses to start when `ORINYX_HOP_SECRET` cannot be sent as an HTTP header
  (a line break or a NUL inside it, or a space or tab at either end), instead of starting,
  reporting healthy and then refusing every caller.
- Running the tests can no longer read, refresh or use a sign-in saved by `orinyx login`: the
  test suite now blocks the OS keychain in its own process and in the child processes it
  starts, and refuses any connection that leaves the machine.
- `requirements.lock` pins `opentelemetry-api` 1.45.2 (was 1.45.1), the release that fixes
  GHSA-mf5v-w3w3-f6cg (CVE-2026-126360), slow parsing of a crafted `traceparent`. A new test
  fails if the pin falls below 1.45.2. The package's own dependency ranges are unchanged.

## [0.1.4] - 2026-11-05

### Changed

- Developer accounts can use the five FDA reference lookups: `find_fda_label`,
  `read_fda_label_section`, `find_otc_monographs`, `get_otc_monograph` and
  `read_otc_monograph_section`. `start_a_test` lists them under LOOK SOMETHING UP for a
  developer account. They return reference text, not a verdict, and are not charged against
  the monthly checks of the free plan. On a label lookup the reply says how the name was
  matched, and a formulation or salt Orinyx stripped from the name is shown as a caution.
- Still staff-only: a label's version history and diff, a monograph's version history and its
  separate orders listing, and a regulatory document's content. Product (vendor) accounts are still refused
  every lookup. The change is in the Orinyx API; tool names and input schemas are unchanged.

## [0.1.3] - 2026-11-05

### Added

- Every result row names the Orinyx check that produced it (beta). When Orinyx sends a run's
  `checks` list, the tool text of `verify_order_text`, `verify_medications` and
  `get_verification`, and the `orinyx verify` text output, carry a block headed
  "Checks (beta release candidates; Orinyx names the check behind each row):". It names each
  check by the label Orinyx sends, with the rows it produced and its own counts (flagged,
  unreadable, supported, not verified); unreadable rows are never counted as flagged. The
  block follows the existing output, so the earlier lines are unchanged and `Run id:` is
  still the last line of tool text. A run without `checks` renders as in 0.1.2.
- Install docs: a new `docs/TROUBLESHOOTING.md`, a "Supported environments" section in the
  README and an "Official package" section in SECURITY.md. The README and SECURITY.md name
  the only official package, `orinyx-mcp`, published only from
  `github.com/lexthirteen-ai/orinyx-mcp`.
- `orinyx-mcp stdio` starts the stdio MCP server, the same server as `python -m orinyx_mcp`,
  and `orinyx-mcp --version` prints the installed version.

### Changed

- The server instructions say every result row names the Orinyx check that produced it
  (Medication Claims, Semantic Mapping or Source Evidence), and that these checks are beta
  release candidates, not production-ready, each deciding with deterministic rules only. The
  descriptions of `verify_medications`, `verify_order_text` and `get_verification` say each
  row names the check that produced it (beta). Tool names and input schemas are unchanged.
- Install docs: the README's Installation section puts the hosted connector first as the
  self-serve path, with Claude Code, Claude Desktop and Cursor steps, and says the stdio
  server, the CLI and CI need a key issued by Orinyx. Every example that holds a key warns
  never to commit a client config file that holds one.
- `orinyx-mcp` with any argument other than `stdio` or `--version` (for example
  `orinyx-mcp serve`) now exits 1 with a usage line instead of starting the network server.
  `orinyx-mcp` with no argument is still the network server, unchanged.

## [0.1.2] - 2026-11-03

### Changed

- Docs (2026-11-03): repository links now use `lexthirteen-ai/orinyx-mcp`; restored two
  disclosures a tidy edit had dropped (the IV acetaminophen fix does not cover CDS Hooks,
  telehealth or transcript extraction; the smoke test's IV step covers `IV` only); the
  Acknowledgements say the optional models are not enabled on the hosted service.

## [0.1.1] - 2026-11-02

### Added

- The not-for-clinical-use statement opens the server instructions and every tool description,
  the README's first screen and the release notes; tests pin the exact text.

### Changed

- `verify_medications`'s description asks for one patient's medications per call, and says
  that when the call states one route for a drug, that route is carried onto the drug's
  frequency claims that state none. Nothing is carried for a drug whose claims state two
  routes or one Orinyx cannot read, or whose drug name names a different route. The tool name
  and input schema are unchanged.
- The IV acetaminophen known limit: oral-label frequency is fixed on the orders path and on
  `verify_medications` structured runs; not CDS Hooks, telehealth or transcript extraction;
  IVP is not read as a route. Its disclosed limits are
  listed with it. See
  [Known limits](docs/RELEASE_NOTES_2026-11-02.md#known-limits).
- The release notes are dated with the publication date (`docs/RELEASE_NOTES_2026-11-02.md`)
  and name orinyx-mcp 0.1.1. A new known limit says that a NOT VERIFIED row shows no
  citation, even when Orinyx's result names a specific label.

## [0.1.0] - 2026-10-29

Limited testing release of the hosted connector `https://orinyx-mcp.fly.dev/mcp`, with
orinyx-mcp 0.1.0 and Orinyx engine 0.3.1. Synthetic data only. The current release notes,
which cover 0.1.0 and 0.1.1 and list every known limit, are in
[docs/RELEASE_NOTES_2026-11-02.md](docs/RELEASE_NOTES_2026-11-02.md).

### Added

- **Orders as written** (`verify_order_text`): each order is split into a dose, a route and a
  frequency claim, with no language model, and each is checked against FDA label text or an
  FDA OTC monograph. One drug per order; up to 50 orders of 500 characters per request.
- **Structured claims** (`verify_medications`) of nine claim types, one claim type per claim.
- **Interactions within a request** (`check_interactions: true` on either tool), checked
  against the labels' own Drug Interactions text.
- **Run read-backs:** `get_verification`, `get_accuracy` and `export_verification` (CSV, PDF
  or a report). Every run is stored in an audit record under your account, and audit records
  cannot be deleted.
- **Four results per claim:** FLAGGED (with a severity), SUPPORTED, NOT VERIFIED (abstain) and
  UNREADABLE. Each supported or flagged row cites the label section or monograph paragraph it
  was judged against. A supported row is not a safety clearance, and an abstain is unchecked,
  never passing. Orinyx flags; the clinician decides.
- **Free plan:** 200 checks per calendar month (UTC), one account per sign-up. One call to
  `verify_order_text` or `verify_medications` is one check; lookups and read-backs do not
  count.
- **A refused key says so:** when the API refuses the key or sign-in itself (401),
  `start_a_test` answers with a short message saying it was refused and what to check, instead
  of the menu of tests.

### Not in this release

- Exams are not self-serve: they are for product accounts that Orinyx registers.
- Label and monograph lookups are for staff accounts and are refused for a developer account.
- The dashboard is for staff accounts.

### Known limits

Known gaps in the knowledge base and the checks, among them nitrofurantoin (route only), no IV
acetaminophen daily ceiling, weight- and age-conditional maxima not compared, one label per
drug, and combination products. Most show up as a NOT VERIFIED row, a refused order or a daily
total that was not checked, so a missing flag is never evidence that an order is safe. See
[Known limits](docs/RELEASE_NOTES_2026-11-02.md#known-limits).

[Unreleased]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.13...HEAD
[0.1.13]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.12...v0.1.13
[0.1.12]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.11...v0.1.12
[0.1.11]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.10...v0.1.11
[0.1.10]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.9...v0.1.10
[0.1.9]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.8...v0.1.9
[0.1.8]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.7...v0.1.8
[0.1.7]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/lexthirteen-ai/orinyx-mcp/compare/v0.1.1...v0.1.2
[0.1.1]: docs/RELEASE_NOTES_2026-11-02.md
