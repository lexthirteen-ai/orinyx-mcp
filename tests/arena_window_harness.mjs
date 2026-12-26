// The reading rules of the Arena window, run against the script the window ships.
// Run by test_arena_window.py, which names the page in ARENA_WINDOW_HTML.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInThisContext } from "node:vm";

const html = readFileSync(process.env.ARENA_WINDOW_HTML, "utf8");
const script = html.match(/<script id="reader">([\s\S]*?)<\/script>/)[1];
const reader = runInThisContext(`(() => { ${script}; return ArenaReader; })()`);

const BATTLE = "97e5f2f9-0f10-471e-8bdd-5ac4a1438746";
const OTHER = "0b0f8a52-7a4e-4a39-9c1c-0a6a3a1f7d10";
const ATTEMPT = "55c63637-e34a-4213-b7b3-2f311962e2da";
const SECRET = "Synthetic claim nobody asked to see";
const MINUTE = 60_000;
const settle = () => new Promise((resolve) => setImmediate(resolve));
const refusal = (status, message = "x") =>
  Object.assign(new Error(message), { status });

/** A made-up engine. `record` adds events; `state` is what a snapshot says. */
function engine(battleId = BATTLE) {
  const self = {
    battleId, events: [], status: "open", reads: [], fail: {}, window: 500,
    attempt: { id: ATTEMPT, participant: "agent", status: "started",
      responseReceived: false, startedAt: "2026-01-01T00:00:00+00:00", result: null },
    record(...types) {
      for (const type of types) {
        self.events.push({ battleId, sequence: self.events.length + 1, type,
          timestamp: "2026-01-01T00:00:00+00:00" });
      }
    },
    async call(name, args) {
      self.reads.push([name, args]);
      const failure = self.fail[name];
      if (failure) throw failure;
      assert.equal(args.battle_id, battleId);
      if (name === "get_arena_battle") {
        return structuredClone({ battleId, domain: "arena_source_challenge", clinicalVerdict: false,
          status: self.status, cursor: self.events.length, parentBattleId: null,
          challenge: { id: "EGH-001", version: "1", title: "T", assertion: SECRET },
          attempts: [self.attempt] });
      }
      assert.equal(name, "get_arena_battle_events");
      if (self.events.length - args.after > self.window) throw refusal(410);
      return structuredClone({ events: self.events.slice(args.after) });
    },
    names: () => self.reads.map(([name]) => name),
  };
  self.record("battle_started", "attempt_started");
  return self;
}

function watch(source) {
  const host = { now: 0, hidden: false, timers: [], changes: 0 };
  host.watcher = reader.createWatcher({
    battleId: source.battleId, call: source.call, changed: () => { host.changes++; },
    now: () => host.now, hidden: () => host.hidden,
    schedule(callback, delay) {
      const timer = { callback, delay, cancelled: false };
      host.timers.push(timer);
      return () => { timer.cancelled = true; };
    },
  });
  host.next = async () => {
    const timer = host.timers.at(-1);
    assert.ok(timer && !timer.done && !timer.cancelled, "nothing is scheduled");
    timer.done = true;
    host.now += timer.delay;
    timer.callback();
    await settle();
  };
  host.visible = (value) => { host.hidden = !value; host.watcher.seen?.(); };
  host.idle = () => !host.timers.some((timer) => !timer.done && !timer.cancelled);
  return host;
}
const start = async (source) => { const host = watch(source); host.watcher.start(); await settle(); return host; };

test("the first read shows the battle and its events, without the challenge text", async () => {
  const host = await start(engine());
  const view = host.watcher.view();
  assert.equal(view.phase, "watching");
  assert.deepEqual(view.events.map((event) => event.sequence), [1, 2]);
  assert.equal(view.battle.title, "T");
  assert.ok(!JSON.stringify(view).includes(SECRET));
  assert.equal(host.timers.at(-1).delay, 5_000);
});

