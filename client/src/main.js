import { PipecatClient } from "@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "@pipecat-ai/small-webrtc-transport";
import { api } from "./api.js";
import { createEvents } from "./events.js";
import { createHistory } from "./history.js";
import { MicManager } from "./media.js";
import { createSettings } from "./settings.js";
import { createTranscript } from "./transcript.js";
import { createWave } from "./wave.js";

const $ = (id) => document.getElementById(id);
const VOICE_KEY = "voice-assistant.voice";
const CHAT_KEY = "voice-assistant.chat";
const SIDEBAR_KEY = "voice-assistant.sidebar";
const MIC_START_KEY = "voice-assistant.mic-start"; // "on", or muted
// Opened on the computer that runs the assistant, rather than from another device.
const LOCAL_PAGE = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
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
let mics = null; // this connection's MicManager
// The experimental Speaker button: off for every new use of the microphone.
const speaker = { found: false, on: false, busy: false, note: "" };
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

const stored = {
  get(key) {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch {
      /* private window: the choice lasts until reload */
    }
  },
};

let chat = null; // the open chat's id; null until a new one has a message
let shared = []; // origins this chat may be sent to
let providers = { default: "", providers: [] };
let providerId = null;
let blocked = ""; // why this session can't talk to a model
let toolsReady = false; // a message typed before then would wait, or be lost
let settingsDirty = false;
let sessionSeen = false; // the server has said whether this session may talk
let autoMic = false; // the setting asks for the microphone once this connection is up
const transcript = createTranscript($("messages"), $("empty"));
const provider = () => providers.providers.find((p) => p.id === providerId);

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
  // Browsers give a page the microphone only over HTTPS or on localhost.
  $("mute").disabled = !ready || !!blocked || !window.isSecureContext;
  $("mute").querySelector(".label").textContent = muted ? "Start talking" : "Mute";
  $("mute").title = muted ? "Turn the microphone on" : "Mute microphone";
  $("mute").setAttribute("aria-label", $("mute").title);
  $("mute").setAttribute("aria-pressed", String(muted));
  $("speaker").hidden = muted || !live || !speaker.found;
  $("speaker").disabled = !ready || speaker.busy;
  $("speaker").setAttribute("aria-pressed", String(speaker.on));
  $("speaker-note").textContent = muted ? "" : speaker.note;
  $("speaker-note").hidden = muted || !speaker.note;
  $("stop").disabled = !ready || (activity !== "bot" && activity !== "thinking");
  $("send").disabled = !ready || !!blocked || !toolsReady || !$("input").value.trim();
  const end = phase === "ended" ? "Connect" : "Disconnect";
  $("end").querySelector(".label").textContent = end;
  $("end").title = end;
  $("end").dataset.call = phase === "ended" ? "off" : "on";
  $("connection").textContent = CONNECTION[phase];
  $("connection").dataset.phase = phase;
  const help = !window.isSecureContext
    ? "The microphone needs HTTPS. You can still type."
    : micError ? MIC_HELP[micError] : audioBlocked ? "Your browser paused audio." : "";
  $("notice").hidden = !help;
  $("notice-text").textContent = help;
  $("notice-action").textContent = "Enable sound";
  $("notice-action").hidden = !!micError || !window.isSecureContext; // Start talking is the way to try again
  diagnose("Connection", CONNECTION[phase]);
  diagnose("Microphone", micError ?? (muted ? "off" : live ? "on" : "starting"));
  const model = provider();
  $("remote").hidden = !model || model.local;
  if (model && !model.local) $("remote").textContent = `Remote model: this chat is sent to ${new URL(model.base_url).host}.`;
  wave.redraw();
}

/* ---------- tools ---------- */

let question = null; // the confirmation on screen

/** Say nothing while every tool server works; otherwise one button that leads to the fix. */
function showServers(servers) {
  const broken = servers.filter((s) => s.problem);
  const need = (s) => ({ signin: "sign in", expired: "sign in again", token: "needs token", refused: "token refused" })[s.state] ?? "unavailable";
  // A problem in mcp.json itself already says which server and why.
  $("tools").textContent = broken.length === 1
    ? `⚠ ${broken[0].name === "settings" ? broken[0].problem : `${broken[0].name}: ${need(broken[0])}`}`
    : `⚠ ${broken.length} tool servers need attention`;
  $("tools").title = broken.map((s) => `${s.name}: ${s.problem.replace(`${s.name}: `, "")}`).join("\n");
  $("tools").hidden = !broken.length;
  for (const { name, tools, problem } of servers) log.add("mcp server", { name, tools, problem });
}

