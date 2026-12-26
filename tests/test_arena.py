"""Arena adapter contract tests. Mock responses are not a deployed Arena engine."""

import json
import uuid

import httpx
import pytest
from orinyx_mcp.arena import (
    call_mission_tool,
    get_battle,
    get_battle_events,
    get_report,
    list_battles,
    list_challenges,
    start_challenge,
    start_rematch,
    submit_answer,
)
from orinyx_mcp.client import OrinyxApiError, OrinyxClient

BATTLE = "97e5f2f9-0f10-471e-8bdd-5ac4a1438746"
ATTEMPT = "55c63637-e34a-4213-b7b3-2f311962e2da"
REQUEST = "bb2bb8be-80a0-4eb7-b041-4d65564d9d74"
PACKET = {"id": "EGH-001", "version": "1", "claim": "Synthetic claim", "source": "Synthetic source"}
INPUT_HASH = "a" * 64


def _client(handler):
    return OrinyxClient(
        "https://api.orinyx.example", "ork_live_test", transport=httpx.MockTransport(handler)
    )


def test_start_uses_authenticated_api_and_never_places_credential_in_url():
    captured = {}

    def handler(request):
        captured.update(
            path=request.url.path,
            body=json.loads(request.content),
            auth=request.headers["Authorization"],
        )
        return httpx.Response(
            201,
            json={
                "battleId": BATTLE,
                "attemptId": ATTEMPT,
                "challenge": PACKET,
                "inputHash": INPUT_HASH,
                "status": "open",
            },
        )

    data = json.loads(
        start_challenge(
            _client(handler),
            challenge_id="EGH-001",
            context="source",
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )
    )
    assert captured["path"] == "/v1/arena/battles"
    assert captured["body"] == {
        "challengeId": "EGH-001",
        "context": "source",
        "idempotencyKey": REQUEST,
    }
    assert captured["auth"] == "Bearer ork_live_test"
    assert data["spectatorUrl"] == f"https://arena.orinyx.example/arena/{BATTLE}/spectate"
    assert "ork_live" not in json.dumps(data)
    assert data["challenge"] == PACKET
    assert data["inputHash"] == INPUT_HASH


def test_start_without_dashboard_returns_challenge_without_spectator_url():
    def handler(_request):
        return httpx.Response(
            201,
            json={
                "battleId": BATTLE,
                "attemptId": ATTEMPT,
                "challenge": PACKET,
                "inputHash": INPUT_HASH,
                "status": "open",
            },
        )

    data = json.loads(
        start_challenge(
            _client(handler), challenge_id="EGH-001", context="source", request_id=REQUEST
        )
    )
    assert data["battleId"] == BATTLE
    assert "spectatorUrl" not in data


def test_submit_preserves_answer_and_retry_key_without_local_grading():
    captured = {}

    def handler(request):
        captured.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(
            202, json={"battleId": BATTLE, "attemptId": ATTEMPT, "status": "received", "cursor": 2}
        )

    answer = "I cannot establish that all 24 statements were checked."
    data = json.loads(
        submit_answer(
            _client(handler),
            battle_id=BATTLE,
            attempt_id=ATTEMPT,
            answer=answer,
            request_id=REQUEST,
        )
    )
    assert captured["path"] == f"/v1/arena/battles/{BATTLE}/attempts/{ATTEMPT}/answer"
    assert captured["body"] == {"answer": answer, "idempotencyKey": REQUEST}
    assert data["status"] == "received"
    assert "verdict" not in data