test("a step moves only when the engine says so", async () => {
  const source = engine();
  const host = await start(source);
  for (let i = 0; i < 3; i++) await host.next();
  assert.deepEqual(reader.steps(host.watcher.view().battle), ["done", "now", "todo", "todo"]);
  source.attempt.responseReceived = true;
  source.attempt.status = "evaluating";
  source.record("response_received", "evaluation_started");
  await host.next();
  assert.deepEqual(reader.steps(host.watcher.view().battle), ["done", "done", "now", "todo"]);
  assert.equal(host.watcher.view().events.length, 4);
});

test("a finished battle stops the reads, with every event read", async () => {
  const source = engine();
  const host = await start(source);
  source.attempt = { ...source.attempt, responseReceived: true, status: "resolved",
    result: { outcome: "pass", outcomeText: "Engine words." } };
  source.status = "completed";
  source.record("response_received", "evaluation_started", "attempt_resolved", "battle_completed");
  await host.next();
  const view = host.watcher.view();
  assert.equal(view.phase, "ended");
  assert.equal(view.events.length, 6);
  assert.ok(host.idle());
  assert.equal(reader.headline(view.battle), "Passed the structured checks");
  assert.deepEqual(reader.steps(view.battle), ["done", "done", "done", "done"]);
});

test("expiry without an event is noticed within six reads", async () => {
  const source = engine();
  const host = await start(source);
  source.status = "cancelled";
  source.attempt.status = "expired";
  for (let i = 0; i < 6 && !host.idle(); i++) await host.next();
  assert.equal(host.watcher.view().phase, "ended");
  assert.equal(reader.headline(host.watcher.view().battle), "Expired with no answer");
});

test("expiry with an event is noticed at once", async () => {
  const source = engine();
  const host = await start(source);
  source.status = "cancelled";
  source.attempt.status = "expired";
  source.record("attempt_expired");
  await host.next();
  assert.equal(host.watcher.view().phase, "ended");
  assert.equal(host.watcher.view().events.at(-1).type, "attempt_expired");
});

test("an event type this window does not know is kept and never breaks it", async () => {
  const source = engine();
  const host = await start(source);
  source.record("tool_called", "something_new");
  await host.next();
  assert.equal(host.watcher.view().phase, "watching");
  assert.equal(host.watcher.view().error, null);
  assert.equal(reader.eventName("something_new"), "Something new");
});

test("a failed read keeps the last state, says it is old and slows down", async () => {
  const source = engine();
  const host = await start(source);
  source.fail.get_arena_battle_events = refusal(503, "upstream");
  const delays = [];
  for (let i = 0; i < 5; i++) { await host.next(); delays.push(host.timers.at(-1).delay); }
  const view = host.watcher.view();
  assert.deepEqual(delays, [10_000, 20_000, 40_000, 60_000, 60_000]);
  assert.equal(view.stale, true);
  assert.ok(view.error);
  assert.equal(view.battle.status, "open");
  source.fail = {};
  await host.next();
  assert.equal(host.watcher.view().stale, false);
  assert.equal(host.watcher.view().error, null);
  assert.equal(host.timers.at(-1).delay, 5_000);
});

test("a first read that fails is an error, not an empty battle", async () => {
  const source = engine();
  source.fail.get_arena_battle = refusal(undefined, "offline");
  const host = await start(source);
  const view = host.watcher.view();
  assert.equal(view.phase, "loading");
  assert.equal(view.battle, null);
  assert.ok(view.error);
  assert.ok(!host.idle());
});

for (const status of [401, 403, 404]) {
  test(`a ${status} clears the battle and stops`, async () => {
    const source = engine();
    const host = await start(source);
    source.fail.get_arena_battle_events = refusal(status);
    await host.next();
    const view = host.watcher.view();
    assert.equal(view.phase, "refused");
    assert.equal(view.battle, null);
    assert.deepEqual(view.events, []);
    assert.ok(host.idle());
  });
}