let countdown = null;

function ask({ id, server, tool, arguments: args, seconds }) {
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
  let left = seconds;
  const tick = () => ($("confirm-left").textContent = left > 0 ? `in ${left--} seconds` : "now");
  if (left) {
    tick();
    countdown = setInterval(tick, 1000);
  }
  dialog.showModal();
  log.add("confirmation asked", { server, tool });
}

function closeQuestion() {
  clearInterval(countdown);
  question = null;
  if ($("confirm").open) $("confirm").close("");
}

$("confirm").onclose = () => {
  clearInterval(countdown);
  if (question === null) return;
  const ok = $("confirm").returnValue === "allow";
  if (phase === "ready") client?.sendClientMessage("confirm", { id: question, ok });
  log.add("confirmation answered", { allowed: ok });
  question = null;
};

function serverMessage(message) {
  if (message?.type === "session") {
    sessionSeen = true;
    blocked = message.blocked;
    fail(blocked);
    render();
    maybeStartMic();
  } else if (message?.type === "reply-failed") {
    // Nothing will be spoken, so stop saying "Thinking…".
    if (activity === "thinking") activity = "listening";
    render();
  } else if (message?.type === "problem") {
    fail(message.problem);
  } else if (message?.type === "servers") {
    toolsReady = true;
    showServers(message.servers);
    render();
  } else if (message?.type === "chat") {
    chat = message.chat.id;
    shared = message.chat.shared;
    stored.set(CHAT_KEY, chat);
    $("title").textContent = message.chat.title;
    history.select(chat);
    history.load();
  } else if (message?.type === "message") {
    if (message.message.chat === chat) transcript.upsert(message.message);
    if (message.message.role === "user") history.load();
  } else if (message?.type === "delta") transcript.delta(message.id, message.text);
  else if (message?.type === "mic-off") micOff(message.reason);
  else if (message?.type === "ended") sessionEnded(message.reason);
  else if (message?.type === "confirm") ask(message);
  else if (message?.type === "confirm-closed" && message.id === question) closeQuestion();
}

// The server is closing this session: signed out, or taken over elsewhere.
async function sessionEnded(reason) {
  await end();
  await api("GET", "voices").catch(() => {}); // goes to the sign-in page if signed out
  fail(reason);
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

/** A model off this computer gets a chat only after you agree. */
async function consent() {
  // Another tab may have changed it since this one looked.
  providers = await settings.providers().catch(() => providers);
  const model = provider();
  if (!model || model.local || model.problem) return true;
  if (shared.includes(model.origin)) return true;
  const dialog = $("consent");
  $("consent-name").textContent = `${model.name} (${model.model})`;
  $("consent-host").textContent = new URL(model.base_url).host;
  dialog.returnValue = "";
  dialog.showModal();
  await new Promise((done) => dialog.addEventListener("close", done, { once: true }));
  if (dialog.returnValue !== "yes") return false;
  shared = [...shared, model.origin];
  return true;
}

let attempt = 0; // only the newest request to connect goes through
let starting = null; // the connection being made

async function connect({ auto = false } = {}) {
  const mineAttempt = ++attempt;
  fail("");
  phase = "connecting";
  activity = "listening";
  muted = true;
  live = false;
  offReason = null;
  micError = null;
  blocked = "";
  sessionSeen = false;
  // Only opening a chat or clicking Connect may use the setting: never a reconnect of our
  // own, which could undo a microphone that was turned off.
  autoMic = auto && stored.get(MIC_START_KEY) === "on";
  toolsReady = false;
  $("tools").hidden = true;
  render();
  const agreed = await consent();
  if (mineAttempt !== attempt) return;
  if (!agreed) {
    phase = "ended";
    render();
    fail("Nothing was sent. Choose a model on this computer, or connect again to agree.");
    return;
  }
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
      else {
        render();
        manager.speakerAvailable().then(on((found) => {
          speaker.found = found;
          render();
        }));
      }
    }),
  });
  mics = manager;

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
        maybeStartMic();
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
        // A failed reply is shown on the message itself, in plain words.
        log.add("error", { fatal: !!message.data?.fatal });
        if (message.data?.fatal) fail("The connection failed. Connect again.");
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
    starting = mine.startBotAndConnect({
      endpoint: `${location.origin}/start`,
      requestData: {
        transport: "webrtc",
        body: { voice, chat, remote: !LOCAL_PAGE && matchMedia("(pointer: coarse)").matches, provider: providerId, consent: shared.includes(provider()?.origin) ? provider().origin : null },
      },
    });
    await starting;
  } catch (error) {
    if (client !== mine) return;
    await end();
    await api("GET", "voices").catch(() => {}); // goes to the sign-in page if signed out
    fail(`Could not connect: ${error?.message || "is the server running?"}`);
  }
}

