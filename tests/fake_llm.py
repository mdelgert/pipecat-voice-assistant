"""A stand-in model provider for tests: OpenAI-style and Anthropic-style streaming.

    python tests/fake_llm.py [port]

It echoes the last user message and says how many user turns it was given.
"use tool NAME {json}" calls that tool, "slow" streams slowly, "recite" streams a
long reply, "break" fails.
Needs the key "test-key". GET /_seen returns what it was sent.
"""

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "test-key"
MODELS = ["fake-small", "fake-large"]
CALL = re.compile(r"use tool (\w+)")


def words(content) -> str:
    if isinstance(content, str):
        return content
    return " ".join(b.get("text", "") for b in content or [] if isinstance(b, dict))


def arguments(rest: str) -> dict:
    """The {json} after a tool's name, on the same line."""
    line = rest.removeprefix(" ").partition("\n")[0]
    end = line.rfind("}")
    return json.loads(line[: end + 1]) if line.startswith("{") and end > 0 else {}


def decide(messages: list, tools: list[str]) -> dict:
    """What to answer: {"text": ...} or {"tool": name, "arguments": {...}}."""
    last = messages[-1]
    blocks = last["content"] if isinstance(last["content"], list) else []
    results = [b for b in blocks if b.get("type") == "tool_result"]
    if last["role"] == "tool" or results:
        said = words(results[0]["content"] if results else last["content"])
        return {"text": f"The tool said: {said[:120]}"}
    turns = [words(m["content"]) for m in messages if m["role"] == "user" and words(m["content"])]
    call = CALL.search(turns[-1])
    if call and call[1] in tools:
        return {"tool": call[1], "arguments": arguments(turns[-1][call.end():])}
    return {"text": f"You said: {turns[-1].rstrip('.')}. That is user turn {len(turns)}."}


class Handler(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def send(self, status: int, body: dict | list):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self) -> bool:
        key = self.headers.get("x-api-key") or self.headers.get("authorization", "")[7:]
        if key != KEY:
            self.send(401, {"error": {"message": "bad key", "type": "authentication_error"}})
        return key == KEY

    def do_GET(self):
        if self.path == "/_seen":
            self.send(200, self.seen)
        elif self.path.split("?")[0].endswith("/models") and self.allowed():
            self.send(200, {"object": "list", "data": [{"id": m} for m in MODELS]})

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if not self.allowed():
            return
        messages = request["messages"]
        anthropic = self.path.split("?")[0].endswith("/messages")
        tools = [t.get("name") or t["function"]["name"] for t in request.get("tools") or []]
        self.seen.append({"path": self.path, "model": request["model"], "messages": messages,
                          "max_tokens": request.get("max_completion_tokens",
                                                    request.get("max_tokens")),
                          "reasoning_effort": request.get("reasoning_effort")})
        newest = next((words(m["content"]) for m in reversed(messages) if m["role"] == "user"), "")
        if "break" in newest:
            self.send(400, {"error": {"message": "broken on request: PROVIDER-TEXT", "type": "invalid"}})
            return
        answer = decide(messages, tools)
        if not anthropic and not request.get("stream"):  # a warm-up
            self.send(200, {"id": "x", "object": "chat.completion", "created": 0,
                            "model": request["model"], "choices": [{
                                "index": 0, "finish_reason": "stop",
                                "message": {"role": "assistant", "content": "Hi"}}]})
            return
        if anthropic and not request.get("stream"):
            self.send(200, {"id": "m", "type": "message", "role": "assistant",
                            "model": request["model"], "stop_reason": "end_turn",
                            "stop_sequence": None, "content": [{"type": "text", "text": "Hi"}],
                            "usage": {"input_tokens": 1, "output_tokens": 1}})
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        pieces = re.findall(r"\S+\s*", answer.get("text", ""))
        delay = 0.4 if "slow" in newest else 0
        if "slow" in newest:
            pieces = pieces + ["and more. "] * 10
        if "recite" in newest:  # long enough to scroll, and still growing while we look
            delay = 0.1
            pieces = [f"Sentence {n} of a long reply that goes on. " for n in range(400)]
        try:
            (self.anthropic if anthropic else self.openai)(request["model"], answer, pieces, delay)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the caller was interrupted

    def event(self, data: dict | str, name: str | None = None):
        text = data if isinstance(data, str) else json.dumps(data)
        prefix = f"event: {name}\n" if name else ""
        self.wfile.write(f"{prefix}data: {text}\n\n".encode())
        self.wfile.flush()

    def openai(self, model, answer, pieces, delay):
        def chunk(delta, finish=None):
            self.event({"id": "x", "object": "chat.completion.chunk", "created": 0, "model": model,
                        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

        if "tool" in answer:
            chunk({"tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}", "type": "function",
                                   "function": {"name": answer["tool"],
                                                "arguments": json.dumps(answer["arguments"])}}]})
        for piece in pieces:
            time.sleep(delay)
            chunk({"content": piece})
        chunk({}, "tool_calls" if "tool" in answer else "stop")
        self.event("[DONE]")

    def anthropic(self, model, answer, pieces, delay):
        def send(kind, **data):
            self.event({"type": kind, **data}, kind)

        usage = {"input_tokens": 1, "output_tokens": 1}
        send("message_start", message={"id": "m", "type": "message", "role": "assistant",
                                       "model": model, "content": [], "stop_reason": None,
                                       "stop_sequence": None, "usage": usage})
        if "tool" in answer:
            block = {"type": "tool_use", "id": f"toolu_{time.time_ns()}", "name": answer["tool"],
                     "input": {}}
            send("content_block_start", index=0, content_block=block)
            delta = {"type": "input_json_delta", "partial_json": json.dumps(answer["arguments"])}
            send("content_block_delta", index=0, delta=delta)
        else:
            send("content_block_start", index=0, content_block={"type": "text", "text": ""})
            for piece in pieces:
                time.sleep(delay)
                send("content_block_delta", index=0, delta={"type": "text_delta", "text": piece})
        send("content_block_stop", index=0)
        stop = "tool_use" if "tool" in answer else "end_turn"
        send("message_delta", delta={"stop_reason": stop, "stop_sequence": None}, usage=usage)
        send("message_stop")


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8999).serve_forever()