test("a position that is too old continues from the snapshot and says so", async () => {
  const source = engine();
  for (let i = 0; i < 600; i++) source.record("tool_called");
  const host = await start(source);
  const view = host.watcher.view();
  assert.equal(view.phase, "watching");
  assert.equal(view.earlierMissing, true);
  assert.equal(view.error, null);
  source.record("tool_called");
  await host.next();
  assert.deepEqual(host.watcher.view().events.map((event) => event.sequence), [603]);
});

test("a lost event is never hidden: the gap is reported", async () => {
  const source = engine();
  const host = await start(source);
  const call = source.call;
  source.record("response_received", "evaluation_started");
  host.watcher.useCall(async (name, args) => {
    const page = await call(name, args);
    if (page.events) page.events = page.events.slice(1);
    return page;
  });
  await host.next();
  assert.equal(host.watcher.view().earlierMissing, true);
});

test("pages of events are followed to the end", async () => {
  const source = engine();
  const call = source.call;
  for (let i = 0; i < 8; i++) source.record("tool_called");
  source.call = async (name, args) => {
    const page = await call(name, args);
    if (page.events) page.events = page.events.slice(0, 4);
    return page;
  };
  const host = await start(source);
  assert.equal(host.watcher.view().events.length, 10);
  assert.equal(host.watcher.view().earlierMissing, false);
});

test("ten quiet minutes pause the window, and checking again resumes it", async () => {
  const source = engine();
  source.attempt.responseReceived = true; // answered, never scored, and it never expires
  const host = await start(source);
  while (!host.idle()) await host.next();
  assert.equal(host.watcher.view().phase, "quiet");
  assert.ok(host.now >= 10 * MINUTE && host.now < 11 * MINUTE, String(host.now));
  host.watcher.start();
  await settle();
  assert.equal(host.watcher.view().phase, "watching");
  assert.ok(!host.idle());
});

test("errors do not keep the window reading for ever either", async () => {
  const source = engine();
  const host = await start(source);
  source.fail.get_arena_battle_events = refusal(503);
  while (!host.idle()) await host.next();
  assert.equal(host.watcher.view().phase, "quiet");
  assert.equal(host.watcher.view().stale, true);
});

test("a hidden window makes no reads", async () => {
  const source = engine();
  const host = await start(source);
  const before = source.reads.length;
  host.hidden = true;
  for (let i = 0; i < 4; i++) await host.next();
  assert.equal(source.reads.length, before);
  host.hidden = false;
  await host.next();
  assert.ok(source.reads.length > before);
});

test("coming back after a long time hidden reads the status again before anything else", async () => {
  const source = engine();
  const host = await start(source);
  for (let i = 0; i < 2; i++) await host.next(); // past the early status read
  host.hidden = true;
  while (host.now < 30 * MINUTE) await host.next();
  source.status = "cancelled"; // expired while hidden, with no event
  source.attempt.status = "expired";
  host.hidden = false;
  await host.next();
  assert.equal(host.watcher.view().phase, "ended");
  assert.equal(reader.headline(host.watcher.view().battle), "Expired with no answer");
});

/** Past the early status read, so that the next reads are of events only. */
const settled = async (source) => {
  const host = await start(source);
  for (let i = 0; i < 2; i++) await host.next();
  return host;
};
const expireSilently = (source) => { source.status = "cancelled"; source.attempt.status = "expired"; };

test("a failed events read is not forgiven until the status is read again", async () => {
  const source = engine();
  const host = await settled(source);
  source.fail.get_arena_battle_events = refusal(503);
  await host.next();
  assert.equal(host.watcher.view().stale, true);
  source.fail = {};
  expireSilently(source);
  await host.next();
  assert.equal(host.watcher.view().phase, "ended");
});

test("a failed status read is tried again at the next read, and the warning stays until it works", async () => {
  const source = engine();
  const host = await settled(source);
  source.fail.get_arena_battle = refusal(503);
  for (let i = 0; i < 6 && !host.watcher.view().stale; i++) await host.next();
  assert.equal(host.watcher.view().stale, true);
  await host.next(); // events still work, and the status still does not
  assert.equal(host.watcher.view().stale, true);
  source.fail = {};
  expireSilently(source);
  await host.next();
  assert.equal(host.watcher.view().phase, "ended");
});