async function end() {
  attempt++;
  const ending = client;
  const pending = starting;
  starting = null;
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
  // Disconnecting a half-made connection throws inside the library, so let it finish.
  await Promise.race([pending?.catch(() => {}), new Promise((done) => setTimeout(done, 8000))]);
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
  Object.assign(speaker, { found: false, on: false, busy: false, note: "" });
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

async function toggleSpeaker() {
  const manager = mics;
  if (!manager || muted || speaker.busy) return;
  const wanted = !speaker.on;
  speaker.busy = true;
  render();
  const done = await manager.setSpeaker(wanted);
  if (manager !== mics || muted) return; // muted or disconnected while switching
  speaker.busy = false;
  speaker.on = wanted && done;
  // Only the microphone is known. Which speaker plays cannot be read by a page.
  speaker.note = !done
    ? "Could not switch. Using the usual microphone."
    : wanted ? "Speakerphone requested. Listen to check: the page can't tell which speaker plays." : "";
  log.add("speaker button", { on: speaker.on, switched: done });
  render();
}

function stopSpeaking() {
  if (phase !== "ready") return;
  lastHeard = Date.now();
  log.add("stop speaking");
  client.sendClientMessage("stop-speaking", {});
  activity = "listening";
  render();
}

// Only for someone who ticked the setting, once per connection, on a visible page.
function maybeStartMic() {
  if (!autoMic || phase !== "ready" || !sessionSeen || blocked || document.hidden || !window.isSecureContext) return;
  autoMic = false;
  startTalking();
}

/* ---------- chats and models ---------- */

// Only models that are set up and switched on can be picked.
const offered = () => providers.providers.filter((p) => p.offered);

function showProviders() {
  if (!offered().some((p) => p.id === providerId)) {
    providerId = offered().some((p) => p.id === providers.default) ? providers.default : offered()[0]?.id ?? providers.default;
  }
  $("provider").replaceChildren(
    ...offered().map((p) => new Option(`${p.name}${p.model ? ` · ${p.model}` : ""}`, p.id))
  );
  if (!offered().length) $("provider").append(new Option("No model set up: see Settings", providerId));
  $("provider").value = providerId;
}

/** Show a chat (null: a new one) and start a session for it. */
let opening = 0;

async function openChat(id) {
  const mine = ++opening;
  await end();
  let found = null;
  if (id) found = await api("GET", `chats/${id}`).catch(() => null);
  if (mine !== opening) return; // another chat was picked meanwhile
  chat = found?.id ?? null;
  shared = found?.shared ?? [];
  const known = offered().some((p) => p.id === found?.provider);
  providerId = known ? found.provider : providers.default;
  stored.set(CHAT_KEY, chat);
  $("title").textContent = found?.title ?? "New chat";
  transcript.show(found?.messages ?? []);
  history.select(chat);
  showProviders();
  if (narrow.matches) sidebar(false);
  await connect({ auto: true });
}

const narrow = matchMedia("(max-width: 760px)");
const history = createHistory({
  list: $("chats"),
  open: (id) => id !== chat && openChat(id),
  removed: (id) => id === chat && openChat(null),
  renamed: (saved) => saved.id === chat && ($("title").textContent = saved.title),
  failed: fail,
});

function sidebar(open, remember = false) {
  document.body.classList.toggle("sidebar-open", open);
  $("sidebar-toggle").setAttribute("aria-expanded", String(open));
  if (remember) stored.set(SIDEBAR_KEY, open ? "open" : "closed");
}

const settings = createSettings({ changed: () => (settingsDirty = true) });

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
    $("sign-out").hidden = !info.signedIn;
    $("who").textContent = info.username ?? "";
    select.replaceChildren(...voices.map((id) => new Option(voiceName(id), id)));
    const saved = stored.get(VOICE_KEY);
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
  stored.set(VOICE_KEY, voice);
  if (phase === "ready") client?.sendClientMessage("set-voice", { voice });
};
$("preview").onclick = playPreview;
$("mic-start").checked = stored.get(MIC_START_KEY) === "on";
$("mic-start").onchange = () => stored.set(MIC_START_KEY, $("mic-start").checked ? "on" : null);
for (const tab of document.querySelectorAll("[role=tab]")) {
  tab.onclick = () => {
    for (const other of document.querySelectorAll("[role=tab]")) {
      other.setAttribute("aria-selected", String(other === tab));
      $(`tab-${other.dataset.tab}`).hidden = other !== tab;
    }
    // The event log is drawn only while it can be seen.
    if ((tab.dataset.tab === "diagnostics") === $("events").hidden) log.toggle();
  };
}
$("stop").onclick = $("wave-button").onclick = stopSpeaking;
async function openSettings(tab) {
  settingsDirty = false;
  $("settings").showModal();
  if (tab) document.querySelector(`[role=tab][data-tab="${tab}"]`)?.click();
  await settings.open(providerId).catch((error) => fail(error.message));
}
$("settings-open").onclick = () => openSettings();
$("tools").onclick = () => openSettings("tool-servers");

