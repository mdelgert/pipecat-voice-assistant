import { PipecatClient } from "@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "@pipecat-ai/small-webrtc-transport";
import { api, el } from "./api.js";
import { createHistory } from "./history.js";
import { CONNECT_SECONDS, watchLink } from "./link.js";
import { MicManager } from "./media.js";
import { createSettings } from "./settings.js";
import { createTranscript } from "./transcript.js";
import { createWave } from "./wave.js";

const $ = (id) => document.getElementById(id);
const VOICE_KEY = "voice-assistant.voice";
const CHAT_KEY = "voice-assistant.chat";
const SIDEBAR_KEY = "voice-assistant.sidebar";
const START_VOICE_KEY = "voice-assistant.start-voice"; // "off", else voice mode
const START_MUTED_KEY = "voice-assistant.start-muted"; // "on" or "off"
const OLD_MIC_KEY = "voice-assistant.mic-start"; // before there were two modes
const REPOSITORY = "https://github.com/mdelgert/pipecat-voice-assistant";
// Opened on the computer that runs the assistant, rather than from another device.
const LOCAL_PAGE = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
const MIC_HELP = {
  permissions: "Microphone is blocked. You can keep typing. To talk, allow it from the icon in the address bar, then press the microphone.",
  "not-found": "No microphone found. Plug one in, then try again.",
  "in-use": "The microphone is busy in another application.",
  lost: "The microphone was disconnected.",
  unknown: "The microphone could not be started.",
};
const NO_LINK = LOCAL_PAGE
  ? "No voice connection could be made. With no network connected, this computer needs the setup under “Without a network” in the README."
  : "No voice connection could be made. Check the network, then reconnect.";
const LABELS = {
  connecting: "Connecting…",
  reconnecting: "Reconnecting…",
  permission: "Allow microphone access to talk",
  listening: "Listening",
  user: "Hearing you",
  thinking: "Thinking…",
  bot: "Speaking",
  muted: "Microphone off",
  ended: "Disconnected",
};

const audio = $("bot-audio");
const wave = createWave($("wave"));
let micTrack = null; // for the waveform only
let client = null;
let phase = "ended"; // ended | connecting | ready
let linked = true; // false while a connection that was made is interrupted
let unwatch = null; // stops following it
let retry = false; // the connection was lost, not ended: try again when the network is back
let activity = "listening"; // listening | user | thinking | bot
let muted = true; // whether nothing is being captured
// The page's mode and the user's last word on the microphone; both outlast a
// reconnection. They start from the settings, in this browser.
let voiceMode = false;
let micWanted = false;
let live = false; // the browser has handed over a microphone
let offReason = null; // why it was turned off other than by Mute
let lastHeard = 0;
let idleSeconds = 180;
let micError = null;
let audioBlocked = false;
let voice = null;
let preview = null;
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

/** Once per browser: keep what someone had chosen before the two settings existed. */
function migrate() {
  if (stored.get(START_MUTED_KEY) !== null) return;
  const used = [VOICE_KEY, CHAT_KEY, SIDEBAR_KEY].some((key) => stored.get(key) !== null);
  // The microphone used to start off unless asked; only a new browser gets the new default.
  stored.set(START_MUTED_KEY, stored.get(OLD_MIC_KEY) !== "on" && used ? "on" : "off");
  stored.set(OLD_MIC_KEY, null);
}

/** What a new chat starts as. */
function startMode() {
  voiceMode = stored.get(START_VOICE_KEY) !== "off";
  micWanted = voiceMode && stored.get(START_MUTED_KEY) !== "on";
}

let chat = null; // the open chat's id; null until a new one has a message
let providers = { default: "", providers: [] };
let providerId = null;
let blocked = ""; // why this session can't talk to a model
let toolsReady = false; // a message typed before then would wait, or be lost
let settingsDirty = false;
let sessionSeen = false; // the server has said whether this session may talk
const transcript = createTranscript($("messages"));
const provider = () => providers.providers.find((p) => p.id === providerId);