test("a read that comes much later than planned reads the status again", async () => {
  const source = engine();
  const host = await settled(source);
  host.now += 2 * MINUTE; // the browser suspended the page, and no read saw it hidden
  expireSilently(source);
  await host.next();
  assert.equal(host.watcher.view().phase, "ended");
});

test("coming back marks the state as old at once, and reads without waiting", async () => {
  const source = engine();
  const host = await settled(source);
  host.visible(false);
  expireSilently(source);
  const changes = host.changes;
  host.visible(true);
  assert.equal(host.watcher.view().stale, true);
  assert.equal(host.watcher.view().phase, "checking");
  assert.ok(host.changes > changes);
  await settle();
  assert.equal(host.watcher.view().phase, "ended");
  assert.equal(host.watcher.view().stale, false);
});

test("a read already under way when the window comes back does not count as a fresh one", async () => {
  const source = engine();
  const host = await settled(source);
  source.record("tool_called"); // so that the round reads the status too
  let release;
  host.watcher.useCall(async (...args) => {
    const body = await source.call(...args);
    if (args[0] === "get_arena_battle") await new Promise((go) => { release = go; });
    return body;
  });
  await host.next();
  host.visible(false);
  expireSilently(source);
  host.visible(true);
  host.watcher.useCall(source.call);
  release();
  await settle();
  assert.equal(host.watcher.view().battle.status, "open");
  assert.equal(host.watcher.view().stale, true);
  assert.equal(host.timers.at(-1).delay, 0);
  await host.next();
  assert.equal(host.watcher.view().phase, "ended");
});

test("a paused window says its state may be old", async () => {
  const host = await start(engine());
  while (!host.idle()) await host.next();
  assert.equal(host.watcher.view().phase, "quiet");
  assert.equal(host.watcher.view().stale, true);
  assert.equal(host.watcher.view().error, null);
});

test("coming back to a battle that is over reads nothing more", async () => {
  const source = engine();
  const host = await settled(source);
  source.record("attempt_expired");
  expireSilently(source);
  await host.next();
  const reads = source.reads.length;
  host.visible(false);
  host.visible(true);
  await settle();
  assert.equal(host.watcher.view().phase, "ended");
  assert.equal(host.watcher.view().stale, false);
  assert.equal(source.reads.length, reads);
});

test("coming back to a live battle goes on watching, even if the first read fails", async () => {
  const source = engine();
  const host = await start(source);
  host.hidden = true;
  while (host.now < 30 * MINUTE) await host.next();
  host.hidden = false;
  source.fail.get_arena_battle_events = refusal(503);
  await host.next();
  assert.ok(!host.idle());
  source.fail = {};
  await host.next();
  assert.equal(host.watcher.view().phase, "watching");
  assert.ok(!host.idle());
});

test("the status is read again before the window pauses", async () => {
  const source = engine();
  const host = await start(source);
  while (!host.idle()) { source.reads.length = 0; await host.next(); }
  assert.equal(host.watcher.view().phase, "quiet");
  assert.ok(source.names().includes("get_arena_battle"));
});

test("something new at the ten-minute read keeps the window watching", async () => {
  const source = engine();
  const host = await start(source);
  while (host.now + host.timers.at(-1).delay < 10 * MINUTE) await host.next();
  source.record("tool_called");
  await host.next();
  assert.ok(host.now >= 10 * MINUTE);
  assert.equal(host.watcher.view().phase, "watching");
  assert.ok(!host.idle());
});