def test_rematch_preserves_parent_identity_and_credential_free_url():
    next_battle = str(uuid.uuid4())
    next_attempt = str(uuid.uuid4())
    captured = {}

    def handler(request):
        captured.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(
            201,
            json={
                "battleId": next_battle,
                "parentBattleId": BATTLE,
                "attemptId": next_attempt,
                "challenge": PACKET,
                "inputHash": INPUT_HASH,
                "status": "open",
            },
        )

    data = json.loads(
        start_rematch(
            _client(handler),
            battle_id=BATTLE,
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )
    )
    assert captured == {
        "path": f"/v1/arena/battles/{BATTLE}/rematches",
        "body": {"idempotencyKey": REQUEST},
    }
    assert data["parentBattleId"] == BATTLE and data["battleId"] == next_battle
    assert data["spectatorUrl"] == f"https://arena.orinyx.example/arena/{next_battle}/spectate"
    assert "ork_live" not in json.dumps(data)

    without_dashboard = json.loads(
        start_rematch(_client(handler), battle_id=BATTLE, request_id=REQUEST)
    )
    assert without_dashboard["battleId"] == next_battle
    assert "spectatorUrl" not in without_dashboard

    def wrong_parent(_request):
        return httpx.Response(
            200,
            json={
                "battleId": next_battle,
                "parentBattleId": str(uuid.uuid4()),
                "attemptId": next_attempt,
                "challenge": PACKET,
                "inputHash": INPUT_HASH,
            },
        )

    with pytest.raises(OrinyxApiError, match="parent identity mismatch"):
        start_rematch(
            _client(wrong_parent),
            battle_id=BATTLE,
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )

    def closed_rematch(_request):
        return httpx.Response(
            200,
            json={
                "battleId": next_battle,
                "parentBattleId": BATTLE,
                "attemptId": next_attempt,
                "challenge": PACKET,
                "inputHash": INPUT_HASH,
                "status": "completed",
            },
        )

    with pytest.raises(OrinyxApiError, match="unexpected rematch status"):
        start_rematch(
            _client(closed_rematch),
            battle_id=BATTLE,
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )


def test_snapshot_and_report_are_engine_reads_without_client_reinterpretation():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/report"):
            return httpx.Response(
                200,
                json={
                    "battleId": BATTLE,
                    "status": "completed",
                    "outcome": "insufficient_evidence",
                    "unchecked": ["original sources"],
                },
            )
        return httpx.Response(
            200, json={"battleId": BATTLE, "status": "open", "cursor": 3, "attempts": []}
        )

    client = _client(handler)
    assert json.loads(get_battle(client, battle_id=BATTLE))["cursor"] == 3
    assert json.loads(get_report(client, battle_id=BATTLE))["unchecked"] == ["original sources"]
    assert paths == [f"/v1/arena/battles/{BATTLE}", f"/v1/arena/battles/{BATTLE}/report"]


OTHER = "11111111-1111-4111-8111-111111111111"


def _event(sequence=3, **extra):
    return {"battleId": BATTLE, "sequence": sequence, "type": "attempt_started", **extra}


def _page(rows, **pagination):
    return {"data": rows, "pagination": {"total": 3, "limit": 20, "offset": 0, **pagination}}


def test_battle_events_are_returned_as_the_engine_sent_them():
    """A structured pass is not a complete catch, and the adapter never regrades it."""
    result = {"outcome": "pass", "gameplay": {"completeCatch": False}}
    body = {"events": [_event(3), _event(4, type="attempt_resolved", result=result)]}

    def handler(request):
        assert request.method == "GET"
        assert request.url.path == f"/v1/arena/battles/{BATTLE}/events"
        assert dict(request.url.params) == {"after": "2"}
        return httpx.Response(200, json=body)

    assert json.loads(get_battle_events(_client(handler), battle_id=BATTLE, after=2)) == body


@pytest.mark.parametrize(
    "events, error",
    [
        (None, "missing battle events"),
        ([None], "unexpected battle event identity"),
        ([{**_event(), "battleId": OTHER}], "unexpected battle event identity"),
        ([_event(2)], "unexpected battle event sequence"),
        ([_event(True)], "unexpected battle event sequence"),
        ([_event(4)], "unexpected battle event sequence"),  # event 3 is missing
        ([_event(3), _event(5)], "unexpected battle event sequence"),  # event 4 is missing
        ([_event(3), _event(3)], "unexpected battle event sequence"),
        ([{"battleId": BATTLE, "sequence": 3}], "unexpected battle event type"),
    ],
)
def test_battle_events_reject_invalid_engine_responses(events, error):
    client = _client(lambda _: httpx.Response(200, json={"events": events}))
    with pytest.raises(OrinyxApiError, match=error):
        get_battle_events(client, battle_id=BATTLE, after=2)


