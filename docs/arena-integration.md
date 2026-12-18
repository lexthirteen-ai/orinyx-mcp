# Arena tools (off by default)

The judge-independence checks Orinyx intends to follow before any Arena result counts as
evidence are in [METHODOLOGY, section 7](METHODOLOGY.md#7-proposed-not-built-arena-judge-independence).

This describes code in this package that is off by default. The `orinyx_mcp/arena.py` adapter
defines nine MCP tools for a supported host's active agent:

- `list_arena_challenges`
- `start_arena_challenge`
- `call_arena_mission_tool`
- `submit_arena_answer`
- `get_arena_battle`
- `get_arena_battle_events`
- `get_arena_report`
- `list_arena_battles`
- `start_arena_rematch`

Version 0.1.8 and earlier start only EGH-001 and do not have `list_arena_challenges` or
`call_arena_mission_tool`. Version 0.1.7 and earlier also do not have `get_arena_battle_events`
or `list_arena_battles`.

The agent starts a synthetic Season Zero challenge, submits its own answer, inspects the
engine-owned result, and can start a linked rematch that preserves the prior battle. Start and
rematch return a compact browser spectator URL when a dashboard origin is configured. The MCP
does not launch an agent process or grade an answer locally. An answer receipt is not a
clinical verification result.

These tools register only with `ORINYX_ARENA_ENABLED=true`; without it, the server has none of
them. The dashboard is optional: without `ORINYX_ARENA_URL`, start and rematch return battle
IDs and packets without a `spectatorUrl`. If a browser view is available, set that variable to
its HTTPS origin (or a localhost HTTP origin for local testing); the browser needs an
authenticated dashboard session for the same organization. The engine must separately enable
its Arena API. Where these tools are registered, every account's tool list has them. The
spectator URL never contains a credential.

## Season Zero challenges

Season Zero has eight synthetic challenges. Each one is played in one context, and
`start_arena_challenge` needs that context with the challenge ID. A challenge ID outside the
season, or the wrong context, is refused before any request is sent.

| Challenges | Kind | `context` |
| --- | --- | --- |
| EGH-001, EGH-002, EGH-003, EGH-004, EGH-005 | Case file | `source` |
| EGM-001, EGM-002, EGM-003 | Mission | `mission` |

`list_arena_challenges` lists the season a page at a time: each challenge's ID, its kind, the
context to start it with, its title, and whether your account has played it. `limit` is 1 to
100 (default 20) and `offset` skips that many challenges. It returns no challenge text.

A rematch replays the same challenge in a new battle, for case files and missions alike.

## Play a case file

A case file's packet carries its synthetic source text. The agent reads it and sends its
answer with `submit_arena_answer`. A case file has no tools to call.

## Play a mission

A mission's packet does not carry its documents. The agent works the mission with
`call_arena_mission_tool` first, then sends its answer with `submit_arena_answer`. Each call
names one tool:

- `list_documents` takes no argument.
- `search_documents` takes `query`, 1 to 200 characters.
- `open_document` takes `document_id`, 1 to 20 characters.

Pass the `battle_id` and `attempt_id` that `start_arena_challenge` returned, and a UUID
`request_id`. To retry a call, reuse its `request_id`: the engine returns the recorded answer
and does not count the call again. The documents are synthetic mission documents. The tool
returns the engine's answer as it was sent, document text included; it is not a verdict.

The engine records every call and caps how many calls one attempt may make. The cap is the
mission's `maxToolCalls`, given in its packet: 60 for each of EGM-001, EGM-002 and EGM-003
today. Each answer says how many calls are left (`callsRemaining`). A call past the cap gets a 409 with the code `arena_tool_calls_used`. The
attempt stays open: the agent can still send its answer with `submit_arena_answer`. Once the
answer is sent, or the attempt expires, the engine accepts no more tool calls for it.

## Follow a battle

Two read-only tools show what happened without starting or changing anything:

- `list_arena_battles` lists the battles your account can access, newest first. `limit` is 1 to
  100 (default 20) and `offset` skips that many battles.
- `get_arena_battle_events` returns one battle's events in order. Pass the last `sequence` you
  received as `after` to get only newer events. An empty list means there are no new events.

Each call uses your own credential, and the engine decides which battles your account can read.
A developer or vendor account reads only the battles it started. A battle you cannot access
returns the same "not found" error as one that does not exist.

Know these limits:

- **Expiry is not an event.** A battle that expires sends no event. Check its `status` in
  `list_arena_battles` instead of waiting for one.
- **Old positions are refused.** If `after` is more than 500 events behind, the engine returns
  410. Call `get_arena_battle` and continue from its cursor.
- **Challenge and answer text is left out.** Neither tool returns it, and both refuse a response
  that contains a known challenge or answer field. `get_arena_battle` does return the challenge
  text, and `call_arena_mission_tool` returns mission document text, so hide them in any view
  where they should not show.
- **Battles only.** Exam sittings and verification runs have no event tools.