function offText() {
  if (offReason === "idle") {
    const quiet = idleSeconds >= 120 ? `${Math.round(idleSeconds / 60)} minutes` : `${idleSeconds} seconds`;
    return `Microphone off after ${quiet} of quiet`;
  }
  if (offReason === "locked") return "Microphone off because the screen locked";
  return "Microphone off";
}

/** What the microphone button shows: idle, listening, speaking (the assistant) or muted. */
function micState() {
  if (phase !== "ready") return "idle";
  if (activity === "bot") return "speaking";
  return muted ? "muted" : "listening";
}

function render() {
  let state = activity;
  if (phase !== "ready") state = phase;
  else if (!linked) state = "reconnecting";
  else if (state === "listening" && voiceMode && muted) state = "muted";
  else if (state === "listening" && voiceMode && !live) state = "permission";
  document.body.dataset.state = state;
  document.body.dataset.phase = phase;
  document.body.dataset.mode = voiceMode ? "voice" : "text";
  document.body.dataset.mic = muted ? "off" : "on";
  // Nothing to say about a microphone that is simply off; why it went off is worth saying.
  $("status").textContent = state === "muted" ? (offReason ? offText() : "")
    : state === "listening" && !voiceMode ? "" : LABELS[state];
  const ready = phase === "ready";
  const typed = !!$("input").value.trim();
  const mic = $("mute");
  mic.hidden = !voiceMode;
  // Browsers give a page the microphone only over HTTPS or on localhost.
  mic.disabled = !ready || !!blocked || !window.isSecureContext;
  mic.dataset.micState = micState();
  mic.title = muted ? "Unmute microphone" : "Mute microphone";
  mic.setAttribute("aria-label", mic.title);
  // One place at the far right: voice mode while there is nothing typed, else Send.
  const mode = $("voice-mode");
  mode.hidden = typed;
  mode.disabled = !ready;
  mode.setAttribute("aria-pressed", String(voiceMode));
  mode.setAttribute("aria-label", voiceMode ? "Exit voice mode" : "Start voice mode");
  mode.title = `${voiceMode ? "Exit" : "Start"} voice mode (Ctrl+Shift+V)`;
  mode.dataset.speaking = String(activity === "bot" && voiceMode);
  $("send").hidden = !typed;
  $("voice-exit").hidden = !(voiceMode && typed); // leaving must not cost the draft
  $("stop").hidden = !(ready && voiceMode && activity === "bot");
  const source = !voiceMode || !linked ? null : activity === "bot" ? audio.srcObject?.getAudioTracks()[0] : !muted ? micTrack : null;
  wave.show(source ?? null);
  $("composer").dataset.wave = source && !$("input").value ? (activity === "bot" ? "speaking" : "listening") : "";
  // The waveform and the buttons already show these; keep the words for screen readers.
  $("status").classList.toggle("sr-only", state === "listening" || state === "user" || state === "bot");
  $("delete-chat").hidden = !chat;
  $("reconnect").hidden = phase !== "ended";
  $("send").disabled = !ready || !!blocked || !toolsReady || !typed;
  const help = !voiceMode ? ""
    : !window.isSecureContext ? "The microphone needs HTTPS. You can still type."
    : micError ? MIC_HELP[micError] : audioBlocked ? "Your browser paused audio." : "";
  $("notice").hidden = !help;
  $("notice-text").textContent = help;
  $("notice-action").textContent = "Enable sound";
  $("notice-action").hidden = !!micError || !window.isSecureContext; // the microphone button is the way to try again
  const model = provider();
  $("remote").hidden = !model || model.local;
  if (model && !model.local) $("remote").textContent = `Remote model: this chat is sent to ${new URL(model.base_url).host}.`;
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
  question = null;
};