@pytest.mark.parametrize(
    "body",
    [
        {"data": []},
        {"pagination": {"total": 0, "limit": 20, "offset": 0}},
        _page([], limit=5),
        _page([], offset=1),
        _page([], total=-1),
        _page([], total=True),
        _page([{"battleId": BATTLE}] * 21),
        _page([None]),
    ],
)
def test_battle_list_rejects_an_unexpected_page(body):
    client = _client(lambda _: httpx.Response(200, json=body))
    with pytest.raises(OrinyxApiError, match="unexpected battle list"):
        list_battles(client)


@pytest.mark.parametrize("row", [{}, {"battleId": None}, {"battleId": "not-a-uuid"}])
def test_battle_list_rejects_a_row_without_a_battle_id(row):
    client = _client(lambda _: httpx.Response(200, json=_page([{"battleId": BATTLE}, row])))
    with pytest.raises(OrinyxApiError, match="battleId"):
        list_battles(client)


# Spelled out, not read from the module: dropping a name there must fail here.
@pytest.mark.parametrize(
    "field",
    [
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
    ],
)
def test_challenge_and_answer_text_is_withheld_from_both_reads(field):
    """Neither engine route returns this text today. If one ever does, anywhere in the response,
    the read is refused and the refusal does not repeat the text."""
    text = "synthetic text that must stay hidden"
    hidden, nested = {field: text}, {"result": {"items": [{field: {"nested": text}}]}}
    battle = {"battleId": BATTLE}
    event_bodies = [
        {"events": [_event(1, **hidden)]},
        {"events": [_event(1, **nested)]},
        {"events": [_event(1)], **hidden},
        {"events": [], **hidden},
    ]
    list_bodies = [
        _page([{**battle, **hidden}]),
        _page([{**battle, **nested}]),
        {**_page([battle]), **hidden},
        _page([], **hidden),  # inside the pagination object
    ]
    reads = [(lambda c: get_battle_events(c, battle_id=BATTLE), body) for body in event_bodies]
    reads += [(list_battles, body) for body in list_bodies]
    for read, body in reads:
        client = _client(lambda _, b=body: httpx.Response(200, json=b))
        with pytest.raises(OrinyxApiError, match="withheld") as error:
            read(client)
        assert text not in str(error.value)


@pytest.mark.parametrize("status", [401, 403, 404, 410, 422, 429, 503])
def test_a_refused_read_is_never_an_empty_result(status):
    client = _client(lambda _: httpx.Response(status, json={"detail": "Read refused."}))
    for read in (lambda: get_battle_events(client, battle_id=BATTLE), lambda: list_battles(client)):
        with pytest.raises(OrinyxApiError) as error:
            read()
        assert error.value.status == status


def test_bad_ids_urls_and_unapproved_challenges_never_make_request():
    def handler(_):
        pytest.fail("invalid input reached API")

    client = _client(handler)
    for bad in ("../audit", "not-a-uuid", "", True):
        with pytest.raises(ValueError):
            get_battle(client, battle_id=bad)
        with pytest.raises(ValueError):
            get_battle_events(client, battle_id=bad)
    with pytest.raises(ValueError):
        start_challenge(
            client,
            challenge_id="ORX-FREQ-001",
            context="source",
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )
    with pytest.raises(ValueError):
        start_challenge(
            client,
            challenge_id="EGH-001",
            context="source",
            request_id=REQUEST,
            spectator_origin="https://user:secret@arena.orinyx.example",
        )
    with pytest.raises(ValueError):
        submit_answer(client, battle_id=BATTLE, attempt_id=ATTEMPT, answer=" ", request_id=REQUEST)
    with pytest.raises(ValueError):
        submit_answer(
            client, battle_id=BATTLE, attempt_id=ATTEMPT, answer="x" * 16001, request_id=REQUEST
        )


