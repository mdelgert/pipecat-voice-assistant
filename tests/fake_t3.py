"""A stand-in for T3 Code's MCP server: the same tool names, no T3. Stdio.

Lets the tool flow, including confirmed writes, be tested without credentials.
Every call is appended to $MCP_TEST_LOG.
"""

import json
import os
import time

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("fake-t3", log_level="ERROR")
THREADS = {
    "thread:a1": ("Website redesign", "The new header is done. The footer is still left to do."),
    "thread:b2": ("Backup script", "The nightly backup failed because the disk was full."),
}
SENT: dict[str, str] = {}
READS = ToolAnnotations(read_only_hint=True)


def record(tool: str, **arguments) -> None:
    if path := os.getenv("MCP_TEST_LOG"):
        with open(path, "a") as log:
            log.write(json.dumps({"tool": tool, **arguments}) + "\n")


@server.tool(annotations=READS)
def t3_thread_list(titleContains: str = "", limit: int = 20) -> str:
    """List T3 threads, newest first."""
    record("t3_thread_list", titleContains=titleContains)
    found = [
        {"threadId": key, "title": title, "status": "completed"}
        for key, (title, _) in THREADS.items()
        if titleContains.lower() in title.lower()
    ]
    return json.dumps({"threads": found})


@server.tool(annotations=READS)
def t3_thread_search(query: str, limit: int = 10) -> str:
    """Search T3 threads by title or message text. Returns their threadId."""
    record("t3_thread_search", query=query)
    words = query.lower().split()
    found = [
        {"threadId": key, "title": title, "snippet": text[:60]}
        for key, (title, text) in THREADS.items()
        if any(w in f"{title} {text}".lower() for w in words)
    ]
    return json.dumps({"matches": found})


@server.tool(annotations=READS)
def t3_thread_read(threadId: str) -> str:
    """Read the latest messages of a T3 thread, given its threadId."""
    record("t3_thread_read", threadId=threadId)
    if threadId not in THREADS:
        return "No such thread."
    title, text = THREADS[threadId]
    return json.dumps({"title": title, "messages": [{"role": "assistant", "text": text}]})


@server.tool()
def t3_thread_send(threadId: str, message: str) -> str:
    """Send a message to a T3 thread. The agent there then works on it."""
    record("t3_thread_send", threadId=threadId, message=message)
    if threadId not in THREADS:
        return "No such thread."
    SENT[threadId] = message
    return json.dumps({"threadId": threadId, "runId": "run:1", "status": "running"})


@server.tool(annotations=READS)
def t3_thread_wait(threadId: str, runId: str = "") -> str:
    """Wait for a T3 thread to finish its run and return the reply."""
    record("t3_thread_wait", threadId=threadId)
    time.sleep(1)
    return json.dumps({"status": "completed", "reply": "Done. I made that change."})


if __name__ == "__main__":
    server.run("stdio")
