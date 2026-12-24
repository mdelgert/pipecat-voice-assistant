import { DeviceError } from "@pipecat-ai/client-js";

const AUDIO = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
const ERRORS = { NotAllowedError: "permissions", NotFoundError: "not-found", NotReadableError: "in-use" };

/**
 * Microphone-only media manager for SmallWebRTCTransport: plain getUserMedia.
 * A blocked or missing mic never fails the connection; it is reported through
 * onMicError and can be retried with client.enableMic(true).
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
  #enabled = true;
  #generation = 0;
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
    return this.#enabled ? this.#acquire() : Promise.resolve();
  }

  connect() {
    return this.initialize();
  }

  async disconnect() {
    this.#generation++; // discard a permission prompt that is answered later
    this.#pending = null;
    this.#track?.stop();
    this.#track = null;
  }

  // Muting releases the microphone: nothing is captured and nothing is sent.
  enableMic(enable) {
    this.#enabled = enable;
    if (enable) return void this.#acquire();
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
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: AUDIO });
    } catch (error) {
      if (generation !== this.#generation) return;
      const type = ERRORS[error.name] ?? "unknown";
      this.#callbacks.onDeviceError?.(new DeviceError(["mic"], type, error.message));
      this.onMic(type);
      return;
    }
    const [track] = stream.getAudioTracks();
    if (generation !== this.#generation || !this.#enabled) return track.stop();
    // Unplugged or revoked: drop it and try the next default device.
    track.addEventListener("ended", () => {
      if (this.#track !== track) return;
      this.#track = null;
      this.#acquire();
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
