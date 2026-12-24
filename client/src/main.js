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
let t3 = false; // T3 mode has its own screen: a waveform and no transcript
let threads = []; // what the server says can be pinned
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
  $("text").disabled = $("send").disabled = !ready;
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
  renderTools();
  diagnose("Connection", CONNECTION[phase]);
  diagnose("Microphone", micError ?? (muted ? "off" : live ? "on" : "starting"));
  wave.redraw();
}

// Which conversation speech goes to, and what it may do there.
function renderTarget() {
  if (!t3) return;
  const known = !!tools && phase === "ready";
  $("target").hidden = !known;
  $("unavailable").hidden = !known || tools.available;
  $("unconfirmed").hidden = !known || !tools.available || tools.confirmed;
  if (!known) return void (document.body.dataset.target = "");
  const { pinned, available, mode } = tools;
  const { follow, uncertain } = tools;
  document.body.dataset.target = uncertain ? "uncertain" : pinned ? "pinned" : "dedicated";
  const dedicated = { chat: "Chat (no tools)", developer: "Developer (tools on)", unknown: "tools unconfirmed" };
  const where = !available
    ? "Conversation unavailable"
    : pinned
      ? `${follow ? "" : "Pinned · "}May have full access`
      : `Dedicated · ${dedicated[mode]}`;
  $("target").textContent = !follow
    ? where
    : uncertain
      ? "Following T3 · Not sure where you are, nothing is sent"
      : `Following T3 · ${where}`;
  $("mode-hint").textContent = pinned
    ? "Set by T3 for this thread. It may have full access."
    : "";
  renderAttachment();
}

function renderAttachment() {
  const current = tools?.follow ? "follow" : (tools?.pinned ?? "");
  const options = [new Option("Dedicated voice thread (default)", "")];
  options.push(...threads.map(({ id, label }) => new Option(label, id)));
  if (current && current !== "follow" && !threads.some(({ id }) => id === current)) {
    options.push(new Option($("title").textContent || "Unavailable conversation", current));
  }
  options.splice(1, 0, new Option("Follow T3 (whichever thread you open)", "follow"));
  $("attachment").replaceChildren(...options);
  $("attachment").value = current;
  $("attachment").disabled = !tools || phase !== "ready" || switching;
}

// threadId: a thread to pin, "follow", or nothing for the dedicated thread.
function setTarget(threadId, confirmed = false) {
  if (!client || phase !== "ready") return;
  fail("");
  switching = true;
  const follow = threadId === "follow";
  log.add("target requested", { follow, pinned: !follow && !!threadId });
  client.sendClientMessage(
    "set-target",
    follow ? { follow, confirmed } : { threadId: threadId || null, confirmed }
  );
  renderTools();
}

function confirmTarget(threadId, name) {
  $("target-name").textContent = name;
  $("target-confirm").returnValue = "";
  $("target-confirm").onclose = () => {
    if ($("target-confirm").returnValue === "ok") setTarget(threadId, true);
    else renderAttachment();
  };
  $("target-confirm").showModal();
}

function openSettings() {
  if (t3 && phase === "ready") client?.sendClientMessage("list-threads", {});
  $("settings").showModal();
}

function renderTools() {
  renderTarget();
  diagnose("Tool mode", tools && phase === "ready" && !tools.pinned ? tools.mode : "—");
  const shown = !!tools && phase === "ready";
  $("modes").hidden = !shown;
  $("mode-status").hidden = !shown;
  document.body.dataset.tools = shown ? tools.mode : "";
  if (!shown) return;
  const { mode, developerAllowed } = tools;
  $("mode-chat").setAttribute("aria-pressed", String(mode === "chat"));
  $("mode-developer").setAttribute("aria-pressed", String(mode === "developer"));
  const pinned = !!tools.pinned;
  $("mode-chat").disabled = switching || pinned;
  $("mode-developer").disabled = switching || pinned || !developerAllowed;
  // A pinned thread's tools are T3's business: never claim they are off.
  $("modes").hidden = $("mode-status").hidden = pinned;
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
  if (message?.type === "mic-off") {
    micOff(message.reason);
  } else if (message?.type === "t3-mode") {
    tools = {
      mode: message.mode,
      developerAllowed: message.developerAllowed === true,
      pinned: message.pinned ?? null,
      available: message.available !== false,
      confirmed: message.confirmed !== false,
      follow: message.follow === true,
      uncertain: message.uncertain ?? null,
    };
    $("title").textContent = document.title =
      message.title || (tools.available ? "Voice assistant" : "No conversation");
    // "unknown" is also the step in the middle of a switch.
    if (message.mode !== "unknown" || tools.pinned || tools.follow) switching = false;
    const { mode, follow, uncertain, available } = tools;
    log.add("tool mode", { mode, follow, uncertain, pinned: !!tools.pinned, available });
    render();
  } else if (message?.type === "t3-threads") {
    threads = message.threads;
    renderAttachment();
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
  if (t3) return line; // never shown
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
  muted = true;
  live = false;
  offReason = null;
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
  tools = null;
  switching = false;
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
  cutOff();
  botLine = null;
  lastHeard = Date.now();
  log.add("stop speaking");
  client.sendClientMessage("stop-speaking", {});
  activity = "listening";
  render();
}

function sendText(event) {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || phase !== "ready") return;
  lastHeard = Date.now();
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

// Rearrange the page once: attachment, mode and diagnostics live in Settings.
function useT3Screen() {
  t3 = true;
  document.body.dataset.kind = "t3";
  $("attachment-settings").hidden = $("diagnostics-settings").hidden = false;
  $("settings-under").hidden = false;
  $("wave-button").tabIndex = 0;
  $("wave-button").title = "Stop speaking";
  $("wave-button").setAttribute("aria-label", "Stop speaking");
  $("mode-slot").append($("modes"), $("mode-status"));
  $("diagnostics-settings").append($("events"));
  $("diagnostics").open = true;
  $("diagnostics-settings").ontoggle = () => {
    if ($("diagnostics-settings").open === $("events").hidden) log.toggle();
  };
}

async function loadVoices() {
  const select = $("voice");
  try {
    const info = await (await fetch("/api/voices")).json();
    const { voices, default: fallback, mode } = info;
    idleSeconds = info.idleSeconds ?? idleSeconds;
    if (mode === "t3") useT3Screen();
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
$("settings-open").onclick = $("settings-under").onclick = $("attach-elsewhere").onclick = openSettings;
$("wave-button").onclick = () => t3 && stopSpeaking();
$("start-fresh").onclick = () => {
  if (!client || phase !== "ready") return;
  fail("");
  switching = true;
  client.sendClientMessage("start-fresh", {});
  renderTools();
};
const FOLLOWED = "Whichever thread you open in T3";
$("confirm-target").onclick = () =>
  tools.follow
    ? confirmTarget("follow", FOLLOWED)
    : confirmTarget(tools.pinned, $("title").textContent);
$("attachment").onchange = () => {
  const choice = $("attachment");
  if (!choice.value) setTarget(null);
  else confirmTarget(choice.value, choice.value === "follow" ? FOLLOWED : choice.selectedOptions[0].text);
};
$("settings").onclose = stopPreview;
$("mute").onclick = () => (muted ? startTalking() : micOff(null));
$("end").onclick = () => (phase === "ended" ? connect() : end());
$("notice-action").onclick = play;
addEventListener("pagehide", () => end());
document.addEventListener("freeze", () => micOff(null));
addEventListener("pageshow", (event) => event.persisted && connect());

await loadVoices();
connect();
