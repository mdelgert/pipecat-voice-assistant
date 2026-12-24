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
from functools import lru_cache
from pathlib import Path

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
    LLMRunFrame,
    MetricsFrame,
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
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.ollama.llm import OLLamaLLMService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.workers.runner import WorkerRunner

from t3_client import T3Client, T3Error
from t3_voice import T3VoiceProcessor

load_dotenv(override=True)

MODE = os.getenv("VOICE_MODE", "local")
if MODE not in ("local", "t3"):
    raise SystemExit("VOICE_MODE must be local or t3")
T3 = T3Client() if MODE == "t3" else None  # shared by every session
if T3:
    T3.revoke_old_sessions()

ROOT = Path(__file__).resolve().parent.parent
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3-turbo")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_heart")
KOKORO_DIR = ROOT / "models" / "kokoro"
CLIENT_DIR = ROOT / "client" / "dist"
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

    def _load(self):
        self._model = _whisper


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

    pipeline = Pipeline(
        [
            transport.input(),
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
        observers=[latency, MetricsFile()],
    )
    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    await runner.add_workers(worker)

    @worker.rtvi.event_handler("on_client_ready")
    async def on_client_ready(rtvi):
        if T3:
            # Greet at once, without spending a T3 turn; speak again only on failure.
            greeting = TTSSpeakFrame("Ready to talk with T3.", append_to_context=False)
            await worker.queue_frames([greeting])
            try:
                await warmup
            except T3Error as error:
                logger.error(f"T3: {error}")
                failure = TTSSpeakFrame("I can't reach T3 right now.", append_to_context=False)
                await worker.queue_frames([failure])
            return
        await warmup
        context.add_message({"role": "user", "content": "Greet me in one short sentence."})
        await worker.queue_frames([LLMRunFrame()])

    @worker.rtvi.event_handler("on_client_message")
    async def on_client_message(rtvi, message):
        if message.type != "set-voice" or not isinstance(message.data, dict):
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
        await runner.cancel()

    await runner.run()


async def bot(runner_args: RunnerArguments):
    """Main bot entry point."""
    transport = await create_transport(
        runner_args,
        {"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)},
    )
    await run_bot(transport, runner_args)


class LocalOnly:
    """Forbid the page from loading or contacting anything but this server."""

    CSP = b"default-src 'self'; img-src 'self' data:; media-src 'self' blob:"

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_with_csp(message):
            if message["type"] == "http.response.start":
                headers = [*message["headers"], (b"content-security-policy", self.CSP)]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_csp if scope["type"] == "http" else send)


@lru_cache(maxsize=None)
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
        return {"voices": VOICES, "default": DEFAULT_VOICE}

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
