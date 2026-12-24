// The microphone manager opens a device only when told to: node --test tests/media.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { MicManager } from "../client/src/media.js";

function fakeDevices() {
  const tracks = [];
  const state = { calls: 0, tracks, fail: null };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      mediaDevices: {
        async getUserMedia() {
          state.calls++;
          if (state.fail) throw Object.assign(new Error("no"), { name: state.fail });
          const track = new EventTarget();
          Object.assign(track, {
            readyState: "live",
            stop: () => (track.readyState = "ended"),
            getSettings: () => ({}),
          });
          tracks.push(track);
          return { getAudioTracks: () => [track] };
        },
      },
    },
  });
  return state;
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const live = (state) => state.tracks.filter((track) => track.readyState === "live").length;

function manager(seen = []) {
  const mic = new MicManager({ onMic: (error) => seen.push(error) });
  mic.setClientOptions({});
  return mic;
}

test("connecting and initializing never open the microphone", async () => {
  const state = fakeDevices();
  const mic = manager();
  await mic.initialize();
  await mic.connect();
  await mic.disconnect();
  await mic.connect();
  assert.equal(state.calls, 0);
});

test("only enableMic(true) opens it, and muting or disconnecting releases it", async () => {
  const state = fakeDevices();
  const mic = manager();
  mic.enableMic(true);
  await settle();
  assert.equal(live(state), 1);
  mic.enableMic(false);
  assert.equal(live(state), 0);
  mic.enableMic(true);
  await settle();
  await mic.disconnect();
  await mic.connect();
  assert.equal(live(state), 0);
  assert.equal(state.calls, 2);
});

test("a permission granted after muting is thrown away", async () => {
  const state = fakeDevices();
  const mic = manager();
  mic.enableMic(true);
  mic.enableMic(false);
  await settle();
  assert.equal(live(state), 0);
});

test("a lost device is not replaced unasked", async () => {
  const state = fakeDevices();
  const seen = [];
  const mic = manager(seen);
  mic.enableMic(true);
  await settle();
  state.tracks[0].dispatchEvent(new Event("ended"));
  await settle();
  assert.equal(state.calls, 1);
  assert.equal(live(state), 0);
  assert.equal(seen.at(-1), "lost");
  assert.equal(mic.isMicEnabled, false);
});
