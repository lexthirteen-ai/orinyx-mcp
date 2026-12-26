"""Arena MCP adapter. Arena results and events come only from the engine API, and they are
never clinical verdicts: every engine result says so (`clinicalVerdict: false`,
`domain: "arena_source_challenge"`), and a rematch says `firstSitting: false`.

This module is dormant until ORINYX_ARENA_ENABLED=true and a real Arena API is
available. It never invokes an arbitrary local agent: the MCP host's active agent
calls these tools itself. No local grading, battle persistence, or fabricated events.
"""

import json
import re
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from pydantic import Field

from orinyx_mcp.client import OrinyxApiError, OrinyxClient
from orinyx_mcp.config import ConfigError, split_config_url

# Season Zero, as the engine serves it: each challenge id and the one context it is played in.
# Case files are answered from their packet; missions need tool calls before the answer.
CHALLENGE_CONTEXTS = {
    "EGH-001": "source",
    "EGH-002": "source",
    "EGH-003": "source",
    "EGH-004": "source",
    "EGH-005": "source",
    "EGM-001": "mission",
    "EGM-002": "mission",
    "EGM-003": "mission",
}
# The one argument each mission tool takes, with the engine's own length limits.
MISSION_TOOLS = {
    "list_documents": None,
    "search_documents": ("query", "query", 200),
    "open_document": ("document_id", "documentId", 20),
}
_MAX_ANSWER = 16_000
# The engine's names for the challenge's and the answer's own text. The list and the events
# never carry them; `get_arena_battle` is the read that returns the challenge.
_HIDDEN_TEXT = frozenset(
    {
        "answer",
        "answerSchema",
        "assertion",
        "challenge",
        "missingEvidence",
        "packet",
        "prompt",
        "rationale",
        "source",
        "sourceLabel",
    }
)


