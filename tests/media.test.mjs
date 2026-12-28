// The microphone manager opens a device only when told to: node --test tests/media.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { MicManager } from "../client/src/media.js";

function fakeDevices() {
  const tracks = [];
  const state = { calls: 0, tracks, fail: null, asked: [], devices: [], refuse: null };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      mediaDevices: {
        async enumerateDevices() {
          return state.devices;
        },
        async getUserMedia({ audio }) {
          state.calls++;
          state.asked.push({ audio, live: tracks.filter((t) => t.readyState === "live").length });
          if (state.refuse && audio.deviceId?.exact === state.refuse) {
            throw Object.assign(new Error("no"), { name: "NotReadableError" });
          }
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

const PHONE = [
  { kind: "audioinput", label: "Default", deviceId: "default" },
  { kind: "audioinput", label: "Speakerphone", deviceId: "loud" },
];
const PROCESSING = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };

async function talking(devices = PHONE) {
  const state = fakeDevices();
  state.devices = devices;
  const seen = [];
  const mic = manager(seen);
  mic.enableMic(true);
  await settle();
  return { state, mic, seen };
}

test("Speaker reopens the mic on the speakerphone, processing unchanged, and back", async () => {
  const { state, mic } = await talking();
  assert.deepEqual(state.asked[0].audio, PROCESSING, "off unless asked");
  assert.equal(await mic.speakerAvailable(), true);
  assert.equal(await mic.setSpeaker(true), true);
  assert.deepEqual(state.asked[1], { audio: { ...PROCESSING, deviceId: { exact: "loud" } }, live: 0 });
  assert.equal(await mic.setSpeaker(false), true);
  assert.deepEqual(state.asked[2], { audio: PROCESSING, live: 0 });
  assert.equal(live(state), 1);
});

test("muting turns Speaker off, and a switch in flight leaves nothing open", async () => {
  const { state, mic } = await talking();
  await mic.setSpeaker(true);
  mic.enableMic(false);
  mic.enableMic(true);
  await settle();
  assert.deepEqual(state.asked.at(-1).audio, PROCESSING);
  const switching = mic.setSpeaker(true);
  mic.enableMic(false);
  assert.equal(await switching, false);
  await settle();
  assert.equal(live(state), 0);
});

test("without a speakerphone, or if it will not open, the usual mic stays", async () => {
  const desktop = await talking([{ kind: "audioinput", label: "Speakerphone (Jabra)", deviceId: "x" }]);
  assert.equal(await desktop.mic.speakerAvailable(), false);
  assert.equal(await desktop.mic.setSpeaker(true), false);
  assert.equal(desktop.state.calls, 1);

  const { state, mic, seen } = await talking();
  state.refuse = "loud";
  assert.equal(await mic.setSpeaker(true), false);
  assert.equal(live(state), 1);
  assert.deepEqual(state.asked.at(-1).audio, PROCESSING);
  assert.equal(seen.at(-1), null, "not reported as a broken microphone");
});
