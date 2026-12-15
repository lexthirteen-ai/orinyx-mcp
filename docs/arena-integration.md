# Arena tools (off by default)

The judge-independence checks Orinyx intends to follow before any Arena result counts as
evidence are in [METHODOLOGY, section 7](METHODOLOGY.md#7-proposed-not-built-arena-judge-independence).

This describes code in this package that is off by default. The `orinyx_mcp/arena.py` adapter
defines seven MCP tools for a supported host's active agent: `start_arena_challenge`,
`submit_arena_answer`, `get_arena_battle`, `get_arena_battle_events`, `get_arena_report`,
`list_arena_battles`, and `start_arena_rematch`. Version 0.1.7 and earlier do not have
`get_arena_battle_events` or `list_arena_battles`. The agent receives a synthetic EGH-001 source packet, submits its own answer, inspects the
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
  text, so hide it in any view where it should not show.
- **Battles only.** Exam sittings and verification runs have no event tools.
