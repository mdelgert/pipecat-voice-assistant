import { PipecatClient } from "@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "@pipecat-ai/small-webrtc-transport";
import { MicManager } from "./media.js";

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

  $("mute").disabled = phase !== "ready" || !!micError;
  $("mute").textContent = muted ? "Unmute" : "Mute";
  $("mute").setAttribute("aria-pressed", String(muted));
  $("end").textContent = phase === "ended" ? "Reconnect" : "End";

  const help = micError ? MIC_HELP[micError] : audioBlocked ? "Your browser paused audio." : "";
  $("notice").hidden = !help;
  $("notice-text").textContent = help;
  $("notice-action").textContent = micError ? "Try again" : "Enable sound";
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}

/* ---------- transcript ---------- */

let botLine = null;
let unspoken = []; // sentences announced by the bot that haven't finished playing

function addLine(who, text) {
  const line = document.createElement("p");
  line.className = who;
  line.textContent = text;
  const log = $("transcript");
  log.append(line);
  while (log.children.length > 50) log.firstChild.remove();
  log.scrollTop = log.scrollHeight;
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
  else botLine.textContent += ` ${text.trim()}`;
  $("transcript").scrollTop = $("transcript").scrollHeight;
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
  addEventListener(type, () => audioBlocked && play());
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
  render();

  let mine = null;
  // Events from a session that has since been ended are ignored.
  const on = (handler) => (...args) => client === mine && handler(...args);
  const manager = new MicManager({
    onMic: on((error) => {
      micError = error;
      render();
    }),
  });

  mine = new PipecatClient({
    transport: new SmallWebRTCTransport({ mediaManager: manager }),
    enableMic: true,
    enableCam: false,
    callbacks: {
      onBotReady: on(() => {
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
        render();
      }),
      onError: on((message) => fail(message.data?.message ?? "Something went wrong.")),
      onTrackStarted: on((track, participant) => {
        if (track.kind !== "audio" || participant?.local) return;
        audio.srcObject = new MediaStream([track]);
        play();
      }),
      onUserStartedSpeaking: on(() => {
        cutOff();
        activity = "user";
        botLine = null;
        render();
      }),
      onUserStoppedSpeaking: on(() => {
        activity = "thinking";
        render();
      }),
      onBotStartedSpeaking: on(() => {
        activity = "bot";
        render();
      }),
      onBotStoppedSpeaking: on(() => {
        if (activity === "bot") activity = "listening";
        render();
      }),
      onUserTranscript: on((data) => {
        if (!data.final) return;
        botLine = null;
        addLine("user", data.text.trim());
      }),
      onBotOutput: on(botSaid),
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
  render();
  await ending?.disconnect().catch(() => {});
}

function retryMic() {
  client?.enableMic(true);
  muted = false;
  render();
}

function setMuted(value) {
  muted = value;
  client?.enableMic(!value);
  if (value && activity === "user") activity = "listening";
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
$("settings-open").onclick = () => $("settings").showModal();
$("settings").onclose = stopPreview;
$("mute").onclick = () => setMuted(!muted);
$("end").onclick = () => (phase === "ended" ? connect() : end());
$("notice-action").onclick = () => (micError ? retryMic() : play());
addEventListener("pagehide", () => client?.disconnect());
addEventListener("pageshow", (event) => event.persisted && connect());

await loadVoices();
connect();
