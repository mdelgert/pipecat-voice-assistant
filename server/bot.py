"""Fully local Pipecat voice agent (official web quickstart, local services).

Pipeline: SmallWebRTC -> Silero VAD / Smart Turn -> Whisper -> Ollama -> Kokoro.
Start it with ../start.sh, which sets the cache and CUDA library paths.
"""

import asyncio
import json
import os
import time
import urllib.request
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from loguru import logger
from pipecat.frames.frames import LLMRunFrame, MetricsFrame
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
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.workers.runner import WorkerRunner

load_dotenv(override=True)

ROOT = Path(__file__).resolve().parent.parent
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3-turbo")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_heart")
KOKORO_DIR = ROOT / "models" / "kokoro"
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


_kokoro: Kokoro | None = None


class SharedKokoroTTSService(KokoroTTSService):
    """KokoroTTSService that reuses one ONNX session (CPU, so no extra VRAM)."""

    def __init__(self, **kwargs):
        global _kokoro
        super().__init__(
            model_path=str(KOKORO_DIR / "kokoro-v1.0.onnx"),
            voices_path=str(KOKORO_DIR / "voices-v1.0.bin"),
            **kwargs,
        )
        _kokoro = _kokoro or self._kokoro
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
    logger.info("Starting bot")
    warmup = asyncio.create_task(asyncio.to_thread(warm_llm))

    stt = SharedWhisperSTTService(
        settings=WhisperSTTService.Settings(model=WHISPER_MODEL, language="en"),
    )
    llm = OLLamaLLMService(
        base_url=f"{OLLAMA_URL}/v1",
        settings=OLLamaLLMService.Settings(
            model=OLLAMA_MODEL,
            system_instruction=SYSTEM_PROMPT,
            # Qwen 3.5 thinks by default, which delays speech by many seconds.
            extra={"reasoning_effort": "none"},
        ),
    )
    tts = SharedKokoroTTSService(settings=KokoroTTSService.Settings(voice=KOKORO_VOICE))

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
        await warmup
        context.add_message({"role": "user", "content": "Greet me in one short sentence."})
        await worker.queue_frames([LLMRunFrame()])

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
    """Limit what the stock /client page may contact.

    Out of the box it asks for Google's STUN server, reports to Sentry and loads
    Daily's media-device script. The first two aren't needed on localhost: drop
    the STUN request from /start and block other origins with a
    Content-Security-Policy. The Daily script is required (the client doesn't
    start without it), so its download hosts stay allowed.
    """

    DAILY = b"https://c.daily.co https://c.dailywebrtc.com https://c.dailywebrtc.net"
    CSP = (
        b"default-src 'self'; "
        b"script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob: %(daily)s; "
        b"style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
        b"media-src 'self' blob:; worker-src 'self' blob:; connect-src 'self' %(daily)s"
    ) % {b"daily": DAILY}

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_csp(message):
            if message["type"] == "http.response.start":
                headers = [*message["headers"], (b"content-security-policy", self.CSP)]
                message = {**message, "headers": headers}
            await send(message)

        if scope["method"] == "POST" and scope["path"] == "/start":
            body, more = b"", True
            while more:
                message = await receive()
                body += message.get("body", b"")
                more = message.get("more_body", False)
            try:
                data = json.loads(body)
                data.pop("enableDefaultIceServers", None)
                body = json.dumps(data).encode()
            except (ValueError, AttributeError):
                pass
            headers = [h for h in scope["headers"] if h[0] != b"content-length"]
            scope = {**scope, "headers": [*headers, (b"content-length", str(len(body)).encode())]}
            original, sent = receive, False

            async def receive():
                nonlocal sent
                if sent:
                    return await original()
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, receive, send_with_csp)


if __name__ == "__main__":
    from pipecat.runner.run import app, main

    app.add_middleware(LocalOnly)
    main()
