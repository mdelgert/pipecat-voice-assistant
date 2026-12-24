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
  unknown: "The microphone could not be started.",
};
const LABELS = {
  connecting: "Connecting…",
  permission: "Allow microphone access to talk",
  listening: "Listening",
  user: "Hearing you",
  thinking: "Thinking…",
  bot: "Speaking",
  muted: "Muted",
  nomic: "No microphone",
  ended: "Disconnected",
};
const CONNECTION = {
  connecting: "Connecting…",
  permission: "Waiting for the microphone",
  ready: "Connected",
  ended: "Disconnected",
};

const audio = $("bot-audio");
let client = null;
let phase = "ended"; // ended | connecting | ready
let activity = "listening"; // listening | user | thinking | bot
let muted = false;
let micError = null;
let audioBlocked = false;
let voice = null;
let preview = null;
let permission = null; // kept referenced so its onchange stays alive
// Only what the server has confirmed; null until it says this is T3 mode.
let tools = null; // { mode: "chat" | "developer" | "unknown", developerAllowed }
let switching = false;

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

function render() {
  let state = activity;
  if (phase !== "ready") state = phase;
  else if (state === "listening" && micError) state = "nomic";
  else if (state === "listening" && muted) state = "muted";
  document.body.dataset.state = state;
  $("status").textContent = LABELS[state];
  const ready = phase === "ready";
  $("mute").disabled = !ready || !!micError;
  $("mute").querySelector(".label").textContent = muted ? "Unmute" : "Mute";
  $("mute").title = muted ? "Unmute microphone" : "Mute microphone";
  $("mute").setAttribute("aria-label", $("mute").title);
  $("mute").setAttribute("aria-pressed", String(muted));
  $("text").disabled = $("send").disabled = !ready;
  $("stop").disabled = !ready || (activity !== "bot" && activity !== "thinking");
  $("end").querySelector(".label").textContent = phase === "ended" ? "Connect" : "End call";
  $("end").title = phase === "ended" ? "Connect" : "End call";
  $("end").dataset.call = phase === "ended" ? "off" : "on";
  $("connection").textContent = CONNECTION[phase];
  $("connection").dataset.phase = phase;
  if (muted && ready && activity === "listening") $("status").textContent = "Muted — microphone off";

  const help = micError ? MIC_HELP[micError] : audioBlocked ? "Your browser paused audio." : "";
  $("notice").hidden = !help;
  $("notice-text").textContent = help;
  $("notice-action").textContent = micError ? "Try again" : "Enable sound";
  renderTools();
  diagnose("Connection", CONNECTION[phase]);
  diagnose("Microphone", micError ?? (muted ? "off (muted)" : ready ? "on" : "—"));
  wave.redraw();
}

function renderTools() {
  diagnose("Tool mode", tools && phase === "ready" ? tools.mode : "—");
  const shown = !!tools && phase === "ready";
  $("modes").hidden = !shown;
  $("mode-status").hidden = !shown;
  document.body.dataset.tools = shown ? tools.mode : "";
  if (!shown) return;
  const { mode, developerAllowed } = tools;
  $("mode-chat").setAttribute("aria-pressed", String(mode === "chat"));
  $("mode-developer").setAttribute("aria-pressed", String(mode === "developer"));
  $("mode-chat").disabled = switching;
  $("mode-developer").disabled = switching || !developerAllowed;
  $("mode-developer").title = developerAllowed
    ? ""
    : "Disabled on the server. Start it with T3_ALLOW_TOOLS=1 to allow this.";
  $("mode-status").textContent = switching
    ? "Switching…"
    : { chat: "Tools off", developer: "Tools on", unknown: "Tools unconfirmed" }[mode];
}

function requestMode(mode) {
  if (!client || phase !== "ready" || switching) return;
  fail("");
  switching = true;
  log.add("mode requested", { mode });
  client.sendClientMessage("set-mode", { mode, confirmed: mode === "developer" });
  renderTools();
}