// Done, Escape and a click outside all close it, and none drops an edit unasked.
async function closeSettings() {
  if (settings.unsaved() && !confirm("Discard your unsaved changes?")) return;
  await settings.closing().catch((error) => fail(error.message));
  $("settings").close();
}
const outside = (event) => {
  const box = $("settings").getBoundingClientRect();
  return event.target === $("settings") && (event.clientX < box.left || event.clientX > box.right ||
    event.clientY < box.top || event.clientY > box.bottom);
};
let pressedOutside = false; // a text selection that ends outside is not a click there
// Braces matter: a handler that returns false cancels the click, so no box could be ticked.
$("settings").onpointerdown = (event) => {
  pressedOutside = outside(event);
};
$("settings").onclick = (event) => {
  if (pressedOutside && outside(event)) closeSettings();
};
$("settings-done").onclick = closeSettings;
$("settings").onkeydown = (event) => {
  if (event.key !== "Escape") return;
  event.preventDefault();
  closeSettings();
};
$("settings").oncancel = (event) => {
  event.preventDefault();
  closeSettings();
};
$("settings").onclose = async () => {
  stopPreview();
  if (!settingsDirty) return;
  // Changes to models and tools apply to a new session.
  await end();
  providers = await settings.providers();
  if (!provider()) providerId = providers.default;
  showProviders();
  await connect();
};
$("provider").onchange = async () => {
  await end();
  providerId = $("provider").value;
  await connect();
};
$("new-chat").onclick = () => openChat(null);
$("sidebar-toggle").onclick = () => sidebar(!document.body.classList.contains("sidebar-open"), true);
$("sidebar-close").onclick = $("scrim").onclick = () => sidebar(false, true);
addEventListener("keydown", (event) => {
  if (event.key === "Escape" && narrow.matches && !document.querySelector("dialog[open]")) sidebar(false);
});
$("input").oninput = () => {
  $("input").style.height = "auto";
  $("input").style.height = `${Math.min($("input").scrollHeight, 160)}px`;
  render();
};
$("input").onkeydown = (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  render();
  $("composer").requestSubmit();
};
$("composer").onsubmit = (event) => {
  event.preventDefault();
  const text = $("input").value.trim();
  if (!text || $("send").disabled) return;
  client.sendClientMessage("text", { text });
  $("input").value = "";
  $("input").style.height = "auto";
  log.add("typed", { characters: text.length });
  activity = "thinking";
  lastHeard = Date.now();
  render();
};
$("mute").onclick = () => (muted ? startTalking() : micOff(null));
$("end").onclick = () => (phase === "ended" ? connect({ auto: true }) : end());
$("speaker").onclick = toggleSpeaker;
$("notice-action").onclick = play;
addEventListener("pagehide", () => end());
document.addEventListener("freeze", () => micOff(null));
// A phone that locks or switches app must not keep listening.
document.addEventListener("visibilitychange", () => {
  if (document.hidden && matchMedia("(pointer: coarse)").matches) micOff(null);
  if (!document.hidden) maybeStartMic(); // a chat that connected out of sight
});
addEventListener("pageshow", (event) => event.persisted && connect());

// The list lies over the chat in a narrow window, so it does not stay open into one.
narrow.addEventListener("change", (event) => event.matches && sidebar(false));
sidebar(!narrow.matches && stored.get(SIDEBAR_KEY) !== "closed");
await loadVoices();
try {
  providers = await settings.providers();
} catch (error) {
  fail(error.message);
}
await history.load();
await openChat(stored.get(CHAT_KEY));
// Back from an MCP server's sign-in page.
const wanted = new URLSearchParams(location.search).get("settings");
if (wanted === "tool-servers") {
  window.history.replaceState(null, "", location.pathname);
  await openSettings(wanted);
}
