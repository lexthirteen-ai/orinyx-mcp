# Troubleshooting

## Local CLI login

`orinyx login` requires a native macOS Keychain or Linux
Secret Service session. A locked or unavailable keychain fails closed; unlock it in
your desktop session and retry. There is no plaintext fallback. On headless Linux/CI,
verification requires an existing API key in `ORINYX_API_KEY`. API keys always win
over saved login; unset the key to select your login. Do not paste keys into command flags.

For `--no-browser`, open the displayed authorization URL on the same computer as the
CLI, within three minutes. SSH forwarding/device codes are not supported. Declined or
timed-out consent can be retried; commands never open a browser implicitly. After a
revoked, uncertain, or expired refresh, run `orinyx logout` then `orinyx login` again.
An offline logout removes local credentials but warns that server revocation is unconfirmed;
invalidate remaining grants by ending your account sessions. Use the same API origin as
login for status/logout; a different origin is intentionally a separate credential.

Arena also needs server enablement, tester eligibility, and `ORINYX_ARENA_ENABLED=true`
locally. Login does not grant exams or bypass Arena gates. `orinyx status --json` shows
credential source and scopes, never bearer tokens. Never attach keychain exports to an issue.

Each row is a symptom you may see, its usual cause and the fix. Setup steps are in the
README's [Installation](../README.md#installation) section and in
[QUICKSTART.md](QUICKSTART.md). Synthetic data only throughout.

The hosted connector `https://orinyx-mcp.fly.dev/mcp` is the self-serve path: you sign in with
your Orinyx account and need no key. Local CLI/stdio support login;
CI and explicit key-based use need an existing `ork_live_` key issued by Orinyx.
[Self-serve keys](../README.md#get-an-api-key) and CI verification for users who need
a key are **not available yet**.

| Symptom | Cause | Fix |
|---|---|---|
| `Set ORINYX_API_URL and ORINYX_API_KEY in the environment.` | The CLI or stdio server has no usable credential | On your computer, run `orinyx login` with an unlocked OS keychain. For a CI job with an existing key, supply the key and its API origin through the job environment as in the [CI recipe](QUICKSTART.md#ci-recipe) |
| `orinyx-mcp` stops with `Set MCP_PUBLIC_URL and ORINYX_API_URL` | You started the network server | For a local client use `orinyx-mcp stdio` (from 0.1.3) or `python -m orinyx_mcp` |
| `ORINYX_API_URL must use https (plain http only for localhost).` | The URL is plain http | Use the API's https address (the hosted API is `https://orinyx-api.fly.dev`) |
| 401 `Invalid or revoked API key.` | The key is wrong, expired or revoked | Check the API origin and contact the operator who issued the key. For interactive use, unset `ORINYX_API_KEY` and run `orinyx login`, or sign in to the hosted connector |
| 403 `... does not cover this surface` | The tool is not for your account type (for example exam tools on a developer account, or verification and lookup tools on a product account) | Call `start_a_test`: it lists what your account can run. Developer accounts can use the five FDA reference lookups described below |
| 429 `quota_exceeded` | The org's monthly checks are used up (free plan: 200) | Wait for the UTC month to reset (see `Retry-After`) or ask Orinyx about a plan |
| 429 `arena_quota_exceeded` | This account used its daily Arena start/rematch or answer quota | The tool error names the limit and its reset at 00:00 UTC. Use the same request ID to replay a previously accepted request |
| The hosted sign-in loops or is refused | Your account's password may not be set | Open the welcome email and follow its set-password link (`/oauth/invite`). It works until you set a password or it expires, two days after it was sent. If it has expired, sign up again with the same email for a fresh link. If no email arrives after 10 minutes, contact hello@orinyx.io |
| Your MCP client asks for a client ID or client secret, or sign-in ends with `invalid_request` and a message that the client ID was not found | The client did not register itself, or it is using an ID it saved from a registration that has since been removed (a client that registers and signs nobody in is removed after 24 hours) | Remove the saved connection and add `https://orinyx-mcp.fly.dev/mcp` again so the client registers afresh. Orinyx does not issue client IDs or secrets by hand |
| Claude Desktop: `spawn <command> ENOENT` (for example `spawn python ENOENT`) | Claude Desktop's `PATH` does not have that command | Give the `orinyx-mcp` command of your from-source install's virtualenv by absolute path, with `stdio` as its argument, as in the README: `/absolute/path/to/orinyx-mcp/.venv/bin/orinyx-mcp` with `"args": ["stdio"]` |
| A run is refused before sending | `orinyx observe` or `orinyx verify` found something that looks like an identifier | Synthetic data only: remove it. The message names the pattern, never the text |
| Exit code 3 in CI | At least one claim abstained | Abstain means unchecked, not safe. Decide your policy, as in the [CI recipe](QUICKSTART.md#ci-recipe) |
| Exit code 4 from the GitHub Action | Nothing was flagged, but the run breaks a rule of your policy file | The summary shows which rule, its limit and what was found. See [Release policy file](QUICKSTART.md#release-policy-file) |

Never commit a client config file that holds a key, such as `claude_desktop_config.json`,
`.cursor/mcp.json` or a project `.mcp.json`. Never put a real key, or real patient data, in a
problem report: see [SECURITY.md](../SECURITY.md).

## FDA reference access

Developer accounts, including free self-serve accounts, can use `find_fda_label`,
`read_fda_label_section`, `find_otc_monographs`, `get_otc_monograph` and
`read_otc_monograph_section`. These return reference text, not a verdict, and do not count
against the free plan's monthly checks. Product accounts cannot use these lookups. A label's
version history and diff, a monograph's version history and separate orders listing, a
regulatory document's content and the dashboard remain staff-only.

If a developer lookup is refused, check which account you signed in with and call
`start_a_test`. If that account is a developer account and a listed lookup is still refused,
report the tool name and error through the [problem-reporting channel](../SECURITY.md#reporting-anything-else).
Do not include credentials or patient data.