function serverMessage(message) {
  if (message?.type === "t3-mode") {
    tools = { mode: message.mode, developerAllowed: message.developerAllowed === true };
    if (message.title) $("title").textContent = document.title = message.title;
    // "unknown" is also the step in the middle of a switch.
    if (message.mode !== "unknown") switching = false;
    log.add("tool mode", tools);
    render();
  } else if (message?.type === "t3-event") {
    log.add(message.name, message.data);
    if (message.name === "error") {
      switching = false;
      fail(message.data?.message ?? "Something went wrong.");
      renderTools();
    }
  }
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

/* ---------- transcript ---------- */

let botLine = null;
let unspoken = []; // sentences announced by the bot that haven't finished playing

// A shorter or taller transcript (the Events drawer, a notice, the window)
// must not lose the reader's place at the bottom.
let pinned = true;
const gap = (box) => box.scrollHeight - box.scrollTop - box.clientHeight;
$("transcript").onscroll = (event) => (pinned = gap(event.target) < 48);
new ResizeObserver(([{ target }]) => pinned && (target.scrollTop = target.scrollHeight)).observe(
  $("transcript")
);

// Follow new text only if the reader is already at the bottom.
function keepBottom(change) {
  const box = $("transcript");
  const follow = gap(box) < 48;
  change();
  if (follow) box.scrollTop = box.scrollHeight;
}

function addLine(who, text) {
  const message = document.createElement("article");
  const role = document.createElement("div");
  const line = document.createElement("p");
  const time = document.createElement("time");
  role.className = `role ${who}`;
  role.textContent = who === "bot" ? "assistant" : "user";
  line.className = who;
  line.textContent = text;
  time.textContent = new Date().toLocaleTimeString();
  message.append(role, line, time);
  keepBottom(() => {
    const box = $("transcript");
    box.append(message);
    while (box.children.length > 50) box.firstChild.remove();
  });
  return line;
}

// Kokoro reports each sentence twice: before it plays and once it has.
function botSaid({ text, spoken, will_be_spoken }) {
  if (will_be_spoken && !spoken) return void unspoken.push(text);
  unspoken.shift();
  appendBot(text);
}

// Show the sentence the user talked over, which never counts as spoken.
function cutOff() {
  if (activity === "bot" && unspoken.length) appendBot(`${unspoken[0].trim().replace(/[.!?]+$/, "")}…`);
  unspoken = [];
}

function appendBot(text) {
  if (!botLine) botLine = addLine("bot", text.trim());
  else keepBottom(() => (botLine.textContent += ` ${text.trim()}`));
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
  muted = false;
  micError = null;
  botLine = null;
  unspoken = [];
  tools = null;
  switching = false;
  render();
  log.add("connecting");

  let mine = null;
  // Events from a session that has since been ended are ignored.
  const on = (handler) => (...args) => client === mine && handler(...args);
  const manager = new MicManager({
    onMic: on((error) => {
      micError = error;
      log.add("microphone", { state: error ?? "ok" });
      render();
    }),
  });

  mine = new PipecatClient({
    transport: new SmallWebRTCTransport({ mediaManager: manager }),
    enableMic: true,
    enableCam: false,
    callbacks: {
      onTransportStateChanged: on((state) => {
        diagnose("Transport", state);
        log.add("transport", { state });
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
        // The preference may have changed while connecting.
        if (voice) mine.sendClientMessage("set-voice", { voice });
        render();
      }),
      onDisconnected: on(() => {
        client = null;
        phase = "ended";
        audio.srcObject = null;
        audioBlocked = false;
        tools = null;
        switching = false;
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
        cutOff();
        activity = "user";
        botLine = null;
        render();
      }),
      onUserStoppedSpeaking: on(() => {
        log.add("user stopped speaking");
        activity = "thinking";
        render();
      }),
      onBotStartedSpeaking: on(() => {
        log.add("bot started speaking");
        activity = "bot";
        render();
      }),
      onBotStoppedSpeaking: on(() => {
        log.add("bot stopped speaking");
        if (activity === "bot") activity = "listening";
        render();
      }),
      onUserTranscript: on((data) => {
        if (!data.final) return;
        log.add("transcription", { characters: data.text.trim().length });
        botLine = null;
        addLine("user", data.text.trim());
      }),
      onBotOutput: on((data) => {
        log.add("bot output", {
          characters: data.text.length,
          spoken: !!(data.spoken || !data.will_be_spoken),
        });
        botSaid(data);
      }),
    },
  });
  client = mine;

  permission = await navigator.permissions?.query({ name: "microphone" }).catch(() => null);
  if (client !== mine) return;
  if (permission?.state === "prompt") {
    phase = "permission";
    render();
  }
  if (permission) {
    permission.onchange = on(() => {
      if (phase === "permission") phase = "connecting";
      // Allowed later from the browser's site settings: start the mic.
      if (permission.state === "granted" && micError) retryMic();
      render();
    });
  }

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
  client = null;
  phase = "ended";
  audio.srcObject = null;
  audioBlocked = false;
  micError = null;
  tools = null;
  switching = false;
  wave.stop();
  log.add("ended");
  render();
  await ending?.disconnect().catch(() => {});
}

function retryMic() {
  setMuted(false);
}

function setMuted(value) {
  muted = value;
  // Releases the mic, or takes it again; the call and its history stay.
  client?.enableMic(!value);
  if (phase === "ready") client?.sendClientMessage("mic", { muted: value });
  log.add(value ? "muted" : "unmuted");
  if (value && activity === "user") activity = "listening";
  render();
}

function stopSpeaking() {
  if (phase !== "ready") return;
  cutOff();
  botLine = null;
  log.add("stop speaking");
  client.sendClientMessage("stop-speaking", {});
  activity = "listening";
  render();
}

function sendText(event) {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || phase !== "ready") return;
  cutOff(); // a typed message interrupts, like speaking does
  botLine = null;
  addLine("user", text);
  log.add("text sent", { characters: text.length });
  client.sendText(text);
  $("text").value = "";
  activity = "thinking";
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
    const { voices, default: fallback } = await (await fetch("/api/voices")).json();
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
  const { player, restore } = preview;
  preview = null;
  player.pause();
  restore();
  $("preview").textContent = "Preview";
}

