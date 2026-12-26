import { PipecatClient } from "@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "@pipecat-ai/small-webrtc-transport";
import { createEvents } from "./events.js";
import { MicManager } from "./media.js";
import { createWave } from "./wave.js";

const $ = (id) => document.getElementById(id);
const VOICE_KEY = "voice-assistant.voice";
const MIC_HELP = {
  permissions: "Microphone is blocked. Allow it from the icon in the address bar, then try again.",
  "not-found": "No microphone found. Plug one in, then try again.",
  "in-use": "The microphone is busy in another application.",
  lost: "The microphone was disconnected.",
  unknown: "The microphone could not be started.",
};
const LABELS = {
  connecting: "Connecting…",
  permission: "Allow microphone access to talk",
  listening: "Listening",
  user: "Hearing you",
  thinking: "Thinking…",
  bot: "Speaking",
  muted: "Microphone off",
  ended: "Disconnected",
};
const CONNECTION = {
  connecting: "Connecting…",
  ready: "Connected",
  ended: "Disconnected",
};

const audio = $("bot-audio");
let client = null;
let phase = "ended"; // ended | connecting | ready
let activity = "listening"; // listening | user | thinking | bot
let muted = true; // only the Start talking button changes this to false
let live = false; // the browser has handed over a microphone
let offReason = null; // why it was turned off other than by Mute
let lastHeard = 0;
let idleSeconds = 180;
let micError = null;
let audioBlocked = false;
let voice = null;
let preview = null;
const wave = createWave($("wave"));
const diagnostics = new Map(); // shown in the Events drawer

function diagnose(label, value) {
  diagnostics.set(label, value);
  const list = $("diagnostics-list");
  list.replaceChildren(
    ...[...diagnostics].flatMap(([term, detail]) => {
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = term;
      dd.textContent = detail;
      return [dt, dd];
    })
  );
}

const log = createEvents({
  panel: $("events"),
  list: $("events-list"),
  filter: $("events-filter"),
  pause: $("events-pause"),
  clear: $("events-clear"),
});

const store = {
  get() {
    try {
      return localStorage.getItem(VOICE_KEY);
    } catch {
      return null;
    }
  },
  set(value) {
    try {
      localStorage.setItem(VOICE_KEY, value);
    } catch {
      /* private window: the choice lasts until reload */
    }
  },
};

function offText() {
  if (offReason === "idle") {
    const quiet = idleSeconds >= 120 ? `${Math.round(idleSeconds / 60)} minutes` : `${idleSeconds} seconds`;
    return `Microphone off after ${quiet} of quiet`;
  }
  if (offReason === "locked") return "Microphone off because the screen locked";
  return "Microphone off";
}

function render() {
  let state = activity;
  if (phase !== "ready") state = phase;
  else if (state === "listening" && muted) state = "muted";
  else if (state === "listening" && !live) state = "permission";
  document.body.dataset.state = state;
  document.body.dataset.mic = muted ? "off" : "on";
  $("status").textContent = state === "muted" ? offText() : LABELS[state];
  const ready = phase === "ready";
  $("mute").disabled = !ready;
  $("mute").querySelector(".label").textContent = muted ? "Start talking" : "Mute";
  $("mute").title = muted ? "Turn the microphone on" : "Mute microphone";
  $("mute").setAttribute("aria-label", $("mute").title);
  $("mute").setAttribute("aria-pressed", String(muted));
  $("stop").disabled = !ready || (activity !== "bot" && activity !== "thinking");
  const end = phase === "ended" ? "Connect" : "Disconnect";
  $("end").querySelector(".label").textContent = end;
  $("end").title = end;
  $("end").dataset.call = phase === "ended" ? "off" : "on";
  $("connection").textContent = CONNECTION[phase];
  $("connection").dataset.phase = phase;
  const help = micError ? MIC_HELP[micError] : audioBlocked ? "Your browser paused audio." : "";
  $("notice").hidden = !help;
  $("notice-text").textContent = help;
  $("notice-action").textContent = "Enable sound";
  $("notice-action").hidden = !!micError; // Start talking is the way to try again
  diagnose("Connection", CONNECTION[phase]);
  diagnose("Microphone", micError ?? (muted ? "off" : live ? "on" : "starting"));
  wave.redraw();
}

/* ---------- tools ---------- */

let question = null; // the confirmation on screen

function showServers(servers) {
  const broken = servers.filter((s) => s.problem);
  const ready = servers.filter((s) => s.tools).map((s) => s.name);
  const parts = ready.length ? [`Tools: ${ready.join(", ")}`] : [];
  parts.push(...broken.map((s) => `${s.name}: ${s.problem}`));
  $("tools").textContent = parts.join(" · ");
  $("tools").hidden = !parts.length;
  $("tools").className = broken.length ? "error" : "";
  for (const { name, tools, problem } of servers) log.add("mcp server", { name, tools, problem });
}

