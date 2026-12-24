"""The pipeline step that stands where the local LLM does in T3 mode."""

import asyncio
import re
import time

from loguru import logger
from pipecat.frames.frames import Frame, LLMContextFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from t3_client import T3Client, T3Error

# The thread is asked for plain speech; this catches what slips through.
CODE_BLOCK = re.compile(r"(```|~~~).*?(\1|\Z)", re.S)
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
MARKUP = re.compile(r"[*_`]+|^\s*(?:#{1,6}|>|[-+]|\d+[.)])\s+", re.M)
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")


def sentences(chunk: str) -> list[str]:
    """Turn a released piece of the reply into speakable sentences."""
    text = CODE_BLOCK.sub(" I put some code in the T3 thread. ", chunk)
    text = MARKUP.sub("", LINK.sub(r"\1", text))
    return [s.strip() for s in SENTENCE_END.split(text) if re.search(r"\w", s)]


class T3VoiceProcessor(FrameProcessor):
    """Send each user turn to T3 and speak the reply as it arrives.

    Pipecat cancels process_frame on an interruption, which closes the reply
    generator, which interrupts the T3 turn. T3 keeps the history.
    """

    def __init__(self, client: T3Client, **kwargs):
        super().__init__(**kwargs)
        self._client = client

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if not isinstance(frame, LLMContextFrame):
            await self.push_frame(frame, direction)
            return
        messages = frame.context.get_messages()
        text = (
            messages[-1].get("content") if messages and messages[-1].get("role") == "user" else None
        )
        frame.context.set_messages([])
        if isinstance(text, list):
            text = " ".join(part.get("text", "") for part in text)
        if text and text.strip():
            await self._answer(text.strip())

    async def _say(self, text: str):
        await self.push_frame(TTSSpeakFrame(text, append_to_context=False))

    async def _answer(self, text: str):
        started, first = time.monotonic(), True
        reply = self._client.reply(text)
        try:
            async for chunk in reply:
                for sentence in sentences(chunk):
                    if first:
                        first = False
                        logger.info(f"T3 first sentence after {time.monotonic() - started:.3f}s")
                    await self._say(sentence)
        except T3Error as error:
            logger.error(f"T3: {error}")
            self._client.emit("error", message=str(error))
            await self._say("Sorry, I couldn't get an answer from T3.")
        except asyncio.CancelledError:
            seconds = round(time.monotonic() - started, 2)
            logger.info(f"Interrupted {seconds}s into a T3 turn")
            self._client.emit("interruption", secondsIntoTurn=seconds)
            raise
        finally:
            await reply.aclose()
