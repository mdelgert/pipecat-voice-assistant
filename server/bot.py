"""The voice and text session.

Pipeline: SmallWebRTC -> Silero VAD / Smart Turn -> Whisper -> LLM -> Kokoro.
One session is one page, one chat and one model provider; switching either
reconnects. Speech is local; the model is whichever provider the page chose, with
the tools of the MCP servers in mcp.json. Start it with ../start.sh, which sets
the cache and CUDA library paths.
"""

import asyncio
import json
import logging
import os
import socket
import sys
import time

# ONNX Runtime (VAD, turn detection, Kokoro) reports to Microsoft unless this is
# set before it is first imported.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

from loguru import logger
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import (
    BotSpeakingFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    MetricsFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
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
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.workers.runner import WorkerRunner

from access import add_access
from auth import Auth
from guard import Guard, is_loopback
from instructions import Instructions
from llm import llm_service, log_filter, warm_llm
from mcp_config import ConfigError, Confirmations, load
from mcp_tools import WRITE_GRACE, McpTools
from mic import MicSession, idle_seconds, screen_locked
from oauth import OAuth
from settings import Providers, ToolServers, data_dir
from speech import (
    DEFAULT_VOICE,
    ROOT,
    VOICES,
    MicGate,
    VoiceUpdateFrame,
    preview,
    stt_service,
    tts_service,
    voice_settings,
)
from store import Store
from transcript import (
    Hear,
    Recorder,
    Reply,
    SpeakFrame,
    SpeechGate,
    TypedTurns,
    past_messages,
)
from web import add_api, add_page

CLIENT_DIR = ROOT / "client" / "dist"
IDLE_SECONDS = idle_seconds(os.getenv("VOICE_IDLE_SECONDS"))
METRICS_FILE = ROOT / "logs" / "metrics.jsonl"
MAX_TYPED = 8000
PROVIDERS = Providers()
SERVERS = ToolServers()
try:
    if moved := SERVERS.migrate():
        logger.info(f"MCP settings: removed per-tool permissions for {', '.join(moved)}")
except (ConfigError, OSError) as error:  # it is reported again when the file is loaded
    logger.warning(f"MCP settings not migrated: {type(error).__name__}")
STORE = Store(data_dir() / "chats.db")
AUTH = Auth()
INSTRUCTIONS = Instructions()
OAUTH = OAuth()
# Only one page may use the microphone; a newer one ends the older session.
ACTIVE: dict = {}  # the running session: its runner and how to end it
TAKEOVER = asyncio.Lock()  # one change of who is active at a time
RUNNING: set[asyncio.Task] = set()  # sessions not yet wound up, approved changes included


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


def blocked_reason(provider, chat: dict | None, consent: str | None) -> str:
    """Why this session must not call the model, or ''."""
    if not provider.enabled:
        return f"{provider.name} is turned off. Choose another model, or turn it on in Settings."
    if provider.problem:
        return f"{provider.name}: {provider.problem.lower()}. Set it up in Settings."
    agreed = {consent, *(chat["shared"] if chat else [])}
    if not provider.local and provider.origin not in agreed:
        return f"Nothing is sent to {provider.name} until you agree to share this chat."
    return ""


async def run_bot(transport: BaseTransport, runner_args: RunnerArguments) -> None:
    """Run one session."""
    body = runner_args.body if isinstance(runner_args.body, dict) else {}
    voice = body.get("voice") if body.get("voice") in VOICES else DEFAULT_VOICE
    chat_id = body.get("chat") if isinstance(body.get("chat"), str) else None
    chat = STORE.chat(chat_id) if chat_id else None
    provider = PROVIDERS.get(body.get("provider") or (chat and chat["provider"]))
    consent = body.get("consent") if body.get("consent") == provider.origin else None
    blocked = blocked_reason(provider, chat, consent)
    logger.info(f"Starting session with voice {voice}, model {provider.model}")
    if not provider.local:
        logger.warning("This session sends the chat and tool results off this computer")
    if chat and not blocked:
        STORE.use(chat["id"], provider.id, consent)

    stt = stt_service()
    llm = llm_service(provider, INSTRUCTIONS.prompt())
    warmup = asyncio.create_task(warm_llm(llm, provider))
    tts = tts_service(voice)

    past = past_messages(STORE.messages(chat["id"])) if chat else []
    context = LLMContext(list(past))
    # Defaults give Silero VAD, Smart Turn v3 end-of-turn and interruptions.
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(context)

    async def notify(payload: dict):
        await worker.rtvi.send_server_message(payload)

    recorder = Recorder(STORE, notify, chat and chat["id"], provider, consent)
    hear = Hear(recorder, bool(blocked))
    hear.already(context.get_messages())
    gate = MicGate()
    mic = MicSession(IDLE_SECONDS)
    speech = SpeechGate(body.get("speak") is not False)  # False: the page is in text mode
    pipeline = Pipeline(
        [
            transport.input(),
            gate,
            stt,
            user_aggregator,
            hear,
            llm,
            Reply(recorder),
            tts,
            speech,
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

    async def end_session(reason: str):
        """Tell the page first: it can take minutes to notice a closed connection."""
        try:
            await notify({"type": "ended", "reason": reason})
            await asyncio.sleep(0.3)  # let it leave
        finally:
            await runner.cancel()

    # Under one lock, or two pages connecting together would both stay.
    async with TAKEOVER:
        await _end_active("Voice was connected from another window or device.")
        ACTIVE[runner] = end_session
    task = asyncio.current_task()
    RUNNING.add(task)
    task.add_done_callback(RUNNING.discard)
    await runner.add_workers(worker)

    # The desktop's screen lock is about someone at the desk. A phone signed in from
    # elsewhere locks itself, and the page releases its microphone then.
    remote = body.get("remote") is True
    password = AUTH.stamp()
    locked = False
    # A change needs a click on the page; a locked screen means nobody is there.
    confirmations = Confirmations(notify, lambda: not locked)

    async def emit(event: dict):
        if event.get("type") == "tool":
            await recorder.tool(event["call"], event["server"], event["tool"],
                                event["status"], event["fields"])
        else:  # a question for the page
            await notify(event)

    tools = McpTools([], confirmations, emit, OAUTH)

    async def silence():
        """Close the gate and forget anything half-heard."""
        mic.stop()
        stt.discard_pending()
        await user_aggregator.reset()
        await gate.mute()

    async def mic_off(reason: str):
        logger.info(f"Microphone off: {reason}")
        await silence()
        await notify({"type": "mic-off", "reason": reason})

    async def guard_microphone():
        nonlocal locked
        looks = 0
        while True:
            await asyncio.sleep(0.5)
            looks += 1
            try:
                if looks % 4 == 0 and AUTH.stamp() != password:
                    logger.info("The password changed; ending the session")
                    await end_session("The sign-in password changed.")
                    return
                if looks % 4 == 0 and not remote:
                    was, locked = locked, await asyncio.to_thread(screen_locked) is True
                    if locked and not was:
                        confirmations.deny_all()
                        await mic_off("locked")
                if mic.idle_expired():
                    await mic_off("idle")
            except Exception as error:  # the guard must outlive any one failure
                logger.error(f"Microphone guard: {type(error).__name__}: {error}")
                await silence()

    async def connect_tools():
        nonlocal tools
        servers, problems = load(SERVERS.path)
        for problem in problems:
            logger.error(f"MCP settings: {problem}")
        tools = McpTools(servers, confirmations, emit, OAUTH)
        context.set_tools(ToolsSchema(standard_tools=await tools.connect()))
        problems = [{"name": "settings", "tools": 0, "problem": p} for p in problems]
        await notify({"type": "servers", "servers": tools.status + problems})

    @llm.event_handler("on_function_calls_started")
    async def on_tools_started(llm, calls):
        if speech.speak:
            await worker.queue_frames([TTSSpeakFrame("One moment.", append_to_context=False)])

    @llm.event_handler("on_error")
    async def on_llm_error(llm, error):
        await recorder.problem(error.error)  # already in safe words
        await notify({"type": "reply-failed"})

    connecting = None
    typed: set[asyncio.Task] = set()
    mic_requests = 0

    turns = TypedTurns(recorder, user_aggregator, worker)

    async def say(text: str):
        if connecting:
            await asyncio.wait({connecting})  # so the first message has its tools
        await turns.say(text)

    @worker.rtvi.event_handler("on_client_ready")
    async def on_client_ready(rtvi):
        nonlocal connecting
        if not speech.speak:
            await worker.queue_frames([SpeakFrame(skip_tts=True)])
        await notify({"type": "session", "chat": recorder.chat, "provider": provider.public(),
                      "blocked": blocked})
        if not blocked:
            connecting = connecting or asyncio.create_task(connect_tools())
        missing = await warmup
        if missing and not blocked:
            await notify({"type": "problem", "problem": missing})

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
        elif message.type == "text" and not blocked:
            text = message.data.get("text")
            if isinstance(text, str) and text.strip():
                task = asyncio.create_task(say(text.strip()[:MAX_TYPED]))
                typed.add(task)
                task.add_done_callback(typed.discard)
        elif message.type == "mic":
            mic_requests += 1
            request = mic_requests
            if message.data.get("muted") is not False or blocked:
                await silence()
            elif not remote and await asyncio.to_thread(screen_locked) is True:
                await mic_off("locked")
            elif request == mic_requests:  # not muted again while looking
                mic.start()
                gate.muted = False
        elif message.type == "speak":
            speech.speak = message.data.get("on") is True
            await worker.queue_frames([SpeakFrame(skip_tts=not speech.speak)])
        elif message.type == "set-voice" and message.data.get("voice") in VOICES:
            chosen = message.data["voice"]
            logger.info(f"Voice set to {chosen}")
            await worker.queue_frames([VoiceUpdateFrame(delta=voice_settings(chosen))])

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        logger.info("Client connected")

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        logger.info("Client disconnected")
        confirmations.deny_all()
        await recorder.interrupted()
        await runner.cancel()

    # From the start: a page that never says it is ready is watched too.
    guard = asyncio.create_task(guard_microphone())

    try:
        await runner.run()
    finally:
        ACTIVE.pop(runner, None)
        confirmations.deny_all()
        await recorder.interrupted()
        for task in (guard, connecting, warmup, *typed):
            if task:
                task.cancel()
        await tools.close()
        RUNNING.discard(asyncio.current_task())


def quiet_logging() -> None:
    """Pipecat logs at DEBUG by default, which writes speech and tool results to disk."""
    level = os.getenv("LOG_LEVEL", "INFO")
    logger.remove()
    logger.add(sys.stderr, level=level, filter=lambda r: level == "DEBUG" or log_filter(r))


class NoQuery(logging.Filter):
    """A sign-in comes back with its code in the address; keep that out of the log."""

    def filter(self, entry: logging.LogRecord) -> bool:
        if isinstance(entry.args, tuple) and len(entry.args) > 2:
            args = list(entry.args)
            args[2] = str(args[2]).partition("?")[0]
            entry.args = tuple(args)
        return True


async def bot(runner_args: RunnerArguments):
    """Main bot entry point."""
    quiet_logging()
    transport = await create_transport(
        runner_args,
        {"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)},
    )
    await run_bot(transport, runner_args)


async def end_sessions(reason: str = "You signed out."):
    async with TAKEOVER:
        await _end_active(reason)


async def _end_active(reason: str):
    for end_session in list(ACTIVE.values()):
        await end_session(reason)


def choose_listening(arguments: list[str]) -> dict:
    """Where to listen. --host or VOICE_HOST decide if given; else the saved setting."""
    given = os.getenv("VOICE_HOST", "")
    for index in reversed(range(len(arguments))):  # taken out, and put back as one
        if arguments[index] == "--host" and index + 1 < len(arguments):
            given = arguments[index + 1]
            del arguments[index:index + 2]
        elif arguments[index].startswith("--host="):
            given = arguments[index].partition("=")[2]
            del arguments[index]
    port = int(arguments[arguments.index("--port") + 1]) if "--port" in arguments else 7860
    for argument in arguments:
        if argument.startswith("--port="):
            port = int(argument.partition("=")[2])
    host = given or ("0.0.0.0" if AUTH.enabled and AUTH.network()["lan"] else "127.0.0.1")
    if not given and host == "0.0.0.0" and not can_listen(host, port):
        # Better up on this computer, where the setting can be changed, than not at all.
        logger.error(f"Port {port} is taken on the network; serving this computer only")
        host = "127.0.0.1"
    arguments += ["--host", host]
    return {"host": host, "lan": not is_loopback(host), "port": port, "fixed": bool(given)}


def can_listen(host: str, port: int) -> bool:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


async def restart():
    """Start over in the same process, to listen where the settings now say."""
    await asyncio.sleep(0.3)  # let the answer reach the page
    await end_sessions("Restarting to apply the network setting. Connect again in a moment.")
    if RUNNING:  # an approved change may still be running
        await asyncio.wait(set(RUNNING), timeout=WRITE_GRACE + 5)
    logger.info("Restarting to apply the network setting")
    os.execv(sys.executable, sys.orig_argv)


if __name__ == "__main__":
    import uvicorn

    from serve import create_app

    listening = choose_listening(sys.argv)
    if listening["lan"] and not AUTH.enabled:
        raise SystemExit("Listening on the network needs a sign-in: run "
                         "scripts/password.sh set, or unset VOICE_HOST and use Settings, Access")
    quiet_logging()
    app = create_app(bot, os.getenv("PIPECAT_ICE_SERVERS", ""))
    app.add_middleware(Guard, auth=AUTH, on_sign_out=end_sessions)
    add_api(app, STORE, PROVIDERS, SERVERS, INSTRUCTIONS, OAUTH)
    add_access(app, AUTH, listening, restart)
    add_page(app, CLIENT_DIR, VOICES, DEFAULT_VOICE, IDLE_SECONDS, preview, AUTH)
    logging.getLogger("uvicorn.access").addFilter(NoQuery())
    uvicorn.run(app, host=listening["host"], port=listening["port"])
