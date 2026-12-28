import { DeviceError } from "@pipecat-ai/client-js";

const AUDIO = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
// What Chrome on Android calls its loudspeaker route. It is listed as a microphone,
// and no other way to ask for it exists. Desktop browsers have no device of this exact name.
const SPEAKER = "Speakerphone";
const ERRORS = { NotAllowedError: "permissions", NotFoundError: "not-found", NotReadableError: "in-use" };

/**
 * Microphone-only media manager for SmallWebRTCTransport: plain getUserMedia.
 * The mic is opened only by client.enableMic(true), which the page calls from a
 * click and nowhere else: connecting never opens it. A blocked, missing or lost
 * mic is reported through onMic.
 */
export class MicManager {
  supportsScreenShare = false;
  isCamEnabled = false;
  isSharingScreen = false;
  mediaSupport = { cam: false, screenShare: false };
  selectedMic = {};
  selectedCam = {};
  selectedSpeaker = {};

  #track = null;
  #pending = null;
  #enabled = false;
  #generation = 0;
  #speakerId = null; // set only while the Speaker button is on
  #callbacks = {};
  #onTrack = () => {};
  #onTrackStopped = () => {};

  constructor({ onMic }) {
    this.onMic = onMic;
  }

  get isMicEnabled() {
    return this.#enabled && this.#track !== null;
  }

  setClientOptions(options) {
    this.#callbacks = options.callbacks ?? {};
  }

  registerTrackCallbacks(onStarted, onStopped = () => {}) {
    this.#onTrack = onStarted;
    this.#onTrackStopped = onStopped;
  }

  tracks() {
    return { local: this.#track ? { audio: this.#track } : {} };
  }

  initialize() {
    return Promise.resolve();
  }

  connect() {
    return Promise.resolve();
  }

  async disconnect() {
    this.#enabled = false;
    this.#speakerId = null;
    this.#generation++; // discard a permission prompt that is answered later
    this.#pending = null;
    this.#track?.stop();
    this.#track = null;
  }

  // Muting releases the microphone: nothing is captured and nothing is sent.
  enableMic(enable) {
    this.#enabled = enable;
    if (enable) return void this.#acquire();
    this.#speakerId = null; // every unmute starts on the usual microphone
    this.#release();
  }

  async #speakerDevice() {
    const devices = await navigator.mediaDevices.enumerateDevices().catch(() => []);
    return devices.find((d) => d.kind === "audioinput" && d.label === SPEAKER && d.deviceId);
  }

  /** Whether there is a speakerphone route to ask for. Names show only once a mic is open. */
  async speakerAvailable() {
    return !!this.#track && !!(await this.#speakerDevice());
  }

  /**
   * Reopen the microphone as the speakerphone one, or as the usual one, with the same
   * processing. True if that one is now open; it says nothing about where sound plays.
   */
  async setSpeaker(on) {
    if (!this.#track) return false;
    const id = on ? (await this.#speakerDevice())?.deviceId : null;
    if ((on && !id) || !this.#track) return false; // none, or muted meanwhile
    this.#speakerId = id;
    this.#release(); // end this capture first, so the phone picks a route afresh
    await this.#acquire();
    return this.#track !== null && this.#speakerId === id;
  }

  #release() {
    this.#generation++; // drop a capture that is still being opened
    this.#pending = null;
    const track = this.#track;
    this.#track = null;
    if (!track) return;
    track.stop();
    this.#onTrackStopped(track, "audio");
  }

  #acquire() {
    if (this.#track) return Promise.resolve();
    const pending = (this.#pending ??= this.#open().finally(() => {
      if (this.#pending === pending) this.#pending = null;
    }));
    return pending;
  }

  async #open() {
    const generation = this.#generation;
    const speaker = this.#speakerId;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: speaker ? { ...AUDIO, deviceId: { exact: speaker } } : AUDIO,
      });
    } catch (error) {
      if (generation !== this.#generation) return;
      if (speaker) {
        this.#speakerId = null;
        return this.#open(); // carry on with the usual microphone
      }
      const type = ERRORS[error.name] ?? "unknown";
      this.#callbacks.onDeviceError?.(new DeviceError(["mic"], type, error.message));
      this.onMic(type);
      return;
    }
    const [track] = stream.getAudioTracks();
    if (generation !== this.#generation || !this.#enabled) return track.stop();
    // Unplugged or revoked: stop there. Another device is never opened unasked.
    track.addEventListener("ended", () => {
      if (this.#track !== track) return;
      this.#enabled = false;
      this.#speakerId = null;
      this.#track = null;
      track.stop();
      this.#onTrackStopped(track, "audio");
      this.onMic("lost");
    });
    this.#track = track;
    this.selectedMic = { deviceId: track.getSettings().deviceId, label: track.label };
    this.#callbacks.onMicUpdated?.(this.selectedMic);
    this.#onTrack(track, "audio");
    this.onMic(null);
  }

  async getAllMics() {
    const devices = await navigator.mediaDevices.enumerateDevices();
    return devices.filter((d) => d.kind === "audioinput");
  }
  async getAllCams() {
    return [];
  }
  async getAllSpeakers() {
    return [];
  }
  enableCam() {}
  enableScreenShare() {}
  updateMic() {}
  updateCam() {}
  updateSpeaker() {}
}