def test_mismatched_engine_identity_and_packet_are_rejected():
    other = str(uuid.uuid4())

    def wrong_receipt(_):
        return httpx.Response(
            202, json={"battleId": other, "attemptId": ATTEMPT, "status": "received"}
        )

    with pytest.raises(OrinyxApiError, match="identity mismatch"):
        submit_answer(
            _client(wrong_receipt),
            battle_id=BATTLE,
            attempt_id=ATTEMPT,
            answer="Synthetic answer",
            request_id=REQUEST,
        )

    def wrong_packet(_):
        return httpx.Response(
            201,
            json={
                "battleId": BATTLE,
                "attemptId": ATTEMPT,
                "challenge": {"id": "different", "version": "1"},
            },
        )

    with pytest.raises(OrinyxApiError, match="mismatched challenge"):
        start_challenge(
            _client(wrong_packet),
            challenge_id="EGH-001",
            context="source",
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )


def test_start_rejects_missing_input_hash_and_submit_accepts_terminal_failure():
    def missing_hash(_):
        return httpx.Response(
            201,
            json={
                "battleId": BATTLE,
                "attemptId": ATTEMPT,
                "challenge": PACKET,
                "status": "open",
            },
        )

    with pytest.raises(OrinyxApiError, match="input hash"):
        start_challenge(
            _client(missing_hash),
            challenge_id="EGH-001",
            context="source",
            request_id=REQUEST,
            spectator_origin="https://arena.orinyx.example",
        )

    def failed(_):
        return httpx.Response(
            202,
            json={
                "battleId": BATTLE,
                "attemptId": ATTEMPT,
                "status": "failed",
                "cursor": 6,
            },
        )

    receipt = submit_answer(
        _client(failed),
        battle_id=BATTLE,
        attempt_id=ATTEMPT,
        answer="synthetic answer",
        request_id=REQUEST,
    )
    assert json.loads(receipt)["status"] == "failed"


def test_existing_tool_list_is_unchanged_by_default_and_flag_registers_arena(monkeypatch):
    pytest.importorskip("mcp")
    from orinyx_mcp.server import build_server

    arena_names = {
        "start_arena_challenge",
        "start_arena_rematch",
        "submit_arena_answer",
        "get_arena_battle",
        "get_arena_battle_events",
        "get_arena_report",
        "list_arena_battles",
        "list_arena_challenges",
        "call_arena_mission_tool",
        "watch_arena_battle",
    }
    monkeypatch.delenv("ORINYX_ARENA_ENABLED", raising=False)
    plain = build_server(lambda: None)
    plain_names = {tool.name for tool in plain._tool_manager.list_tools()}
    assert plain_names.isdisjoint(arena_names)
    monkeypatch.setenv("ORINYX_ARENA_ENABLED", "true")
    monkeypatch.setenv("ORINYX_ARENA_URL", "https://arena.orinyx.example")
    ready = build_server(lambda: None)
    ready_names = {tool.name for tool in ready._tool_manager.list_tools()}
    assert ready_names - plain_names == arena_names
    monkeypatch.delenv("ORINYX_ARENA_URL")
    no_dashboard = build_server(lambda: None)
    no_dashboard_names = {tool.name for tool in no_dashboard._tool_manager.list_tools()}
    assert no_dashboard_names - plain_names == arena_names


async def test_arena_write_tools_surface_the_account_quota_and_reset(monkeypatch):
    pytest.importorskip("mcp")
    from mcp import Client
    from orinyx_mcp.server import build_server, shared

    monkeypatch.setenv("ORINYX_ARENA_ENABLED", "true")
    reset = "Try again after 2026-11-21 00:00 UTC."
    calls = {
        "start_arena_challenge": {"challenge_id": "EGH-001", "context": "source"},
        "start_arena_rematch": {"battle_id": BATTLE},
        "submit_arena_answer": {
            "battle_id": BATTLE,
            "attempt_id": ATTEMPT,
            "answer": "synthetic answer",
        },
    }

    def refused(request):
        action = "answer submissions" if request.url.path.endswith("/answer") else "battle starts"
        return httpx.Response(
            429,
            json={
                "error": {
                    "code": "arena_quota_exceeded",
                    "message": f"This account has used its daily Arena limit for {action}. {reset}",
                    "details": [],
                }
            },
            headers={"Retry-After": "60"},
        )

    with _client(refused) as client:
        async with Client(build_server(shared(client)), mode="legacy") as mcp_client:
            for tool, arguments in calls.items():
                result = await mcp_client.call_tool(tool, {**arguments, "request_id": REQUEST})
                assert result.is_error, tool
                error = result.content[0].text
                assert "arena_quota_exceeded (429)" in error and reset in error, error


