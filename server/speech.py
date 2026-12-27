"""Local speech: Whisper on the GPU, Kokoro on the CPU, and the microphone gate.

Models load once per process, at import, and are shared by every session, so
reconnecting (or a second tab) never puts a second Whisper on the GPU.
"""

import asyncio
import io
import os
from functools import cache
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    TTSUpdateSettingsFrame,
    UninterruptibleFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language
from pipecat.utils.text.transforms import strip_markdown

ROOT = Path(__file__).resolve().parent.parent
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "large-v3-turbo")
KOKORO_DIR = ROOT / "models" / "kokoro"
PREVIEW_TEXT = "Hi, this is how I sound. What would you like to talk about?"

logger.info(f"Loading Whisper {WHISPER_MODEL} on CUDA")
_whisper = WhisperModel(WHISPER_MODEL, device="cuda", compute_type="int8_float16")
list(_whisper.transcribe(np.zeros(16000, dtype=np.float32), language="en")[0])  # warm CUDA

_kokoro = Kokoro(str(KOKORO_DIR / "kokoro-v1.0.onnx"), str(KOKORO_DIR / "voices-v1.0.bin"))
# Replies are in English, so offer only the American and British voices.
VOICES = [v for v in _kokoro.get_voices() if v.startswith(("af_", "am_", "bf_", "bm_"))]
_chosen = os.getenv("KOKORO_VOICE", "af_heart")
DEFAULT_VOICE = _chosen if _chosen in VOICES else "af_heart"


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


def stt_service() -> SharedWhisperSTTService:
    return SharedWhisperSTTService(
        settings=WhisperSTTService.Settings(model=WHISPER_MODEL, language="en"),
    )


class MicGate(FrameProcessor):
    """Drop microphone audio unless the user has turned the microphone on."""

    def __init__(self):
        super().__init__()
        self.muted = True  # until the client's mic button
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


def tts_service(voice: str) -> SharedKokoroTTSService:
    return SharedKokoroTTSService(
        settings=voice_settings(voice), text_transforms=[("*", strip_markdown)]
    )


@cache
def _preview_wav(voice: str, phonemes: str) -> bytes:
    samples, rate = _kokoro.create(phonemes, voice=voice, is_phonemes=True)
    buffer = io.BytesIO()
    sf.write(buffer, samples, rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


async def preview(voice: str) -> bytes:
    # Phonemize on the event loop, like live replies (espeak isn't thread-safe);
    # run the model off it so a preview doesn't stall audio.
    lang = "en-gb" if voice.startswith("b") else "en-us"
    phonemes = _kokoro.tokenizer.phonemize(PREVIEW_TEXT, lang)
    return await asyncio.to_thread(_preview_wav, voice, phonemes)