function playPreview() {
  if (preview) return stopPreview();
  // Mute the mic meanwhile so the assistant doesn't answer the preview.
  const session = client;
  const wasMuted = muted;
  if (session && phase === "ready") setMuted(true);
  const player = new Audio(`/api/voices/${encodeURIComponent($("voice").value)}/preview`);
  preview = {
    player,
    restore: () => session && session === client && !wasMuted && setMuted(false),
  };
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
$("mode-chat").onclick = () => tools?.mode !== "chat" && requestMode("chat");
$("mode-developer").onclick = () => {
  if (tools?.mode === "developer" || !tools?.developerAllowed) return;
  $("developer-confirm").returnValue = "";
  $("developer-confirm").showModal();
};
$("developer-confirm").onclose = () => {
  if ($("developer-confirm").returnValue === "ok") requestMode("developer");
};
$("events-open").onclick = $("events-close").onclick = () =>
  $("events-open").setAttribute("aria-expanded", String(log.toggle()));
$("composer").onsubmit = sendText;
$("stop").onclick = stopSpeaking;
$("settings-open").onclick = () => $("settings").showModal();
$("settings").onclose = stopPreview;
$("mute").onclick = () => setMuted(!muted);
$("end").onclick = () => (phase === "ended" ? connect() : end());
$("notice-action").onclick = () => (micError ? retryMic() : play());
addEventListener("pagehide", () => client?.disconnect());
addEventListener("pageshow", (event) => event.persisted && connect());

await loadVoices();
connect();