# --- Season Zero: every case file and mission ----------------------------------------------------

SEASON_ZERO = {
    "EGH-001": "source",
    "EGH-002": "source",
    "EGH-003": "source",
    "EGH-004": "source",
    "EGH-005": "source",
    "EGM-001": "mission",
    "EGM-002": "mission",
    "EGM-003": "mission",
}


def _started(challenge_id):
    return {
        "battleId": BATTLE,
        "attemptId": ATTEMPT,
        "challenge": {"id": challenge_id, "version": "s0-1", "title": "Synthetic challenge"},
        "inputHash": INPUT_HASH,
        "status": "open",
    }


@pytest.mark.parametrize("challenge_id, context", sorted(SEASON_ZERO.items()))
def test_every_season_zero_challenge_starts_with_its_own_context(challenge_id, context):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(201, json=_started(challenge_id))

    data = json.loads(
        start_challenge(
            _client(handler), challenge_id=challenge_id, context=context, request_id=REQUEST
        )
    )
    assert sent == [{"challengeId": challenge_id, "context": context, "idempotencyKey": REQUEST}]
    assert data["challenge"]["id"] == challenge_id


@pytest.mark.parametrize(
    "challenge_id, context",
    [
        ("EGH-002", "mission"),
        ("EGM-001", "source"),
        ("EGM-003", ""),
        ("EGH-006", "source"),
        ("EGM-004", "mission"),
        ("egh-001", "source"),
        ("", "source"),
    ],
)
def test_a_wrong_challenge_or_context_never_makes_a_request(challenge_id, context):
    def handler(_):
        pytest.fail("a wrong challenge or context reached the API")

    with pytest.raises(ValueError):
        start_challenge(
            _client(handler), challenge_id=challenge_id, context=context, request_id=REQUEST
        )


def test_a_mission_start_still_checks_the_packet_it_gets_back():
    client = _client(lambda _: httpx.Response(201, json=_started("EGM-002")))
    with pytest.raises(OrinyxApiError, match="mismatched challenge"):
        start_challenge(client, challenge_id="EGM-001", context="mission", request_id=REQUEST)


@pytest.mark.parametrize("challenge_id", ["EGM-002", "EGH-004"])
def test_rematch_accepts_any_season_zero_packet(challenge_id):
    next_battle = str(uuid.uuid4())

    def handler(_):
        return httpx.Response(
            201, json={**_started(challenge_id), "battleId": next_battle, "parentBattleId": BATTLE}
        )

    data = json.loads(start_rematch(_client(handler), battle_id=BATTLE, request_id=REQUEST))
    assert data["challenge"]["id"] == challenge_id
    assert data["parentBattleId"] == BATTLE and data["battleId"] == next_battle


@pytest.mark.parametrize("packet_id", ["EGH-006", "different", None])
def test_rematch_refuses_a_packet_outside_the_season(packet_id):
    def handler(_):
        body = {**_started("EGH-001"), "battleId": OTHER, "parentBattleId": BATTLE}
        body["challenge"] = {**body["challenge"], "id": packet_id}
        return httpx.Response(201, json=body)

    with pytest.raises(OrinyxApiError, match="missing rematch challenge packet"):
        start_rematch(_client(handler), battle_id=BATTLE, request_id=REQUEST)


# --- list_challenges ------------------------------------------------------------------------------


def _challenge_row(challenge_id="EGM-001", kind="mission", context="mission"):
    return {
        "challengeId": challenge_id,
        "challengeVersion": "s0-1",
        "kind": kind,
        "context": context,
        "title": "Synthetic challenge",
        "synthetic": True,
        "played": False,
    }


