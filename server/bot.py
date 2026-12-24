"""Pipecat voice agent (official web quickstart, local speech services).

Pipeline: SmallWebRTC -> Silero VAD / Smart Turn -> Whisper -> Ollama -> Kokoro.
With VOICE_MODE=t3 a thread in the local T3 Code server answers instead of Ollama.
Start it with ../start.sh, which sets the cache and CUDA library paths.
"""

import asyncio
import io
import json
import os
import time
import urllib.request
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

# ONNX Runtime (VAD, turn detection, Kokoro) reports to Microsoft unless this is
# set before it is first imported.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import numpy as np
import soundfile as sf
from dotenv import load_dotenv
from fastapi import HTTPException, Response
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from loguru import logger
from pipecat.frames.frames import (
    BotSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InputAudioRawFrame,
    LLMRunFrame,
    MetricsFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
    TTSUpdateSettingsFrame,
    UninterruptibleFrame,
)
from pipecat.metrics.metrics import ProcessingMetricsData, TTFBMetricsData
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.ollama.llm import OLLamaLLMService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.workers.runner import WorkerRunner

from mic import MicSession, idle_seconds, screen_locked
from t3_client import T3Client, T3Error
from t3_voice import T3VoiceProcessor

load_dotenv()  # the environment and the saved config win over server/.env

MODE = os.getenv("VOICE_MODE", "local")
if MODE not in ("local", "t3"):
    raise SystemExit("VOICE_MODE must be local or t3")
T3 = T3Client() if MODE == "t3" else None  # shared by every session
if T3:
    T3.clean_up()
    T3.revoke_old_sessions()

ROOT = Path(__file__).resolve().parent.parent
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3-turbo")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_heart")
KOKORO_DIR = ROOT / "models" / "kokoro"
CLIENT_DIR = ROOT / "client" / "dist"
IDLE_SECONDS = idle_seconds(os.getenv("VOICE_IDLE_SECONDS"))
# Only one page may use the microphone; a newer one ends the older session.
ACTIVE: set[WorkerRunner] = set()
PREVIEW_TEXT = "Hi, this is how I sound. What would you like to talk about?"
METRICS_FILE = ROOT / "logs" / "metrics.jsonl"

SYSTEM_PROMPT = (
    "You are a helpful voice assistant running entirely on the user's own computer. "
    "Your replies are spoken aloud: use plain sentences with no emojis, lists or markdown. "
    "Keep replies to one to three short sentences unless the user asks for more."
)

# Models load once per process and are shared by every session, so reconnecting
# (or opening a second tab) never puts a second Whisper on the GPU.
logger.info(f"Loading Whisper {WHISPER_MODEL} on CUDA")
_whisper = WhisperModel(WHISPER_MODEL, device="cuda", compute_type="int8_float16")
list(_whisper.transcribe(np.zeros(16000, dtype=np.float32), language="en")[0])  # warm CUDA


class SharedWhisperSTTService(WhisperSTTService):
    """WhisperSTTService that reuses the process-wide model."""

    _discard_up_to = 0

    def _load(self):
        self._model = _whisper

    def discard_pending(self):
        """Forget speech that hasn't been transcribed and passed on yet."""
        self._speech_buffer.stop()
        self._discard_up_to = self._segment_count

    async def _push_segment_frames(self, audio: bytes):
        if self._transcribing_segment > self._discard_up_to:
            await super()._push_segment_frames(audio)