def _uuid(value: str, label: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        raise ValueError(f"{label} must be a UUID") from None


def _spectator_origin(value: str) -> str:
    parts = split_config_url(value, "ORINYX_ARENA_URL")
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if not parts.hostname or (parts.scheme != "https" and not (parts.scheme == "http" and local)):
        raise ConfigError("ORINYX_ARENA_URL must be an https origin (http only for localhost)")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ConfigError("ORINYX_ARENA_URL must be an origin without credentials or a path")
    return f"{parts.scheme}://{parts.netloc}"


def _object(client: OrinyxClient, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    return client._json_object(client._request(method, path, **kwargs))


def _identity(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    try:
        return _uuid(value, key)
    except ValueError:
        raise OrinyxApiError(200, "invalid_response", f"missing or invalid {key}") from None


def _encoded(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def start_challenge(
    client: OrinyxClient,
    *,
    challenge_id: str,
    context: str,
    request_id: str,
    spectator_origin: str = "",
) -> str:
    if challenge_id not in CHALLENGE_CONTEXTS:
        raise ValueError(
            "challenge_id must be a Season Zero challenge: EGH-001 to EGH-005 or EGM-001 to EGM-003"
        )
    if context != CHALLENGE_CONTEXTS[challenge_id]:
        raise ValueError(f"context must be {CHALLENGE_CONTEXTS[challenge_id]} for {challenge_id}")
    request_id = _uuid(request_id, "request_id")
    origin = _spectator_origin(spectator_origin) if spectator_origin else None
    data = _object(
        client,
        "POST",
        "/v1/arena/battles",
        json={
            "challengeId": challenge_id,
            "context": context,
            "idempotencyKey": request_id,
        },
    )
    battle_id = _identity(data, "battleId")
    attempt_id = _identity(data, "attemptId")
    packet = data.get("challenge")
    if (
        not isinstance(packet, dict)
        or packet.get("id") != challenge_id
        or not isinstance(packet.get("version"), str)
        or not packet.get("version")
    ):
        raise OrinyxApiError(200, "invalid_response", "missing or mismatched challenge packet")
    if data.get("status") not in {"open", "completed"}:
        raise OrinyxApiError(200, "invalid_response", "missing or invalid battle status")
    input_hash = data.get("inputHash")
    if not isinstance(input_hash, str) or re.fullmatch(r"[0-9a-f]{64}", input_hash) is None:
        raise OrinyxApiError(200, "invalid_response", "missing or invalid challenge input hash")
    result = {
        "battleId": battle_id,
        "attemptId": attempt_id,
        "challenge": packet,
        "inputHash": input_hash,
        "status": data["status"],
    }
    # A browser preview is optional. No API credential is embedded in its URL.
    if origin:
        result["spectatorUrl"] = f"{origin}/arena/{battle_id}/spectate"
    return _encoded(result)


def submit_answer(
    client: OrinyxClient,
    *,
    battle_id: str,
    attempt_id: str,
    answer: str,
    request_id: str,
) -> str:
    battle_id = _uuid(battle_id, "battle_id")
    attempt_id = _uuid(attempt_id, "attempt_id")
    request_id = _uuid(request_id, "request_id")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > _MAX_ANSWER:
        raise ValueError("answer must be 1 to 16000 characters")
    data = _object(
        client,
        "POST",
        f"/v1/arena/battles/{battle_id}/attempts/{attempt_id}/answer",
        json={
            "answer": answer,
            "idempotencyKey": request_id,
        },
    )
    if _identity(data, "battleId") != battle_id or _identity(data, "attemptId") != attempt_id:
        raise OrinyxApiError(200, "invalid_response", "answer receipt identity mismatch")
    if data.get("status") not in {"received", "evaluating", "resolved", "failed", "expired"}:
        raise OrinyxApiError(200, "invalid_response", "unexpected answer receipt status")
    return _encoded(data)


def start_rematch(
    client: OrinyxClient, *, battle_id: str, request_id: str, spectator_origin: str = ""
) -> str:
    battle_id = _uuid(battle_id, "battle_id")
    request_id = _uuid(request_id, "request_id")
    origin = _spectator_origin(spectator_origin) if spectator_origin else None
    data = _object(
        client,
        "POST",
        f"/v1/arena/battles/{battle_id}/rematches",
        json={"idempotencyKey": request_id},
    )
    new_id = _identity(data, "battleId")
    attempt_id = _identity(data, "attemptId")
    if new_id == battle_id or _identity(data, "parentBattleId") != battle_id:
        raise OrinyxApiError(200, "invalid_response", "rematch parent identity mismatch")
    packet = data.get("challenge")
    if (
        not isinstance(packet, dict)
        or packet.get("id") not in CHALLENGE_CONTEXTS
        or not isinstance(packet.get("version"), str)
        or not packet["version"]
    ):
        raise OrinyxApiError(200, "invalid_response", "missing rematch challenge packet")
    if data.get("status") != "open":
        raise OrinyxApiError(200, "invalid_response", "unexpected rematch status")
    input_hash = data.get("inputHash")
    if not isinstance(input_hash, str) or re.fullmatch(r"[0-9a-f]{64}", input_hash) is None:
        raise OrinyxApiError(200, "invalid_response", "missing rematch input hash")
    result = {
        "battleId": new_id,
        "parentBattleId": battle_id,
        "attemptId": attempt_id,
        "challenge": packet,
        "inputHash": input_hash,
        "status": data.get("status"),
    }
    if origin:
        result["spectatorUrl"] = f"{origin}/arena/{new_id}/spectate"
    return _encoded(result)


def get_battle(client: OrinyxClient, *, battle_id: str) -> str:
    battle_id = _uuid(battle_id, "battle_id")
    data = _object(client, "GET", f"/v1/arena/battles/{battle_id}")
    if (
        _identity(data, "battleId") != battle_id
        or isinstance(data.get("cursor"), bool)
        or not isinstance(data.get("cursor"), int)
        or data["cursor"] < 0
    ):
        raise OrinyxApiError(200, "invalid_response", "unexpected battle snapshot")
    return _encoded(data)


def _without_text(data: dict[str, Any]) -> None:
    """Refuse a response that carries challenge or answer text anywhere, not only in its rows;
    never edit the engine's result."""
    pending: list[Any] = [data]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if not _HIDDEN_TEXT.isdisjoint(value):
                raise OrinyxApiError(
                    200, "invalid_response", "challenge or answer text in this read was withheld"
                )
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)


def get_battle_events(client: OrinyxClient, *, battle_id: str, after: int = 0) -> str:
    battle_id = _uuid(battle_id, "battle_id")
    data = _object(client, "GET", f"/v1/arena/battles/{battle_id}/events", params={"after": after})
    events = data.get("events")
    if not isinstance(events, list):
        raise OrinyxApiError(200, "invalid_response", "missing battle events")
    # The engine numbers events without gaps, so a gap here is a lost event, not a quiet one.
    for expected, event in enumerate(events, after + 1):
        if not isinstance(event, dict) or _identity(event, "battleId") != battle_id:
            raise OrinyxApiError(200, "invalid_response", "unexpected battle event identity")
        if not client._is_int(event.get("sequence")) or event["sequence"] != expected:
            raise OrinyxApiError(200, "invalid_response", "unexpected battle event sequence")
        if not isinstance(event.get("type"), str):
            raise OrinyxApiError(200, "invalid_response", "unexpected battle event type")
    _without_text(data)
    return _encoded(data)


def list_battles(client: OrinyxClient, *, limit: int = 20, offset: int = 0) -> str:
    data = _object(client, "GET", "/v1/arena/battles", params={"limit": limit, "offset": offset})
    battles, page = data.get("data"), data.get("pagination")
    if (
        not isinstance(battles, list)
        or not isinstance(page, dict)
        or (page.get("limit"), page.get("offset")) != (limit, offset)
        or not client._is_int(page.get("total"))
        or page["total"] < 0
        or len(battles) > limit
    ):
        raise OrinyxApiError(200, "invalid_response", "unexpected battle list page")
    for battle in battles:
        if not isinstance(battle, dict):
            raise OrinyxApiError(200, "invalid_response", "unexpected battle list entry")
        _identity(battle, "battleId")
    _without_text(data)
    return _encoded(data)


def list_challenges(client: OrinyxClient, *, limit: int = 20, offset: int = 0) -> str:
    data = _object(client, "GET", "/v1/arena/challenges", params={"limit": limit, "offset": offset})
    challenges, page = data.get("data"), data.get("pagination")
    if (
        not isinstance(challenges, list)
        or not isinstance(page, dict)
        or (page.get("limit"), page.get("offset")) != (limit, offset)
        or not client._is_int(page.get("total"))
        or page["total"] < 0
        or len(challenges) > limit
    ):
        raise OrinyxApiError(200, "invalid_response", "unexpected challenge list page")
    for row in challenges:
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) and row[key] for key in ("challengeId", "kind", "context")
        ):
            raise OrinyxApiError(200, "invalid_response", "unexpected challenge list entry")
    _without_text(data)
    return _encoded(data)


def call_mission_tool(
    client: OrinyxClient,
    *,
    battle_id: str,
    attempt_id: str,
    tool: str,
    request_id: str,
    query: str | None = None,
    document_id: str | None = None,
) -> str:
    """One mission tool call, recorded by the engine. The answer, document text included, is
    returned as the engine sent it: the agent needs that text to work the mission."""
    battle_id = _uuid(battle_id, "battle_id")
    attempt_id = _uuid(attempt_id, "attempt_id")
    request_id = _uuid(request_id, "request_id")
    if tool not in MISSION_TOOLS:
        raise ValueError("tool must be list_documents, search_documents or open_document")
    given = {
        name: value
        for name, value in (("query", query), ("document_id", document_id))
        if value is not None
    }
    wanted = MISSION_TOOLS[tool]
    if wanted is None:
        if given:
            raise ValueError("list_documents takes no query or document_id")
        body = {"idempotencyKey": request_id}
    else:
        name, key, limit = wanted
        value = given.pop(name, None)
        if given or not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"{tool} takes only {name}, 1 to {limit} characters")
        body = {"idempotencyKey": request_id, key: value}
    data = _object(
        client,
        "POST",
        f"/v1/arena/battles/{battle_id}/attempts/{attempt_id}/tools/{tool}",
        json=body,
    )
    if (
        _identity(data, "battleId") != battle_id
        or _identity(data, "attemptId") != attempt_id
        or data.get("tool") != tool
    ):
        raise OrinyxApiError(200, "invalid_response", "mission tool answer identity mismatch")
    return _encoded(data)


