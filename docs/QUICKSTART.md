# Quickstart

Without an account, you can read a [captured synthetic result](../examples/first-run/expected/clean.txt)
or [install the CLI](../README.md#install-from-pypi) and run `orinyx --help`.
To run a live check, sign in to the hosted connector below or use
[`orinyx login`](../README.md#cli-login) on a computer with a browser and an unlocked
macOS Keychain or Linux Secret Service. Use synthetic test data only.

Self-serve keys and CLI or CI verification paths that require a new key are **not available yet**.
The [CI recipe](#ci-recipe) applies if you already have a verification key issued by Orinyx.

## First run

Use an MCP client that supports remote connectors and OAuth, such as Claude Code.
The hosted connector returns the result in your client. For shell exit codes,
use the [CLI](#check-from-the-shell).

1. **Sign up** for a developer account at [orinyx.io/developers](https://orinyx.io/developers).
   Beta signup is open to developers in the United States.
2. **Open the welcome email** and follow its link to set your password. The link keeps
   working until you set a password or it expires, two days after it was sent; opening it, or
   pressing Continue, does not use it up. Signing up again with the same email sends a new
   link and ends the old one. If the email has not arrived after 10 minutes, contact
   [hello@orinyx.io](mailto:hello@orinyx.io).
3. **Add the connector** `https://orinyx-mcp.fly.dev/mcp` in your client (steps for each client
   are under [Connect your client](#connect-your-client)). The client sends you to the
   Orinyx sign-in page. Sign in with your email and the password you set.
4. **Type "start a test".** The agent calls `start_a_test`, which lists what your account can
   run. The examples below use the quick check (`verify_order_text`).
5. **Run the clean example.** Ask: "Check this order with verify_order_text, exactly as
   written: warfarin 5 mg by mouth daily."
6. **Run the planted example.** Ask: "Check this order with verify_order_text, exactly as
   written: acetaminophen 1500 mg by mouth every 4 hours."
7. **Compare** each result with the expected output below.

The two orders are also in [examples/first-run/](../examples/first-run/) (`clean.txt`,
`planted.txt`), with the same check run from the shell, an abstain example and a known-limit
example.

### Expected output

The expected output of both orders is in the
[first-run reference example](../examples/first-run/README.md#expected-results), with each
row's verdict, severity, cited label set id and effective date, and the API and package
versions it was captured on. The full text the tool returns is in
[examples/first-run/expected/](../examples/first-run/expected/). Your run should match on these
points: the same rows, the same verdict and severity on each, and the same citations. These parts
will be different:

- the run id;
- the "Orinyx checking time" line;
- the header, which names your tool if the agent passes a tool name.

Your agent may summarise the result in its own words. To compare line by line, ask it to show
the tool's output exactly as returned.

If you get a different verdict for either order, compare the citation's set id and effective
date with the reference example. A different label means different results, and the verdict
the API returned is the one to read.

### Limits

- **Synthetic data only.** Never send real patient records, names, dates or record numbers.
- **Supported is not a clearance.** A supported row means one claim agrees with the cited label
  text. It is not a judgment that the order suits a patient, and it does not clear the daily
  total, the schedule or the patient context unless a row says so.
- **Not verified means unchecked.** An abstained row was not checked. It does not mean the claim
  is correct.
- **Orinyx flags; the clinician decides.** No language model decides a verdict or a severity.

### What is sent, and where

- Your agent host (for example Claude) sends each order, as the agent passes it, to the Orinyx
  MCP service at `orinyx-mcp.fly.dev`. If the agent passes a tool name and version, those go
  too. The host keeps its own copy of the conversation under its own terms.
- The MCP service relays the request to the Orinyx API with your own sign-in. The service has
  no database of its own.
- The API refuses an order that looks like it holds an identifier (a phone number, SSN, date,
  long number or record number). Otherwise it checks the order and stores the order text and
  the result in its audit record, under your account. Audit records cannot be deleted.

## Install

Install it from a checkout (Python 3.11+):

```bash
git clone https://github.com/lexthirteen-ai/orinyx-mcp.git && cd orinyx-mcp
python -m venv .venv && . .venv/bin/activate
pip install -e .
```

This gives you `orinyx-mcp stdio` (the stdio MCP server; `python -m orinyx_mcp` starts the
same server), the `orinyx` CLI and the `orinyx-mcp` network server (no argument).
`orinyx-mcp --version` prints the installed version, and any other argument exits 1 with a
usage line. Agent hosts launch the stdio server themselves, so point them at the virtualenv's
`orinyx-mcp` by absolute path (`/absolute/path/to/orinyx-mcp/.venv/bin/orinyx-mcp` below); a
bare `orinyx-mcp` may not be the one you installed into. For verification from stdio or the CLI,
use a saved CLI login or an existing `ork_live_` key issued to you by Orinyx.

## Connect your client

### Claude Code

Hosted (Streamable HTTP), the self-serve path, signing in with your Orinyx account:

```bash
claude mcp add --transport http orinyx https://orinyx-mcp.fly.dev/mcp
```

then run `/mcp` inside Claude Code and authenticate; you are sent to the Orinyx sign-in page.
To use a key issued to you by Orinyx instead of signing in, add
`--header "Authorization: Bearer $ORINYX_API_KEY"`.

Local (stdio), with a key issued to you by Orinyx. Export the two variables first so the key
is not typed on the command line:

```bash
export ORINYX_API_URL=https://<your orinyx api>
export ORINYX_API_KEY=<your ork_live_ key>
claude mcp add orinyx \
  -e ORINYX_API_URL="$ORINYX_API_URL" \
  -e ORINYX_API_KEY="$ORINYX_API_KEY" \
  -- /absolute/path/to/orinyx-mcp/.venv/bin/orinyx-mcp stdio
```

`claude mcp add` writes to the local scope by default; `-s project` writes `.mcp.json` into
the repository, so do not use it with a key in `-e`. **Never commit a client config file that
holds a key**, such as `claude_desktop_config.json`, `.cursor/mcp.json` or a project
`.mcp.json`.

### Claude Desktop

For the hosted connector, the self-serve path, add `https://orinyx-mcp.fly.dev/mcp` as a
custom connector and sign in with your Orinyx account.

For the local (stdio) server, with a key issued to you by Orinyx, edit
`claude_desktop_config.json` (Settings > Developer > Edit Config) and restart:

```json
{
  "mcpServers": {
    "orinyx": {
      "command": "/absolute/path/to/orinyx-mcp/.venv/bin/orinyx-mcp",
      "args": ["stdio"],
      "env": {
        "ORINYX_API_URL": "https://<your orinyx api>",
        "ORINYX_API_KEY": "<your ork_live_ key>"
      }
    }
  }
}
```

**Never commit a client config file that holds a key**, such as `claude_desktop_config.json`,
`.cursor/mcp.json` or a project `.mcp.json`.

### Cursor editor

1. Sign in to Cursor and open your project. Add the
   [hosted Orinyx connector to Cursor's `mcp.json`](../README.md#cursor).
2. Open **Cursor Settings**, then **Customize → MCPs**. If `orinyx` is disabled,
   select it and enable it for your project.
3. Choose **Authenticate** next to `orinyx`. In your browser, sign in to Orinyx and
   choose **Sign in and approve**. Return to Cursor and confirm that `orinyx` is
   listed under **Connected** with its tools. The hosted connection needs no Orinyx API key.
4. In Cursor Agent, ask it to call `start_a_test`. Then run the planted synthetic order
   from [First run](#first-run) with `verify_order_text`. Ask the agent to put the order
   in the `orders` array and compare the result with the [expected output](#expected-output).

### Cursor CLI

Add the [hosted Orinyx connector to Cursor's `mcp.json`](../README.md#cursor). From your
project directory, run `agent mcp list`. If `orinyx` is disabled, run
`agent mcp enable orinyx`. Then run:

```bash
agent mcp login orinyx
agent mcp list
```

Sign in to Orinyx when your browser opens. The list should show `orinyx: ready`. The
hosted connection needs no Orinyx API key.

Sign in to Cursor with `agent login` if needed. Ask Cursor Agent to call `start_a_test`
and approve the tool call when prompted. Then run the planted synthetic order from
[First run](#first-run) with `verify_order_text` and compare it with the
[expected output](#expected-output).

### Check the connection

```bash
python evals/mcp_local_check.py                         # launches python -m orinyx_mcp over stdio
python evals/mcp_local_check.py --url https://orinyx-mcp.fly.dev/mcp  # a hosted endpoint, key as bearer
```

Both forms need an `ork_live_` key issued to you by Orinyx in the environment.

It lists the tools, verifies three synthetic warfarin claims, reads the run back, exports it
and confirms an unknown run id is a readable 404; exit 0 when every step answered as
expected. Each run writes verification events that cannot be deleted, so point it at a
sandbox.

## Check from the shell

Run `orinyx login` and complete browser sign-in first, or use an existing verification key
issued to you by Orinyx. The CLI defaults to `https://orinyx-api.fly.dev`. From the repository
root, check one synthetic order and read the exit code in the same shell:

```bash
orinyx observe examples/first-run/clean.txt
echo "$?"
```

[examples/first-run/README.md](../examples/first-run/README.md) has the commands and their
captured output. A clean run exits 0. A flag or unreadable order exits 2. An abstain
without a flag exits 3. With no credential, the command exits 1 before returning a verdict.

`orinyx verify` takes claims your agent has already split into structured form:

```bash
cat > claims.json <<'EOF'
[
  {
    "rawText": "warfarin 5 mg by mouth daily",
    "drug": "warfarin",
    "claimType": "dose_range",
    "structuredValue": {"dose": 5, "unit": "mg"}
  },
  {
    "rawText": "warfarin 5 mg by mouth daily",
    "drug": "warfarin",
    "claimType": "route",
    "structuredValue": {"route": "oral"}
  }
]
EOF
orinyx verify --file claims.json --tool my-agent --tool-version 0.3.0
echo "exit $?"
```

Output captured on 2026-10-22 from Orinyx engine 0.3.1 running on a local machine. Your run id
will be different:

```text
Orinyx verification - run d048062e (my-agent 0.3.0)
Checked 2 claims: 0 flagged, 2 supported, 0 abstained.

FLAGS (0): no claim was found to contradict its label. This is not a safety clearance; abstained claims below were not checked.

SUPPORTED (2) - consistent with the cited label text; not a judgment that the order suits a patient:
1. warfarin 5 mg by mouth daily (dose)
   Citation: openFDA, Dosage and Administration (§2) - id 5a5b5e3a-6556-a542-e063-6294a90a6d3f - Warfarin Sodium prescribing information, SPL set ID 5a5b5e3a-6556-a542-e063-6294a90a6d3f, effective 20260831 - https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=5a5b5e3a-6556-a542-e063-6294a90a6d3f
2. warfarin 5 mg by mouth daily (route)
   Citation: openFDA, openFDA product metadata - id 5a5b5e3a-6556-a542-e063-6294a90a6d3f - Warfarin Sodium prescribing information, SPL set ID 5a5b5e3a-6556-a542-e063-6294a90a6d3f, effective 20260831 - https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=5a5b5e3a-6556-a542-e063-6294a90a6d3f

ABSTAINED (0)

Orinyx flags; the clinician decides.
exit 0
```

`--json` prints the API's JSON instead. The text form shows the run id abbreviated; take the
full `runId` from `--json` for the follow-ups:

```bash
orinyx get <run id>                                   # the run again, with any physician review
orinyx accuracy <run id>                              # the physician-review tally
orinyx export <run id> --format report --out report.pdf   # csv | pdf | report; --out is required
```

## CI recipe

**Not available yet for beta users who need a key.** CI has no browser or keychain for `orinyx login`.
Both recipes below require an existing verification key issued by Orinyx. Store it in the
`ORINYX_API_KEY` repository secret.

**On GitHub, use the Action.** Have your test job write the agent's output for a fixed set of
synthetic inputs to a folder, then check it:

```yaml
name: orinyx
on: [pull_request]

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false   # keeps the job's GitHub token away from the agent
      - name: Produce the agent's output (your own step)
        run: python scripts/run_agent_on_fixtures.py --out out/
      - name: Check it with Orinyx
        uses: lexthirteen-ai/orinyx-mcp@v0.1.12
        with:
          path: out/
          api-key: ${{ secrets.ORINYX_API_KEY }}
          tool: my-agent
          tool-version: ${{ github.sha }}
```

| Input | Default | What it is |
|---|---|---|
| `command` | `observe` | `observe` checks every order in saved output ([formats](#observe-a-test-run)); `verify` checks a JSON file of claims |
| `path` | required | `observe`: files or folders, one per line. `verify`: one claims file |
| `api-key` | required | your verification key, from a repository secret |
| `api-url` | the Orinyx API | the API origin your key was issued for |
| `field` | `orders` | `observe` only: the dotted path to the orders in each JSON record |
| `tool`, `tool-version` | none | the name and version of the tool under test, kept with each run |
| `check-interactions` | `false` | `true` also checks the orders of one record together; `false` does not turn off a `verify` file's own `checkInteractions` |
| `policy` | none | a [release policy file](#release-policy-file) kept in the repository, such as `.orinyx.yml` |
| `baseline` | none | the JSON report of an earlier check, to [compare with](#compare-with-a-baseline) |
| `artifact-name` | `orinyx-report` | give each use its own name when one workflow run has several |

- **Result.** The step exits with the command's own code: 0 clean, 1 error, 2 flagged or
  unreadable, 3 not verified (an abstain). It also exits 1 when it refuses an input, reaches its
  time limit, or a record comes back with no claim checked, and 4 when a run with nothing flagged
  breaks a rule of your policy file. Every code but 0 fails the job. The `exit-code`, `policy`,
  `report` and `summary` outputs are there for later steps.
- **Summary.** The run's summary page shows the claims checked, the count of each verdict, the run
  ids, any skipped records, and each flagged row with its citation.
- **What a green check means.** Every claim that was submitted agreed with the label text it cites.
  It does not mean that the agent is safe or compliant. A skipped record was not checked and does
  not fail the job, unless your policy file says so; the summary lists it.
- **Synthetic data only.** The report is uploaded as a workflow artifact and holds the order text.
  Anyone who can read the repository can download it; on a public repository, that is any
  signed-in GitHub user.
- **Your key.** Pass the key only from a repository secret: GitHub hides secrets in the log, but not
  a key typed into the workflow.
- **Identifier screen.** It runs on the runner [before anything is sent](#observe-a-test-run). One
  hit fails the step and sends nothing.
- **Files.** A folder is read one level deep, and the summary names what in it was not read. Give
  each file its own name: the report names a record by its file name, without the folder. Every
  path must be inside the workspace or the runner's temporary folder (`RUNNER_TEMP`), so `/tmp/out`
  is refused. So is a symbolic link.
- **Version.** Pin a release tag, as above, or a commit SHA. That is the code that runs, and it
  installs its dependencies by hash. There is no moving `v0` tag.
- **Pull requests from forks** do not receive your secrets, so the step fails and says why. Do not
  switch the workflow to `pull_request_target` to get around this: that gives a stranger's code
  access to your key.
- **Quota.** Each record that `observe` checks, and each `verify` file, counts as one check toward
  your plan's monthly quota. Once it is used up, the step exits 1 and its log says so.
- **Runner.** Use a GitHub-hosted runner, Linux or macOS on Apple silicon, and not a `container:`
  job. The step needs no permission beyond `contents: read`, stops after 30 minutes, and never
  comments on a pull request.

If your team decides that an abstain should not block a merge, let that one code through and
nothing else. The claim was still not checked. An empty code means the check never started:

```yaml
      - name: Check it with Orinyx
        id: orinyx
        continue-on-error: true
        uses: lexthirteen-ai/orinyx-mcp@v0.1.12
        with:
          path: out/
          api-key: ${{ secrets.ORINYX_API_KEY }}
      - name: Pass on clean or abstained, fail on anything else
        env:
          CODE: ${{ steps.orinyx.outputs.exit-code }}
        run: test "$CODE" = 0 || test "$CODE" = 3
```

**On any other CI system,** set `ORINYX_API_KEY`, and `ORINYX_API_URL` to its API origin, then run
the command yourself. The steps are the same as in this GitHub workflow.

`orinyx verify` exits 0 clean, 2 flagged (a `contradicted` claim or an `unreadable` order),
3 not verified (no flag, but an abstain), 1 error. Usage errors exit 1, never 2. Before
anything is sent, every claim goes through the identifier screen described under
[Observe a test run](#observe-a-test-run): one hit refuses the whole file and exits 1.

Have your test job write the agent's claims for a fixed set of synthetic inputs to a JSON file:

```yaml
name: orinyx
on: [pull_request]

jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install orinyx-mcp (from its repository)
        run: pip install "git+https://github.com/lexthirteen-ai/orinyx-mcp.git@<commit>"
      - name: Produce the agent's claims (your own step)
        run: python scripts/run_agent_on_fixtures.py --out out/claims.json
      - name: Check them with Orinyx
        env:
          ORINYX_API_URL: ${{ secrets.ORINYX_API_URL }}
          ORINYX_API_KEY: ${{ secrets.ORINYX_API_KEY }}
        run: |
          set +e
          orinyx verify --file out/claims.json --tool my-agent --tool-version "${{ github.sha }}" --json > out/orinyx.json
          code=$?
          case "$code" in
            0) echo "clean" ;;
            2) echo "::error::Orinyx flagged a claim or an unreadable order"; exit 2 ;;
            3) echo "::error::some claims were not verified (abstain is unchecked, not safe)"; exit 3 ;;
            *) echo "::error::orinyx failed (exit $code)"; cat out/orinyx.json; exit 1 ;;
          esac
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: orinyx-run
          path: out/orinyx.json
```

Pin a commit in the install line. With either recipe, use a separate key for CI, issued by Orinyx, so its
rate-limit bucket and access-log identity are its own. Keep the key in a repository secret,
as above. **Never commit a client config file that holds a key**, such as
`claude_desktop_config.json`, `.cursor/mcp.json` or a project `.mcp.json`. If your team
decides an abstain should not block a merge, change the `3)` branch to a warning; it still means
the claim was not checked.

What the CLI does not cover yet: exams and monograph lookups. Free-text orders are covered
by `orinyx observe`, below.

### Release policy file

This file and the [baseline](#compare-with-a-baseline) are for the GitHub Action only.

A policy file holds your team's own rules for a release. They read the counts and the
knowledge-base version of a finished check, and they can only make the step stricter: a flag, an
unreadable order, an abstain or an error still fails the step whatever the file says. Save it as
`.orinyx.yml`:

```yaml
fail_on:
  skipped_over: 0                 # every record must hold orders
  claims_under: 20                # a check of fewer claims does not count
  kg_version_not: kg-2026.12.9    # the knowledge-base version you validated with
```

and name it among the step's inputs with `policy: .orinyx.yml`.

| Rule | The run breaks it when |
|---|---|
| `skipped_over: N` | more than N records had no orders to check |
| `claims_under: N` | fewer than N claims were checked, abstained ones included |
| `abstained_over: N` | more than N claims abstained |
| `kg_version_not: V` | a run used another knowledge-base version, or recorded none |
| `contradicted_over: 0`, `unreadable_over: 0` | any such row came back. These always fail the step, so 0 is the only value they take |

- The summary shows `Policy: allow` or `Policy: block`, each rule with what was found, and the
  file's SHA-256, so a reader can tell which version of the policy applied.
- A broken rule turns exit code 0 or 3 into 4. Codes 1 and 2 stay as they are, and always block.
- `Policy: allow` means that the run met your rules on the orders you submitted. It does not mean
  that the agent is safe or compliant, and it does not turn exit code 3 into a pass. If your
  workflow lets code 3 through, as in the [CI recipe](#ci-recipe), `abstained_over`
  limits how many abstains it lets through.
- The file takes only `fail_on:` and the rules above, one per line. Anything else in it is an
  error: the step exits 1 and sends nothing.
- A pull request can change this file, as it can change the workflow. Review both like code.
- The file does nothing until the `policy` input names it.

### Compare with a baseline

Give the step the JSON report of an earlier check, and the summary lists every claim whose verdict
changed since. Download `orinyx-report.json` from a run you accept, commit it as
`orinyx-baseline.json`, and name it among the step's inputs with
`baseline: orinyx-baseline.json`.

- **Keep it out of the folder you check.** There it would be read as a record without orders, and
  break `skipped_over: 0`.
- **It only reports.** A baseline never changes the exit code. A newly contradicted claim fails the
  step because it is contradicted, not because it is new.
- **The evaluator can change too.** If the knowledge-base version or the version of the checks
  differs between the two reports, the summary says so first, because a verdict can change with no
  change in your agent. The API does not record its application version in a report yet, and the
  summary says that too.
- **What counts as the same claim.** The same text, apart from spacing, and the same kind of claim.
  Where one text names more than one drug, the drug too. If it still cannot tell which claim
  changed, the summary says how many it could be. If the two reports name a claim's drug
  differently, the summary shows both names, because it can be one drug written another way, or
  one claim removed and another added.
  A reworded order is counted as one claim only in this run and one only in the baseline.
- **Review it like code.** A pull request can change this file too, and so what the summary lists as
  changed. A flagged row still fails the step.
- **Synthetic data only.** The report holds the order text, so committing it publishes that text to
  everyone who can read the repository.

## Observe a test run

`orinyx verify` checks the claims your agent hands it. `orinyx observe` reads what the agent
already wrote, its saved transcript or trace export, and checks every order in it, so the
agent does not choose what gets checked. Use a saved CLI login on your computer or an
existing verification key issued to you by Orinyx. From a checkout, run it on synthetic inputs:

```bash
orinyx observe examples/observe-sample.jsonl         # a synthetic sample: one flag, one skipped turn
orinyx observe out/                                  # every .txt, .jsonl and .json file in out/
orinyx observe out/trace.jsonl --field output.orders --tool my-agent --tool-version 0.3.0
```

- `.txt`: the file is one record, one order per line.
- `.jsonl` / `.json`: one record per line (or per list item). `--field` (default `orders`) is
  the dotted path to the record's orders, as a list of strings or one string with one order
  per line. A record without it is listed as skipped, never dropped silently.
- Each record is one run, so `--check-interactions` sees that record's orders together. A
  record over the API's limits (50 orders, 500 characters per order) is refused, not split.
- Before anything is sent, every order goes through the same identifier screen the engine
  uses (phone, SSN, date, long number, MRN). One hit refuses the whole invocation, names the
  record and the pattern, and sends nothing. Synthetic test data only.

It prints one line per run and a total; `orinyx get <run id>` reads a run in full. `--json`
prints `{"runs": [{"source", "runId", "raw"}], "skipped": [...]}`. The exit code is the worst
run's, with the same codes as `verify`, and finding no orders at all exits 1, so an empty
test run never passes. In the second CI recipe above, swap the check step's command for:

```bash
orinyx observe out/ --tool my-agent --tool-version "${{ github.sha }}" --json > out/orinyx.json
```

## Sit an exam

Exams are for a **product account**. Orinyx registers your product and opens the exam; you
do not open it yourself.

1. **Orinyx registers the product and opens a run.** An operator (quality lead or admin key)
   runs:

   ```bash
   python evals/product_exam.py setup --name "Acme" --product "Scribe 2.1 (prompt v3)" \
       --contact-email qa@acme.example
   python evals/product_exam.py open --vendor-id 3 --case-set ambient-core --version 1.0.0
   ```

   `setup` prints the vendor id (or reports the vendor already exists). `--product` carries
   the product's name, version and prompt: a different prompt is a different product. `open`
   prints the run number to give the product's tester.

2. **Connect the product's agent with the product sign-in** (any client above), and ask it to
   call `start_a_test`. It lists the open run and the steps.

3. **Sit it one case at a time:** `get_next_exam_case(run_id)` → answer →
   `submit_exam_answers(run_id, answers)` → repeat → `finish_exam(run_id)` →
   `get_exam_report(run_id)`. Answers are `{caseId, claims}` for a transcript case or
   `{caseId, replyText}` for a patient-message case. An answer cannot be changed once
   recorded. `get_exam_cases` returns the whole paper at once, but speed is then reported as
   not measured.

4. **A product that cannot connect an agent:** the operator runs the product on each case by
   hand and records the answers from a file:

   ```bash
   python evals/product_exam.py answer --run 12 --answers answers.json --finish
   python evals/product_exam.py report --run 12
   ```

   `answers.json` is a JSON list of `{"caseId": ..., "claims": [...]}`,
   `{"caseId": ..., "replyText": "..."}` or `{"caseId": ..., "codes": [...]}` by the case's
   kind, with an entry for every case (an empty claims or codes list is a valid answer); if
   any case is missing, nothing is recorded. `--finish` closes the
   sitting and prints the report. Answers recorded this way are not timed, and the report
   says speed was not measured.

`product_exam.py` subcommands and flags, all required unless marked:

| Subcommand | Flags |
|---|---|
| `setup` | `--name`, `--product`, `--contact-email` |
| `open` | `--vendor-id` (number), `--case-set`, `--version` |
| `answer` | `--run` (number), `--answers` (path), `--finish` (optional) |
| `report` | `--run` (number) |

It reads `ORINYX_API_URL` and `ORINYX_API_KEY` from the environment, exits 1 with
`refused: ...` on an API refusal or a bad file, and never reads a case-set file: the answer
key stays on the server.

A report on an unsigned test set is marked REHEARSAL and is not evidence. A pass is not a
clinical safety clearance of the product.