class MicGate(FrameProcessor):
    """Drop microphone audio unless the user has turned the microphone on."""

    def __init__(self):
        super().__init__()
        self.muted = True  # until the client's Start talking
        self._rate = 16000

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self._rate = frame.sample_rate
            if self.muted:
                return
        await self.push_frame(frame, direction)

    async def mute(self):
        """Close the gate, then end any half-heard speech with a second of silence.

        With the browser sending nothing, voice activity detection would
        otherwise stay in mid-sentence and join it to what is said after unmuting.
        """
        self.muted = True
        chunk = bytes(self._rate // 50 * 2)
        for _ in range(50):
            await self.push_frame(InputAudioRawFrame(chunk, self._rate, 1))


_kokoro = Kokoro(str(KOKORO_DIR / "kokoro-v1.0.onnx"), str(KOKORO_DIR / "voices-v1.0.bin"))
# Replies are in English, so offer only the American and British voices.
VOICES = [v for v in _kokoro.get_voices() if v.startswith(("af_", "am_", "bf_", "bm_"))]
DEFAULT_VOICE = KOKORO_VOICE if KOKORO_VOICE in VOICES else "af_heart"


def voice_settings(voice: str) -> KokoroTTSService.Settings:
    language = Language.EN_GB if voice.startswith("b") else Language.EN
    return KokoroTTSService.Settings(voice=voice, language=language)


class VoiceUpdateFrame(TTSUpdateSettingsFrame, UninterruptibleFrame):
    """A voice change that survives an interruption happening around it."""


class SharedKokoroTTSService(KokoroTTSService):
    """KokoroTTSService that reuses one ONNX session (CPU, so no extra VRAM)."""

    def __init__(self, **kwargs):
        super().__init__(
            model_path=str(KOKORO_DIR / "kokoro-v1.0.onnx"),
            voices_path=str(KOKORO_DIR / "voices-v1.0.bin"),
            **kwargs,
        )
        self._kokoro = _kokoro


def warm_llm() -> None:
    """Load the LLM into Ollama so the first reply doesn't pay the load time."""
    body = json.dumps({"model": OLLAMA_MODEL, "keep_alive": "10m"}).encode()
    try:
        urllib.request.urlopen(f"{OLLAMA_URL}/api/generate", body, timeout=120).read()
    except OSError as error:
        logger.error(f"Ollama warmup failed at {OLLAMA_URL}: {error}")


class MetricsFile(BaseObserver):
    """Append each service's TTFB and processing time to logs/metrics.jsonl."""

    def __init__(self):
        super().__init__(observe_every_push=False)

    async def on_push_frame(self, data: FramePushed):
        if not isinstance(data.frame, MetricsFrame):
            return
        for metric in data.frame.data:
            if isinstance(metric, (TTFBMetricsData, ProcessingMetricsData)) and metric.value:
                kind = "ttfb" if isinstance(metric, TTFBMetricsData) else "processing"
                record(processor=metric.processor, kind=kind, seconds=round(metric.value, 4))


class Activity(BaseObserver):
    """Keep the microphone's idle timer fresh while anyone is speaking."""

    def __init__(self, mic: MicSession):
        super().__init__(observe_every_push=False)
        self._mic = mic

    async def on_push_frame(self, data: FramePushed):
        frame = data.frame
        if isinstance(frame, (BotStartedSpeakingFrame, BotSpeakingFrame, BotStoppedSpeakingFrame)):
            self._mic.touch()
        elif isinstance(frame, TranscriptionFrame) and frame.text.strip():
            self._mic.touch()


def record(**fields) -> None:
    METRICS_FILE.parent.mkdir(exist_ok=True)
    with METRICS_FILE.open("a") as file:
        file.write(json.dumps({"time": round(time.time(), 3), **fields}) + "\n")


async def run_bot(transport: BaseTransport, runner_args: RunnerArguments) -> None:
    """Run the voice bot for one session."""
    body = runner_args.body if isinstance(runner_args.body, dict) else {}
    voice = body.get("voice") if body.get("voice") in VOICES else DEFAULT_VOICE
    logger.info(f"Starting bot with voice {voice} ({MODE} mode)")
    warmup = asyncio.create_task(T3.connect() if T3 else asyncio.to_thread(warm_llm))

    stt = SharedWhisperSTTService(
        settings=WhisperSTTService.Settings(model=WHISPER_MODEL, language="en"),
    )
    if T3:
        llm = T3VoiceProcessor(T3)
    else:
        llm = OLLamaLLMService(
            base_url=f"{OLLAMA_URL}/v1",
            settings=OLLamaLLMService.Settings(
                model=OLLAMA_MODEL,
                system_instruction=SYSTEM_PROMPT,
                # Qwen 3.5 thinks by default, which delays speech by many seconds.
                extra={"reasoning_effort": "none"},
            ),
        )
    tts = SharedKokoroTTSService(settings=voice_settings(voice))

    context = LLMContext()
    # Defaults give Silero VAD, Smart Turn v3 end-of-turn and interruptions.
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(context)

    gate = MicGate()
    mic = MicSession(IDLE_SECONDS)
    pipeline = Pipeline(
        [
            transport.input(),
            gate,
            stt,
            user_aggregator,
            llm,
            tts,
            transport.output(),
            assistant_aggregator,
        ]
    )

    latency = UserBotLatencyObserver()

    @latency.event_handler("on_latency_measured")
    async def on_latency(observer, seconds):
        logger.info(f"Voice-to-voice latency (speech end to bot audio): {seconds:.3f}s")
        record(processor="pipeline", kind="voice_to_voice", seconds=round(seconds, 4))

    @latency.event_handler("on_latency_breakdown")
    async def on_breakdown(observer, breakdown):
        for line in breakdown.turn_contribution_lines():
            logger.info(line)

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        # A muted call is not an abandoned one. Closing the page ends the session.
        idle_timeout_secs=None,
        observers=[latency, MetricsFile(), Activity(mic)],
    )
    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    for previous in list(ACTIVE):
        await previous.cancel()
    ACTIVE.add(runner)
    await runner.add_workers(worker)

    def t3_listener(name, data):
        kind = "t3-mode" if name == "mode" else "t3-event"
        payload = {"type": kind, **data} if name == "mode" else {"type": kind, "name": name, "data": data}
        task = asyncio.create_task(worker.rtvi.send_server_message(payload))
        sends.add(task)
        task.add_done_callback(sends.discard)

    sends: set[asyncio.Task] = set()

    async def interrupt():
        """Stop the reply. Sent from the step before the LLM, as barge-in is: a
        processor's own broadcast would not cancel the reply it is reading."""
        await user_aggregator.broadcast_interruption()

    async def t3_do(action):
        """Run a change to the T3 attachment, then report where it ended up."""
        try:
            await action
        except T3Error as error:
            logger.error(f"T3: {error}")
            T3.emit("error", message=str(error))
            T3.announce()

    async def watch_attachment():
        looks = 0
        while True:
            await asyncio.sleep(0.5)
            looks += 1
            try:
                move = await T3.follow_step() if T3.follow else None
                if move:
                    T3.release()  # the old turn keeps running
                    await interrupt()  # but is heard no more
                    await t3_do(T3.move(*move))
                elif looks % 6 == 0:
                    await T3.check()
            except (T3Error, ConnectionError, TimeoutError) as error:
                logger.warning(f"T3 watch: {type(error).__name__}: {error}")

    async def silence():
        """Close the gate and forget anything half-heard."""
        mic.stop()
        stt.discard_pending()
        await user_aggregator.reset()
        await gate.mute()

    def withdraw():
        """Nobody is known to be there: ask again, and take the tools back."""
        if T3:
            T3.revoke_consent()
            T3.lock_down()

    async def mic_off(reason: str):
        logger.info(f"Microphone off: {reason}")
        await silence()
        withdraw()
        await worker.rtvi.send_server_message({"type": "mic-off", "reason": reason})

    async def guard_microphone():
        locked = False
        looks = 0
        while True:
            await asyncio.sleep(0.5)
            looks += 1
            try:
                if looks % 4 == 0:
                    was, locked = locked, await asyncio.to_thread(screen_locked) is True
                    if locked and not was:
                        await mic_off("locked")
                if mic.idle_expired():
                    await mic_off("idle")
                elif mic.left_off():
                    withdraw()
            except Exception as error:  # the guard must outlive any one failure
                logger.error(f"Microphone guard: {type(error).__name__}: {error}")
                await silence()

    watcher = guard = None
    mic_requests = 0

    @worker.rtvi.event_handler("on_client_ready")
    async def on_client_ready(rtvi):
        nonlocal guard, watcher
        guard = guard or asyncio.create_task(guard_microphone())
        if T3:
            T3.revoke_consent()  # a confirmation never carries to a new page
            T3.listeners.add(t3_listener)
            watcher = watcher or asyncio.create_task(watch_attachment())
            # Greet at once, without spending a T3 turn; speak again only on failure.
            greeting = TTSSpeakFrame("Ready to talk with T3.", append_to_context=False)
            await worker.queue_frames([greeting])
            try:
                await warmup
                await t3_do(T3.reset())  # the voice thread starts without tools
            except T3Error as error:
                logger.error(f"T3: {error}")
                T3.emit("error", message=str(error))
                failure = TTSSpeakFrame("I can't reach T3 right now.", append_to_context=False)
                await worker.queue_frames([failure])
            return
        await warmup
        context.add_message({"role": "user", "content": "Greet me in one short sentence."})
        await worker.queue_frames([LLMRunFrame()])

    @worker.rtvi.event_handler("on_client_message")
    async def on_client_message(rtvi, message):
        if not isinstance(message.data, dict):
            return
        if message.type == "set-mode" and T3:
            mode = message.data.get("mode")
            if mode == "developer" and message.data.get("confirmed") is not True:
                return
            if mode in ("chat", "developer"):
                await interrupt()  # stop the reply in progress
                await t3_do(T3.set_mode(mode))
            return
        if message.type == "list-threads" and T3:
            try:
                threads = await T3.threads()
            except T3Error as error:
                T3.emit("error", message=str(error))
                return
            await rtvi.send_server_message({"type": "t3-threads", "threads": threads})
            return
        if message.type in ("set-target", "start-fresh") and T3:
            if message.data.get("confirmed") is True:
                mic.confirmed()
            thread_id = message.data.get("threadId")
            if thread_id is not None and not isinstance(thread_id, str):
                return
            T3.release()  # the old turn keeps running
            await interrupt()  # but is heard no more
            if message.type == "start-fresh":
                await t3_do(T3.start_fresh())
            elif message.data.get("follow") is True:
                await t3_do(T3.follow_t3(message.data.get("confirmed") is True))
            else:
                await t3_do(T3.attach(thread_id, message.data.get("confirmed") is True))
            return
        if message.type == "mic":
            nonlocal mic_requests
            mic_requests += 1
            request = mic_requests
            if message.data.get("muted") is not False:
                await silence()
            elif await asyncio.to_thread(screen_locked) is True:
                await mic_off("locked")
            elif request == mic_requests:  # not muted again while looking
                mic.start()
                gate.muted = False
            return
        if message.type == "stop-speaking":
            await interrupt()
            return
        if message.type != "set-voice":
            return
        voice = message.data.get("voice")
        if voice in VOICES:
            logger.info(f"Voice set to {voice}")
            await worker.queue_frames([VoiceUpdateFrame(delta=voice_settings(voice))])

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info("Client connected")

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        logger.info("Client disconnected")
        if T3 and T3.pinned:
            T3.release()  # closing the page doesn't stop another thread's turn
        await runner.cancel()

    try:
        await runner.run()
    finally:
        ACTIVE.discard(runner)
        if guard:
            guard.cancel()
        if T3:
            if watcher:
                watcher.cancel()
            T3.listeners.discard(t3_listener)
            if not ACTIVE:  # a newer page has taken over otherwise
                T3.revoke_consent()
                await t3_do(T3.reset())