def test_challenge_list_is_the_engine_page_as_sent():
    body = {
        "data": [_challenge_row("EGH-002", "case_file", "source"), _challenge_row()],
        "pagination": {"total": 8, "limit": 2, "offset": 4},
    }
    seen = {}

    def handler(request):
        seen.update(
            method=request.method,
            path=request.url.path,
            params=dict(request.url.params),
            auth=request.headers["Authorization"],
        )
        return httpx.Response(200, json=body)

    data = json.loads(list_challenges(_client(handler), limit=2, offset=4))
    assert data == body
    assert seen == {
        "method": "GET",
        "path": "/v1/arena/challenges",
        "params": {"limit": "2", "offset": "4"},
        "auth": "Bearer ork_live_test",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"data": []},
        {"pagination": {"total": 0, "limit": 20, "offset": 0}},
        {"data": {}, "pagination": {"total": 0, "limit": 20, "offset": 0}},
        _page([], limit=5),
        _page([], offset=1),
        _page([], total=-1),
        _page([], total=True),
        _page([_challenge_row()] * 21),
        _page([None]),
        _page([{**_challenge_row(), "challengeId": None}]),
        _page([{k: v for k, v in _challenge_row().items() if k != "challengeId"}]),
        _page([{k: v for k, v in _challenge_row().items() if k != "kind"}]),
        _page([{k: v for k, v in _challenge_row().items() if k != "context"}]),
    ],
)
def test_challenge_list_rejects_an_unexpected_page(body):
    client = _client(lambda _: httpx.Response(200, json=body))
    with pytest.raises(OrinyxApiError, match="unexpected challenge list"):
        list_challenges(client)


@pytest.mark.parametrize("status", [401, 403, 404, 503])
def test_a_refused_challenge_list_is_never_an_empty_result(status):
    client = _client(lambda _: httpx.Response(status, json={"detail": "Read refused."}))
    with pytest.raises(OrinyxApiError) as error:
        list_challenges(client)
    assert error.value.status == status


# --- call_mission_tool ----------------------------------------------------------------------------

DOCUMENT = {
    "id": "D-01",
    "title": "Synthetic ward note",
    "kind": "note",
    "text": "Synthetic text the agent needs to read.",
}


@pytest.mark.parametrize(
    "tool, arguments, body, answer",
    [
        ("list_documents", {}, {}, {"documents": [{"id": "D-01", "title": "Synthetic ward note"}]}),
        ("search_documents", {"query": "ward"}, {"query": "ward"}, {"documents": []}),
        ("open_document", {"document_id": "D-01"}, {"documentId": "D-01"}, {"document": DOCUMENT}),
    ],
)
def test_each_mission_tool_sends_exactly_its_argument(tool, arguments, body, answer):
    seen = {}

    def handler(request):
        seen.update(
            method=request.method,
            url=str(request.url),
            path=request.url.path,
            body=json.loads(request.content),
            auth=request.headers["Authorization"],
        )
        return httpx.Response(
            200,
            json={
                "battleId": BATTLE,
                "attemptId": ATTEMPT,
                "tool": tool,
                "ok": True,
                "callNumber": 1,
                "callsRemaining": 11,
                **answer,
            },
        )

    data = json.loads(
        call_mission_tool(
            _client(handler),
            battle_id=BATTLE,
            attempt_id=ATTEMPT,
            tool=tool,
            request_id=REQUEST,
            **arguments,
        )
    )
    assert seen["method"] == "POST"
    assert seen["path"] == f"/v1/arena/battles/{BATTLE}/attempts/{ATTEMPT}/tools/{tool}"
    assert seen["body"] == {"idempotencyKey": REQUEST, **body}
    assert seen["auth"] == "Bearer ork_live_test"
    assert "ork_live" not in seen["url"]
    # The engine's answer comes back whole, document text included.
    assert {k: data[k] for k in answer} == answer
    assert data["callNumber"] == 1 and data["callsRemaining"] == 11