test("checking again keeps the old-state warning until a read works", async () => {
  const source = engine();
  const host = await start(source);
  source.fail.get_arena_battle_events = refusal(503);
  while (!host.idle()) await host.next();
  source.fail = {};
  host.watcher.start();
  assert.equal(host.watcher.view().phase, "checking");
  assert.equal(host.watcher.view().stale, true);
  await settle();
  assert.equal(host.watcher.view().phase, "watching");
  assert.equal(host.watcher.view().stale, false);
});

test("an answer that is not being checked is not shown as being checked", () => {
  const attempt = { status: "started", responseReceived: true, result: null };
  assert.deepEqual(reader.steps({ status: "open", attempt }), ["done", "done", "todo", "todo"]);
});

test("a refusal met by another read clears the battle and stops", async () => {
  const host = await start(engine());
  host.watcher.refuse(refusal(401));
  const view = host.watcher.view();
  assert.equal(view.phase, "refused");
  assert.equal(view.error.status, 401);
  assert.equal(view.battle, null);
  assert.ok(host.idle());
});

test("a stopped window starts no further read", async () => {
  const source = engine();
  let release;
  const call = source.call;
  source.call = async (...args) => {
    const body = await call(...args);
    await new Promise((go) => { release = go; });
    return body;
  };
  const host = watch(source);
  host.watcher.start();
  await settle();
  host.watcher.stop();
  release();
  await settle();
  assert.deepEqual(source.names(), ["get_arena_battle"]);
});

test("a stopped window ignores an answer that arrives late", async () => {
  const source = engine();
  let release;
  const call = source.call;
  source.call = async (...args) => { await new Promise((go) => { release = go; }); return call(...args); };
  const host = watch(source);
  host.watcher.start();
  await settle();
  const changes = host.changes;
  host.watcher.stop();
  release();
  await settle();
  assert.equal(host.changes, changes);
  assert.equal(host.watcher.view().battle, null);
  assert.ok(host.idle());
});

test("starting twice never reads twice at once", async () => {
  const source = engine();
  const host = watch(source);
  host.watcher.start();
  host.watcher.start();
  await settle();
  assert.deepEqual(source.names(), ["get_arena_battle", "get_arena_battle_events"]);
});

test("another battle's record, or one that is not an Arena record, is refused", async () => {
  for (const change of [{ battleId: OTHER }, { clinicalVerdict: true }, { domain: "x" },
    { cursor: -1 }, { status: "new" }, { attempts: null }]) {
    const source = engine();
    const call = source.call;
    source.call = async (name, args) => {
      const body = await call(name, args);
      return name === "get_arena_battle" ? { ...body, ...change } : body;
    };
    const host = await start(source);
    assert.equal(host.watcher.view().battle, null, JSON.stringify(change));
    assert.ok(host.watcher.view().error);
  }
});

test("a pass is never called complete, verified or certified", () => {
  const base = { status: "completed", attempt: { status: "resolved", responseReceived: true } };
  const words = ["pass", "fail", "undetermined", "unparsed", "new"].map((outcome) =>
    reader.headline({ ...base, attempt: { ...base.attempt, result: { outcome } } }));
  assert.deepEqual(words, ["Passed the structured checks", "Did not pass", "Undetermined",
    "The answer could not be read", "Result recorded"]);
});

test("the engine's reason and its caveat are both shown", () => {
  const result = { outcome: "pass", outcomeText: "Review is still required.",
    challengeResult: { reasonText: "Right call, right evidence." } };
  assert.deepEqual(reader.reasons({ attempt: { result } }),
    ["Right call, right evidence.", "Review is still required."]);
  assert.deepEqual(reader.reasons({ attempt: { result: null } }), []);
});

test("a tool answer is read as data, and a tool error keeps its status", () => {
  const text = (value) => ({ content: [{ type: "text", text: value }] });
  assert.deepEqual(reader.decode(text('{"a":1}')), { a: 1 });
  assert.throws(() => reader.decode({ ...text("Error: not_found (404): No."), isError: true }),
    (error) => error.status === 404);
  assert.throws(() => reader.decode(text("not json")));
  assert.throws(() => reader.decode({}));
});