async def bot(runner_args: RunnerArguments):
    """Main bot entry point."""
    transport = await create_transport(
        runner_args,
        {"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)},
    )
    await run_bot(transport, runner_args)


class LocalOnly:
    """Keep the page to this server, and other websites away from it.

    The runner allows any origin, so without this any page open in the browser
    could start a voice session here.
    """

    CSP = b"default-src 'self'; img-src 'self' data:; media-src 'self' blob:"

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_with_csp(message):
            if message["type"] == "http.response.start":
                headers = [*message["headers"], (b"content-security-policy", self.CSP)]
                message = {**message, "headers": headers}
            await send(message)

        if scope["type"] in ("http", "websocket") and not self.same_origin(scope):
            if scope["type"] == "http":
                response = Response("Forbidden", status_code=403)
                await response(scope, receive, send)
            else:
                await send({"type": "websocket.close", "code": 1008})
            return
        await self.app(scope, receive, send_with_csp if scope["type"] == "http" else send)

    @staticmethod
    def same_origin(scope) -> bool:
        headers = dict(scope["headers"])
        host = headers.get(b"host", b"").decode("latin-1")
        origin = headers.get(b"origin")
        # The host check also defeats DNS rebinding.
        if urlsplit(f"//{host}").hostname not in ("127.0.0.1", "localhost", "::1"):
            return False
        return origin is None or urlsplit(origin.decode("latin-1")).netloc == host


@cache
def preview_wav(voice: str, phonemes: str) -> bytes:
    samples, rate = _kokoro.create(phonemes, voice=voice, is_phonemes=True)
    buffer = io.BytesIO()
    sf.write(buffer, samples, rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def add_web_routes(app) -> None:
    """Serve our web client and its voice API.

    Must run before the Pipecat runner's main(): the first route that matches
    wins, so our /client replaces the runner's prebuilt one.
    """

    @app.get("/api/voices")
    async def voices():
        return {
            "voices": VOICES,
            "default": DEFAULT_VOICE,
            "mode": MODE,
            "idleSeconds": IDLE_SECONDS,
        }

    @app.get("/api/voices/{voice}/preview")
    async def preview(voice: str):
        if voice not in VOICES:
            raise HTTPException(404)
        # Phonemize on the event loop, like live replies (espeak isn't
        # thread-safe); run the model off it so a preview doesn't stall audio.
        lang = "en-gb" if voice.startswith("b") else "en-us"
        phonemes = _kokoro.tokenizer.phonemize(PREVIEW_TEXT, lang)
        audio = await asyncio.to_thread(preview_wav, voice, phonemes)
        return Response(audio, media_type="audio/wav")

    if not (CLIENT_DIR / "index.html").is_file():
        raise SystemExit("Web client not built: cd client && npm ci && npm run build")
    app.mount("/client", StaticFiles(directory=CLIENT_DIR, html=True))


if __name__ == "__main__":
    from pipecat.runner.run import app, main

    app.add_middleware(LocalOnly)
    add_web_routes(app)
    main()