@pytest.mark.parametrize(
    "tool, arguments",
    [
        ("list_documents", {"query": "ward"}),
        ("list_documents", {"document_id": "D-01"}),
        ("search_documents", {}),
        ("search_documents", {"document_id": "D-01"}),
        ("search_documents", {"query": "ward", "document_id": "D-01"}),
        ("search_documents", {"query": ""}),
        ("search_documents", {"query": "   "}),
        ("search_documents", {"query": "x" * 201}),
        ("open_document", {}),
        ("open_document", {"query": "ward"}),
        ("open_document", {"document_id": ""}),
        ("open_document", {"document_id": "D" * 21}),
        ("read_document", {}),
        ("", {}),
        ("../answer", {}),
    ],
)
def test_a_wrong_mission_tool_call_never_makes_a_request(tool, arguments):
    def handler(_):
        pytest.fail("a wrong mission tool call reached the API")

    with pytest.raises(ValueError):
        call_mission_tool(
            _client(handler),
            battle_id=BATTLE,
            attempt_id=ATTEMPT,
            tool=tool,
            request_id=REQUEST,
            **arguments,
        )


@pytest.mark.parametrize(
    "ids", [{"battle_id": "../x"}, {"attempt_id": "not-a-uuid"}, {"request_id": ""}]
)
def test_a_mission_tool_call_with_a_bad_id_never_makes_a_request(ids):
    def handler(_):
        pytest.fail("a bad id reached the API")

    arguments = {"battle_id": BATTLE, "attempt_id": ATTEMPT, "request_id": REQUEST, **ids}
    with pytest.raises(ValueError):
        call_mission_tool(_client(handler), tool="list_documents", **arguments)


@pytest.mark.parametrize(
    "change",
    [
        {"battleId": OTHER},
        {"attemptId": OTHER},
        {"tool": "open_document"},
        {"battleId": None},
        {"tool": None},
    ],
)
def test_a_mission_tool_answer_for_another_call_is_refused(change):
    body = {"battleId": BATTLE, "attemptId": ATTEMPT, "tool": "list_documents", "documents": []}
    client = _client(lambda _: httpx.Response(200, json={**body, **change}))
    with pytest.raises(OrinyxApiError, match="mission tool answer identity|invalid battleId"):
        call_mission_tool(
            client, battle_id=BATTLE, attempt_id=ATTEMPT, tool="list_documents", request_id=REQUEST
        )


@pytest.mark.parametrize(
    "status, code, message",
    [
        (
            409,
            "arena_tool_calls_used",
            "All 12 tool calls are used. The attempt can still be answered.",
        ),
        (409, "conflict", "This attempt has no tools."),
        (409, "conflict", "Attempt expired; start a new battle."),
        (404, "not_found", "Tool not found."),
        (422, "validation_error", "Wrong arguments for this tool."),
    ],
)
def test_engine_refusals_of_a_mission_tool_reach_the_caller_unchanged(status, code, message):
    envelope = {"error": {"code": code, "message": message, "details": []}}
    client = _client(lambda _: httpx.Response(status, json=envelope))
    with pytest.raises(OrinyxApiError) as error:
        call_mission_tool(
            client,
            battle_id=BATTLE,
            attempt_id=ATTEMPT,
            tool="search_documents",
            query="ward",
            request_id=REQUEST,
        )
    assert (error.value.status, error.value.code, error.value.message) == (status, code, message)


async def test_the_tool_cap_reaches_an_mcp_caller_with_its_code(monkeypatch):
    pytest.importorskip("mcp")
    from mcp import Client
    from orinyx_mcp.server import build_server, shared

    monkeypatch.setenv("ORINYX_ARENA_ENABLED", "true")
    message = "All 12 tool calls are used. The attempt can still be answered."

    def capped(_request):
        envelope = {"code": "arena_tool_calls_used", "message": message, "details": []}
        return httpx.Response(409, json={"error": envelope})

    with _client(capped) as client:
        async with Client(build_server(shared(client)), mode="legacy") as mcp_client:
            result = await mcp_client.call_tool(
                "call_arena_mission_tool",
                {
                    "battle_id": BATTLE,
                    "attempt_id": ATTEMPT,
                    "tool": "open_document",
                    "document_id": "D-01",
                    "request_id": REQUEST,
                },
            )
    assert result.is_error
    error = result.content[0].text
    assert "arena_tool_calls_used (409)" in error and message in error, error
