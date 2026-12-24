"""Turn a reply, released in pieces, into sentences worth saying aloud."""

import re

FENCE = re.compile(r"^\s*(```|~~~)")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
MARKUP = re.compile(r"[*_`]+|^\s*(?:#{1,6}|>|[-+]|\d+[.)])\s+", re.M)
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")
CODE_NOTE = "I put some code in the T3 thread."


class Speakable:
    """One per reply: a code block can span many released pieces."""

    def __init__(self):
        self._in_code = False

    def __call__(self, chunk: str) -> list[str]:
        lines = []
        for line in chunk.split("\n"):
            if FENCE.match(line):
                self._in_code = not self._in_code
                if self._in_code:
                    lines.append(CODE_NOTE)
            elif not self._in_code:
                lines.append(line)
        text = MARKUP.sub("", LINK.sub(r"\1", "\n".join(lines)))
        return [s.strip() for s in SENTENCE_END.split(text) if re.search(r"\w", s)]