function serverMessage(message) {
  if (message?.type === "session") {
    sessionSeen = true;
    blocked = message.blocked;
    fail(blocked);
    render();
    maybeStartMic();
  } else if (message?.type === "reply-done") {
    // In text mode no speech follows to end "Thinking…". A running tool means more is coming.
    if (!voiceMode && activity === "thinking" && !transcript.working()) activity = "listening";
    render();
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
    stored.set(CHAT_KEY, chat);
    $("title").textContent = message.chat.title;
    history.select(chat);
    history.load();
    render();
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
  micWanted = false; // like a dropped connection, it never comes back listening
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
  audio.muted = !voiceMode;
  if (!voiceMode || !audio.srcObject) return;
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

let attempt = 0; // only the newest request to connect goes through
let starting = null; // the connection being made

async function connect() {
  const mineAttempt = ++attempt;
  const limit = setTimeout(() => mineAttempt === attempt && lose(NO_LINK), CONNECT_SECONDS * 1000);
  fail("");
  retry = false;
  phase = "connecting";
  activity = "listening";
  muted = true;
  live = false;
  offReason = null;
  micError = null;
  blocked = "";
  sessionSeen = false;
  toolsReady = false;
  $("tools").hidden = true;
  render();
  // Another tab may have changed the models since this one looked.
  const latest = await settings.providers().catch(() => providers);
  if (mineAttempt !== attempt) return;
  providers = latest;
  if (!provider()) showProviders();
  render();
  let mine = null;
  // Events from a session that has since been ended are ignored.
  const on = (handler) => (...args) => client === mine && handler(...args);
  const manager = new MicManager({
    onMic: on((error) => {
      micError = error;
      live = !error;
      micTrack = error ? null : manager.tracks().local.audio ?? null;
      if (error) micOff(null);
      else render();
    }),
  });

  const transport = new SmallWebRTCTransport({ mediaManager: manager });
  mine = new PipecatClient({
    transport,
    enableMic: false,
    enableCam: false,
    callbacks: {
      onTransportStateChanged: on((state) => {
        // A dropped connection never comes back with the microphone on.
        if (!muted && state !== "ready" && state !== "connected") micOff(null);
      }),
      onConnected: on(() => {
        clearTimeout(limit);
        unwatch = watchLink(transport.pc, {
          changed: (up) => {
            linked = up;
            render();
          },
          lost: () => lose("The voice connection was lost."),
        });
      }),
      onServerMessage: on(serverMessage),
      onBotReady: on(() => {
        phase = "ready";
        releaseMic(); // every connection starts with nothing captured
        // The preference may have changed while connecting.
        if (voice) mine.sendClientMessage("set-voice", { voice });
        render();
        maybeStartMic();
      }),
      onDisconnected: on(() => {
        micWanted = false; // a dropped connection never comes back listening
        muted = true;
        live = false;
        manager.disconnect();
        stopWatching();
        client = null;
        phase = "ended";
        audio.srcObject = null;
        audioBlocked = false;
        closeQuestion();
        render();
      }),
      onError: on((message) => {
        // A failed reply is shown on the message itself, in plain words.
        if (message.data?.fatal) fail("The connection failed. Connect again.");
      }),
      onTrackStarted: on((track, participant) => {
        if (track.kind !== "audio" || participant?.local) return;
        audio.srcObject = new MediaStream([track]);
        play();
      }),
      onUserStartedSpeaking: on(() => {
        activity = "user";
        render();
      }),
      onUserStoppedSpeaking: on(() => {
        activity = "thinking";
        render();
      }),
      onBotStartedSpeaking: on(() => {
        lastHeard = Date.now();
        activity = "bot";
        render();
      }),
      onBotStoppedSpeaking: on(() => {
        lastHeard = Date.now();
        if (activity === "bot") activity = "listening";
        render();
      }),
      onUserTranscript: on((data) => {
        if (!data.final) return;
        if (data.text.trim()) lastHeard = Date.now();
      }),
    },
  });
  client = mine;

  try {
    starting = mine.startBotAndConnect({
      endpoint: `${location.origin}/start`,
      requestData: {
        transport: "webrtc",
        body: { voice, chat, speak: voiceMode, remote: !LOCAL_PAGE && matchMedia("(pointer: coarse)").matches, provider: providerId, consent: provider()?.origin ?? null },
      },
    });
    await starting;
  } catch (error) {
    if (client !== mine) return;
    await end();
    await api("GET", "voices").catch(() => {}); // goes to the sign-in page if signed out
    if (phase !== "ended") return; // connecting again already
    fail(`Could not connect: ${error?.message || "is the server running?"}`);
    retry = true;
  }
}

function stopWatching() {
  unwatch?.();
  unwatch = null;
  linked = true;
}

/** There is no voice connection, or no longer one. */
async function lose(message) {
  micWanted = false; // it does not come back listening
  const ended = end();
  retry = true;
  fail(message);
  await ended;
}

async function end() {
  attempt++;
  const ending = client;
  const pending = starting;
  starting = null;
  releaseMic(); // the device first, before anything else can fail
  stopWatching();
  client = null;
  phase = "ended";
  audio.srcObject = null;
  audioBlocked = false;
  micError = null;
  closeQuestion();
  render();
  // Disconnecting a half-made connection throws inside the library, so let it finish.
  await Promise.race([pending?.catch(() => {}), new Promise((done) => setTimeout(done, 8000))]);
  await ending?.disconnect().catch(() => {});
}

// Only for micWanted: the settings or the microphone button.
function startTalking() {
  if (phase !== "ready") return;
  muted = false;
  live = false;
  offReason = null;
  micError = null;
  lastHeard = Date.now();
  client.sendClientMessage("mic", { muted: false });
  client.enableMic(true);
  render();
}

// Releases the device; the mode, the session and the history stay.
function releaseMic() {
  muted = true;
  live = false;
  micTrack = null;
  client?.enableMic(false);
  if (phase === "ready") client?.sendClientMessage("mic", { muted: true });
  if (activity === "user") activity = "listening";
  render();
}

/** Muted until someone asks again: by the user, or for one of the reasons in `reason`. */
function micOff(reason) {
  micWanted = false;
  if (reason) offReason = reason;
  releaseMic();
}

function setVoiceMode(on) {
  if (phase !== "ready" || on === voiceMode) return;
  if (!on && activity === "bot") stopSpeaking();
  voiceMode = on;
  offReason = null;
  micError = null;
  micWanted = on && stored.get(START_MUTED_KEY) !== "on";
  client.sendClientMessage("speak", { on });
  if (on) {
    wave.resume();
    play();
    maybeStartMic();
  } else {
    stopPreview();
    audio.muted = true;
    audioBlocked = false;
    releaseMic();
  }
  render();
}

// The server enforces this too; this holds if it stops answering.
setInterval(() => {
  if (!muted && activity !== "bot" && Date.now() - lastHeard >= idleSeconds * 1000) micOff("idle");
}, 1000);

function stopSpeaking() {
  if (phase !== "ready") return;
  lastHeard = Date.now();
  client.sendClientMessage("stop-speaking", {});
  activity = "listening";
  render();
}

// Once the session can take it, and only on a page someone is looking at.
function maybeStartMic() {
  if (!voiceMode || !micWanted || !muted || phase !== "ready" || !sessionSeen || blocked || document.hidden || !window.isSecureContext) return;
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

async function openChat(id, fresh = false) {
  const mine = ++opening;
  await end();
  let found = null;
  if (id) found = await api("GET", `chats/${id}`).catch(() => null);
  if (mine !== opening) return; // another chat was picked meanwhile
  if (fresh) startMode();
  chat = found?.id ?? null;
  const known = offered().some((p) => p.id === found?.provider);
  providerId = known ? found.provider : providers.default;
  stored.set(CHAT_KEY, chat);
  $("title").textContent = found?.title ?? "New chat";
  transcript.show(found?.messages ?? []);
  history.select(chat);
  showProviders();
  if (narrow.matches) sidebar(false);
  await connect();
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
    $("version").replaceChildren(info.version ? el("a", { href: REPOSITORY, target: "_blank",
      rel: "noopener noreferrer", textContent: `Version ${info.version}` }) : "");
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
migrate();
startMode();
$("start-voice").checked = stored.get(START_VOICE_KEY) !== "off";
$("start-voice").onchange = () => stored.set(START_VOICE_KEY, $("start-voice").checked ? "on" : "off");
$("start-muted").checked = stored.get(START_MUTED_KEY) === "on";
$("start-muted").onchange = () => stored.set(START_MUTED_KEY, $("start-muted").checked ? "on" : "off");
for (const tab of document.querySelectorAll("[role=tab]")) {
  tab.onclick = () => {
    for (const other of document.querySelectorAll("[role=tab]")) {
      other.setAttribute("aria-selected", String(other === tab));
      $(`tab-${other.dataset.tab}`).hidden = other !== tab;
    }
    // These change only over https from another device; the note says so.
    $("guarded").hidden = !["models", "tool-servers", "instructions"].includes(tab.dataset.tab);
  };
}
async function openSettings(tab) {
  if (narrow.matches) sidebar(false);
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
  const mine = ++opening;
  await end();
  providers = await settings.providers().catch(() => providers);
  showProviders();
  if (mine === opening) await connect();
};
// Choosing a model is all it takes: the chat goes on with it, in the same mode.
$("provider").onchange = async () => {
  const mine = ++opening;
  providerId = $("provider").value;
  await end();
  if (mine === opening) await connect(); // not if another was picked meanwhile
};
$("new-chat").onclick = () => openChat(null, true);
$("sidebar-toggle").onclick = () => sidebar(!document.body.classList.contains("sidebar-open"), true);
$("sidebar-close").onclick = $("scrim").onclick = () => sidebar(false, true);
addEventListener("keydown", (event) => {
  if (event.ctrlKey && event.shiftKey && event.code === "KeyV" && !document.querySelector("dialog[open]")) {
    event.preventDefault();
    return setVoiceMode(!voiceMode);
  }
  if (event.key !== "Escape" || document.querySelector("dialog[open]") || $("chats").contains(event.target)) return;
  if (narrow.matches && document.body.classList.contains("sidebar-open")) sidebar(false);
  else if (activity === "bot" || activity === "thinking") stopSpeaking();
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
  activity = "thinking";
  lastHeard = Date.now();
  render();
};
$("mute").onclick = () => {
  if (!muted) return micOff(null);
  micWanted = true;
  startTalking();
};
$("voice-mode").onclick = () => setVoiceMode(!voiceMode);
$("voice-exit").onclick = () => {
  setVoiceMode(false);
  $("input").focus();
};
$("stop").onclick = stopSpeaking;
$("delete-chat").onclick = async () => {
  const id = chat;
  if (!id || !confirm(`Delete “${$("title").textContent}”? This can't be undone.`)) return;
  try {
    await api("DELETE", `chats/${id}`);
  } catch (error) {
    return fail(error.message);
  }
  await history.load();
  await openChat(null);
};
$("reconnect").onclick = () => connect();
$("notice-action").onclick = play;
addEventListener("pagehide", () => {
  micWanted = false; // coming back with Back does not listen again
  end();
});
document.addEventListener("freeze", () => micOff(null));
// A phone that locks or switches app must not keep listening.
document.addEventListener("visibilitychange", () => {
  if (document.hidden && matchMedia("(pointer: coarse)").matches) micOff(null);
  if (!document.hidden) maybeStartMic(); // a chat that connected out of sight
});
// Not in a hidden page: connecting ends the session of any other page.
addEventListener("online", () => retry && phase === "ended" && !document.hidden && connect());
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