function ask({ id, server, tool, arguments: args }) {
  const dialog = $("confirm");
  closeQuestion();
  question = id;
  $("confirm-server").textContent = server;
  $("confirm-tool").textContent = tool;
  $("confirm-arguments").textContent = args;
  // A click already on its way to another button must not approve anything.
  $("confirm-allow").disabled = true;
  setTimeout(() => question === id && ($("confirm-allow").disabled = false), 700);
  dialog.returnValue = "";
  dialog.showModal();
  log.add("confirmation asked", { server, tool });
}

function closeQuestion() {
  question = null;
  if ($("confirm").open) $("confirm").close("");
}

$("confirm").onclose = () => {
  if (question === null) return;
  const ok = $("confirm").returnValue === "allow";
  if (phase === "ready") client?.sendClientMessage("confirm", { id: question, ok });
  log.add("confirmation answered", { allowed: ok });
  question = null;
};

function serverMessage(message) {
  if (message?.type === "mic-off") micOff(message.reason);
  else if (message?.type === "servers") showServers(message.servers);
  else if (message?.type === "confirm") ask(message);
  else if (message?.type === "confirm-closed" && message.id === question) closeQuestion();
  else if (message?.type === "tool") {
    log.add("tool", { server: message.server, tool: message.tool, status: message.status });
  }
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

/* ---------- audio out ---------- */

async function play() {
  if (!audio.srcObject) return;
  try {
    await audio.play();
    audioBlocked = false;
  } catch (error) {
    if (error.name === "NotAllowedError") audioBlocked = true;
  }
  render();
}
for (const type of ["pointerdown", "keydown"]) {
  addEventListener(type, () => {
    wave.resume();
    if (audioBlocked) play();
  });
}

/* ---------- session ---------- */

async function connect() {
  fail("");
  phase = "connecting";
  activity = "listening";
  muted = true;
  live = false;
  offReason = null;
  micError = null;
  $("tools").hidden = true;
  render();
  log.add("connecting");

  let mine = null;
  // Events from a session that has since been ended are ignored.
  const on = (handler) => (...args) => client === mine && handler(...args);
  const manager = new MicManager({
    onMic: on((error) => {
      micError = error;
      live = !error;
      log.add("microphone", { state: error ?? "ok" });
      if (error) micOff(null);
      else render();
    }),
  });

  mine = new PipecatClient({
    transport: new SmallWebRTCTransport({ mediaManager: manager }),
    enableMic: false,
    enableCam: false,
    callbacks: {
      onTransportStateChanged: on((state) => {
        diagnose("Transport", state);
        log.add("transport", { state });
        // A dropped connection never comes back with the microphone on.
        if (!muted && state !== "ready" && state !== "connected") micOff(null);
      }),
      onMicUpdated: on((device) => diagnose("Microphone device", device.label || "default")),
      onServerMessage: on(serverMessage),
      onMetrics: on((data) => {
        for (const { processor, value } of data.ttfb ?? []) {
          if (!value) continue;
          const step = `${processor.split("#")[0]} first byte`;
          log.add("timing", { step, seconds: +value.toFixed(3) });
        }
      }),
      onBotReady: on((data) => {
        diagnose("Server", `${data?.about?.library ?? "pipecat-ai"} ${data?.about?.library_version ?? ""}`);
        diagnose("Session started", new Date().toLocaleTimeString());
        diagnose("Speaker", "browser default");
        phase = "ready";
        micOff(null); // every connection starts with the microphone off
        // The preference may have changed while connecting.
        if (voice) mine.sendClientMessage("set-voice", { voice });
        render();
      }),
      onDisconnected: on(() => {
        muted = true;
        live = false;
        manager.disconnect();
        client = null;
        phase = "ended";
        audio.srcObject = null;
        audioBlocked = false;
        closeQuestion();
        wave.stop();
        log.add("disconnected");
        render();
      }),
      onError: on((message) => {
        const text = message.data?.message ?? "Something went wrong.";
        log.add("error", { message: text });
        fail(text);
      }),
      onTrackStarted: on((track, participant) => {
        if (track.kind !== "audio" || participant?.local) return;
        audio.srcObject = new MediaStream([track]);
        wave.start(track);
        play();
      }),
      onUserStartedSpeaking: on(() => {
        if (activity === "bot") log.add("interrupted by user");
        log.add("user started speaking");
        activity = "user";
        render();
      }),
      onUserStoppedSpeaking: on(() => {
        log.add("user stopped speaking");
        activity = "thinking";
        render();
      }),
      onBotStartedSpeaking: on(() => {
        log.add("bot started speaking");
        lastHeard = Date.now();
        activity = "bot";
        render();
      }),
      onBotStoppedSpeaking: on(() => {
        log.add("bot stopped speaking");
        lastHeard = Date.now();
        if (activity === "bot") activity = "listening";
        render();
      }),
      onUserTranscript: on((data) => {
        if (!data.final) return;
        if (data.text.trim()) lastHeard = Date.now();
        log.add("transcription", { characters: data.text.trim().length });
      }),
      onBotOutput: on((data) => {
        log.add("bot output", {
          characters: data.text.length,
          spoken: !!(data.spoken || !data.will_be_spoken),
        });
      }),
    },
  });
  client = mine;

  try {
    await mine.startBotAndConnect({
      endpoint: `${location.origin}/start`,
      requestData: { transport: "webrtc", body: { voice } },
    });
  } catch (error) {
    if (client !== mine) return;
    await end();
    fail(`Could not connect: ${error?.message || "is the server running?"}`);
  }
}

async function end() {
  const ending = client;
  micOff(null); // release the device before anything else can fail
  client = null;
  phase = "ended";
  audio.srcObject = null;
  audioBlocked = false;
  micError = null;
  closeQuestion();
  wave.stop();
  log.add("ended");
  render();
  await ending?.disconnect().catch(() => {});
}

// Called from the Start talking click and from nowhere else.
function startTalking() {
  if (phase !== "ready") return;
  muted = false;
  live = false;
  offReason = null;
  micError = null;
  lastHeard = Date.now();
  client.sendClientMessage("mic", { muted: false });
  client.enableMic(true);
  log.add("unmuted");
  render();
}

// Releases the microphone; the call and its history stay.
function micOff(reason) {
  const was = !muted;
  muted = true;
  live = false;
  if (reason) offReason = reason;
  client?.enableMic(false);
  if (phase === "ready") client?.sendClientMessage("mic", { muted: true });
  if (was) log.add("muted", { reason: reason ?? undefined });
  if (activity === "user") activity = "listening";
  render();
}

// The server enforces this too; this holds if it stops answering.
setInterval(() => {
  if (!muted && activity !== "bot" && Date.now() - lastHeard >= idleSeconds * 1000) micOff("idle");
}, 1000);

function stopSpeaking() {
  if (phase !== "ready") return;
  lastHeard = Date.now();
  log.add("stop speaking");
  client.sendClientMessage("stop-speaking", {});
  activity = "listening";
  render();
}

/* ---------- settings ---------- */

function voiceName(id) {
  const accent = id[0] === "b" ? "British" : "American";
  const name = id.slice(3);
  return `${name[0].toUpperCase()}${name.slice(1)} (${accent} ${id[1] === "f" ? "female" : "male"})`;
}

async function loadVoices() {
  const select = $("voice");
  try {
    const info = await (await fetch("/api/voices")).json();
    const { voices, default: fallback } = info;
    idleSeconds = info.idleSeconds ?? idleSeconds;
    select.replaceChildren(...voices.map((id) => new Option(voiceName(id), id)));
    const saved = store.get();
    voice = voices.includes(saved) ? saved : fallback;
    select.value = voice;
  } catch {
    fail("Could not load the voice list.");
  }
}

function stopPreview() {
  if (!preview) return;
  const { player } = preview;
  preview = null;
  player.pause();
  $("preview").textContent = "Preview";
}

function playPreview() {
  if (preview) return stopPreview();
  // So the assistant doesn't answer the preview. It stays off afterwards.
  if (!muted) micOff(null);
  const player = new Audio(`/api/voices/${encodeURIComponent($("voice").value)}/preview`);
  preview = { player };
  $("preview").textContent = "Stop";
  player.onended = player.onerror = () => preview?.player === player && stopPreview();
  player.play().catch(() => preview?.player === player && stopPreview());
}

$("voice").onchange = () => {
  stopPreview();
  voice = $("voice").value;
  store.set(voice);
  if (phase === "ready") client?.sendClientMessage("set-voice", { voice });
};
$("preview").onclick = playPreview;
$("preview").onclick = playPreview;
$("diagnostics-settings").ontoggle = () => {
  if ($("diagnostics-settings").open === $("events").hidden) log.toggle();
};
$("stop").onclick = $("wave-button").onclick = stopSpeaking;
$("settings-open").onclick = () => $("settings").showModal();
$("settings").onclose = stopPreview;
$("mute").onclick = () => (muted ? startTalking() : micOff(null));
$("end").onclick = () => (phase === "ended" ? connect() : end());
$("notice-action").onclick = play;
addEventListener("pagehide", () => end());
document.addEventListener("freeze", () => micOff(null));
addEventListener("pageshow", (event) => event.persisted && connect());

await loadVoices();
connect();
