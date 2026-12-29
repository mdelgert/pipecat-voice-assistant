// When the page gives up on its voice connection: node --test tests/link.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { LOST_SECONDS, watchLink } from "../client/src/link.js";

function watched(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const pc = Object.assign(new EventTarget(), { connectionState: "connected" });
  const seen = [];
  const stop = watchLink(pc, { changed: (up) => seen.push(up), lost: () => seen.push("lost") });
  const become = (state) => {
    pc.connectionState = state;
    pc.dispatchEvent(new Event("connectionstatechange"));
  };
  return { seen, stop, become, wait: (seconds) => t.mock.timers.tick(seconds * 1000) };
}

test("the page gives up before the transport replaces the connection, at five seconds", () => {
  assert.ok(LOST_SECONDS < 5);
});

test("a drop shows at once and is given up on once, after the wait", (t) => {
  const { seen, become, wait } = watched(t);
  become("disconnected");
  assert.deepEqual(seen, [false]);
  wait(LOST_SECONDS - 0.1);
  assert.deepEqual(seen, [false]);
  wait(0.2);
  become("failed");
  wait(60);
  assert.deepEqual(seen, [false, "lost"]);
});

test("a short interruption is not a lost connection", (t) => {
  const { seen, become, wait } = watched(t);
  become("disconnected");
  wait(LOST_SECONDS - 1);
  become("connected");
  wait(60);
  assert.deepEqual(seen, [false, true]);
});

test("a failed connection is not waited for", (t) => {
  const { seen, become, wait } = watched(t);
  become("failed");
  wait(0.001);
  assert.deepEqual(seen, [false, "lost"]);
});

test("a session that was ended is not followed", (t) => {
  const { seen, stop, become, wait } = watched(t);
  become("disconnected");
  stop();
  wait(60);
  become("failed");
  wait(60);
  assert.deepEqual(seen, [false]);
});