def get_report(client: OrinyxClient, *, battle_id: str) -> str:
    battle_id = _uuid(battle_id, "battle_id")
    data = _object(client, "GET", f"/v1/arena/battles/{battle_id}/report")
    if _identity(data, "battleId") != battle_id or not isinstance(data.get("status"), str):
        raise OrinyxApiError(200, "invalid_response", "unexpected battle report")
    return _encoded(data)


def watch_battle(client: OrinyxClient, *, battle_id: str | None = None) -> str:
    """What the window opens on: one battle's status without its challenge text, or the list."""
    if battle_id is None:
        return list_battles(client)
    battle = json.loads(get_battle(client, battle_id=battle_id))
    shown = ("battleId", "status", "domain", "clinicalVerdict")
    return _encoded({name: battle[name] for name in shown if name in battle})


def register_arena_tools(
    server: Any, client_for: Callable[[], OrinyxClient], spectator_origin: str = ""
) -> None:
    """Register only after deployment explicitly enables the Arena endpoint contract."""
    if spectator_origin:
        _spectator_origin(spectator_origin)
    from mcp.types import CallToolResult

    from orinyx_mcp.arena_window import WINDOW_META, in_window
    from orinyx_mcp.server import _calling

    @server.tool()
    def start_arena_challenge(challenge_id: str, context: str, request_id: str) -> str:
        """Start a synthetic Season Zero Arena challenge for this MCP host's active agent.
        Case files EGH-001, EGH-002, EGH-003, EGH-004 and EGH-005 take context "source";
        missions EGM-001, EGM-002 and EGM-003 take context "mission". A mission's documents
        are read with call_arena_mission_tool before the answer goes to submit_arena_answer.
        Provide a stable UUID request_id and reuse it on retries. Returns the challenge and a
        browser spectator URL when configured. list_arena_challenges lists the season."""
        with _calling(client_for) as client:
            return start_challenge(
                client,
                challenge_id=challenge_id,
                context=context,
                request_id=request_id,
                spectator_origin=spectator_origin,
            )

    @server.tool()
    def submit_arena_answer(battle_id: str, attempt_id: str, answer: str, request_id: str) -> str:
        """Submit this host agent's raw synthetic response. Reuse request_id on retry.
        Receipt is not a verdict; the engine evaluates independently."""
        with _calling(client_for) as client:
            return submit_answer(
                client,
                battle_id=battle_id,
                attempt_id=attempt_id,
                answer=answer,
                request_id=request_id,
            )

    @server.tool()
    def start_arena_rematch(battle_id: str, request_id: str) -> str:
        """Start a linked rematch after the prior agent attempt resolves, fails, or expires.
        Reuse the same UUID request_id on retries. Original records stay intact."""
        with _calling(client_for) as client:
            return start_rematch(
                client,
                battle_id=battle_id,
                request_id=request_id,
                spectator_origin=spectator_origin,
            )

    @server.tool()
    def get_arena_battle(battle_id: str) -> str:
        """Read the engine's authorized battle snapshot and event cursor."""
        with _calling(client_for) as client:
            return get_battle(client, battle_id=battle_id)

    @server.tool()
    def get_arena_battle_events(battle_id: str, after: Annotated[int, Field(ge=0)] = 0) -> str:
        """Read the engine's events for a battle your account can access, in order, starting
        after a sequence number. For the next page pass the last sequence you received; an
        empty page means no new events. A battle that expires sends no event, so check its
        status with list_arena_battles instead of waiting for one. If the engine answers that
        the cursor is too old, read get_arena_battle and resume from its cursor. Carries no
        challenge or answer text."""
        with _calling(client_for) as client:
            return get_battle_events(client, battle_id=battle_id, after=after)

    @server.tool()
    def list_arena_battles(
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Annotated[int, Field(ge=0, le=1_000_000)] = 0,
    ) -> str:
        """List the Arena battles your account can access, newest first, a page at a time.
        Carries no challenge or answer text."""
        with _calling(client_for) as client:
            return list_battles(client, limit=limit, offset=offset)

    @server.tool()
    def list_arena_challenges(
        limit: Annotated[int, Field(ge=1, le=100)] = 20,
        offset: Annotated[int, Field(ge=0, le=1_000_000)] = 0,
    ) -> str:
        """List the Season Zero Arena challenges, a page at a time: each one's id, kind (case
        file or mission), the context to start it with, its title, and whether your account
        has played it. Carries no challenge text."""
        with _calling(client_for) as client:
            return list_challenges(client, limit=limit, offset=offset)

    @server.tool()
    def call_arena_mission_tool(
        battle_id: str,
        attempt_id: str,
        tool: str,
        request_id: str,
        query: str | None = None,
        document_id: str | None = None,
    ) -> str:
        """Call one tool on an open mission attempt, before submit_arena_answer. tool is
        list_documents (no argument), search_documents (query, 1 to 200 characters) or
        open_document (document_id, 1 to 20 characters). The documents are synthetic mission
        documents only. Provide a stable UUID request_id and reuse it on a retry. The engine
        records every call and caps how many an attempt may make; a capped attempt can still
        be answered. The answer is the engine's tool output, not a verdict."""
        with _calling(client_for) as client:
            return call_mission_tool(
                client,
                battle_id=battle_id,
                attempt_id=attempt_id,
                tool=tool,
                request_id=request_id,
                query=query,
                document_id=document_id,
            )

    @server.tool()
    def get_arena_report(battle_id: str) -> str:
        """Read the engine's authoritative Arena report after evaluation."""
        with _calling(client_for) as client:
            return get_report(client, battle_id=battle_id)

    @server.tool(meta=WINDOW_META)
    def watch_arena_battle(battle_id: str | None = None) -> Annotated[CallToolResult, str]:
        """Open a watch-only window on a synthetic Arena battle your account can access, or on
        your list of battles when no battle_id is given. Call it once per battle: the window
        keeps itself up to date. It never starts, answers or changes a battle. The text result
        carries no challenge or answer text; where no window opens, follow the battle with
        get_arena_battle_events."""
        with _calling(client_for) as client:
            return in_window(watch_battle(client, battle_id=battle_id))
