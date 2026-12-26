"""Pipecat voice agent with local speech and MCP tools.

Pipeline: SmallWebRTC -> Silero VAD / Smart Turn -> Whisper -> LLM -> Kokoro.
The LLM is any OpenAI-compatible server (Ollama by default), and gets the tools
of the MCP servers listed in mcp.json. Start it with ../start.sh, which sets the
cache and CUDA library paths.
"""

import asyncio
import io
import json
import os
import sys
import time
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

# ONNX Runtime (VAD, turn detection, Kokoro) reports to Microsoft unless this is
# set before it is first imported.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import numpy as np
import soundfile as sf
from fastapi import HTTPException, Response
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from loguru import logger
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import (
    BotSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InputAudioRawFrame,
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
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.utils.text.transforms import strip_markdown
from pipecat.workers.runner import WorkerRunner

from llm import LLM_MODEL, HistoryLimit, llm_service, warm_llm
from mcp_config import Confirmations, load
from mcp_tools import McpTools
from mic import MicSession, idle_seconds, screen_locked

ROOT = Path(__file__).resolve().parent.parent
MCP_CONFIG = Path(
    os.getenv("MCP_CONFIG")
    or Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "pipecat-voice-assistant/mcp.json"
)
MCP_SERVERS, MCP_PROBLEMS = load(MCP_CONFIG)
for problem in MCP_PROBLEMS:
    logger.error(f"MCP settings: {problem}")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3-turbo")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_heart")
KOKORO_DIR = ROOT / "models" / "kokoro"
CLIENT_DIR = ROOT / "client" / "dist"
IDLE_SECONDS = idle_seconds(os.getenv("VOICE_IDLE_SECONDS"))
# Only one page may use the microphone; a newer one ends the older session.
ACTIVE: set[WorkerRunner] = set()
PREVIEW_TEXT = "Hi, this is how I sound. What would you like to talk about?"
METRICS_FILE = ROOT / "logs" / "metrics.jsonl"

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
    logger.info(f"Starting bot with voice {voice}, model {LLM_MODEL}")

    stt = SharedWhisperSTTService(
        settings=WhisperSTTService.Settings(model=WHISPER_MODEL, language="en"),
    )
    llm = llm_service()
    warmup = asyncio.create_task(warm_llm(llm))
    tts = SharedKokoroTTSService(
        settings=voice_settings(voice), text_transforms=[("*", strip_markdown)]
    )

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
            HistoryLimit(),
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

    async def notify(payload: dict):
        await worker.rtvi.send_server_message(payload)

    confirmations = Confirmations(notify, lambda: mic.on)
    tools = McpTools(MCP_SERVERS, confirmations, notify)

    async def silence():
        """Close the gate, forget anything half-heard and refuse open questions."""
        mic.stop()
        confirmations.deny_all()
        stt.discard_pending()
        await user_aggregator.reset()
        await gate.mute()

    async def mic_off(reason: str):
        logger.info(f"Microphone off: {reason}")
        await silence()
        await notify({"type": "mic-off", "reason": reason})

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
            except Exception as error:  # the guard must outlive any one failure
                logger.error(f"Microphone guard: {type(error).__name__}: {error}")
                await silence()

    async def connect_tools():
        context.set_tools(ToolsSchema(standard_tools=await tools.connect()))
        problems = [{"name": "settings", "tools": 0, "problem": p} for p in MCP_PROBLEMS]
        await notify({"type": "servers", "servers": tools.status + problems})

    @llm.event_handler("on_function_calls_started")
    async def on_tools_started(llm, calls):
        await worker.queue_frames([TTSSpeakFrame("One moment.", append_to_context=False)])

    guard = connecting = None
    mic_requests = 0

    @worker.rtvi.event_handler("on_client_ready")
    async def on_client_ready(rtvi):
        nonlocal guard, connecting
        guard = guard or asyncio.create_task(guard_microphone())
        await worker.queue_frames([TTSSpeakFrame("Ready.", append_to_context=False)])
        connecting = connecting or asyncio.create_task(connect_tools())
        await warmup

    @worker.rtvi.event_handler("on_client_message")
    async def on_client_message(rtvi, message):
        nonlocal mic_requests
        if message.type == "stop-speaking":
            await user_aggregator.broadcast_interruption()
            return
        if not isinstance(message.data, dict):
            return
        if message.type == "confirm":
            confirmations.answer(message.data.get("id"), message.data.get("ok"))
        elif message.type == "mic":
            mic_requests += 1
            request = mic_requests
            if message.data.get("muted") is not False:
                await silence()
            elif await asyncio.to_thread(screen_locked) is True:
                await mic_off("locked")
            elif request == mic_requests:  # not muted again while looking
                mic.start()
                gate.muted = False
        elif message.type == "set-voice" and message.data.get("voice") in VOICES:
            voice = message.data["voice"]
            logger.info(f"Voice set to {voice}")
            await worker.queue_frames([VoiceUpdateFrame(delta=voice_settings(voice))])

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info("Client connected")

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        logger.info("Client disconnected")
        confirmations.deny_all()
        await runner.cancel()

    try:
        await runner.run()
    finally:
        ACTIVE.discard(runner)
        confirmations.deny_all()
        for task in (guard, connecting, warmup):
            if task:
                task.cancel()
        await tools.close()


def quiet_logging() -> None:
    """The runner logs at DEBUG, which writes speech and tool results to disk."""
    level = os.getenv("LOG_LEVEL", "INFO")
    logger.remove()
    # Pipecat's MCP client logs server error text, which can quote what a tool returned.
    logger.add(
        sys.stderr,
        level=level,
        filter=lambda r: level == "DEBUG" or r["name"] != "pipecat.services.mcp_service",
    )


async def bot(runner_args: RunnerArguments):
    """Main bot entry point."""
    quiet_logging()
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
