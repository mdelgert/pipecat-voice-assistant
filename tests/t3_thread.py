"""A throwaway T3 thread for tests to pin, and a look at what reached it.

It has no deny rules, like any thread of yours: the point is that the bot adds
none. It lives in its own scratch folder and is archived afterwards.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import t3_client  # noqa: E402

t3_client.SESSIONS_FILE = Path(__file__).resolve().parent.parent / "logs" / "test-sessions"


class Thread:
    """A blocking wrapper, for use next to Playwright's synchronous API."""

    def __init__(self, title="Voice pin test"):
        self.title = f"No project / {title}"  # as T3 titles its window
        self._loop = asyncio.new_event_loop()
        self._client = t3_client.T3Client()
        shell = self._run(self._start())
        scratch = next(p for p in shell["projects"] if p["workspaceRoot"].endswith("/scratch"))
        self.id = t3_client._new_id("thread")
        launched = self._call(
            "orchestration.launchThread",
            {
                "commandId": t3_client._new_id("command"),
                "creationSource": "web",
                "threadId": self.id,
                "projectId": scratch["id"],
                "title": title,
                "modelSelection": {"instanceId": "claudeAgent", "model": self._client.model},
                "runtimeMode": "approval-required",
                "interactionMode": "default",
                "workspaceStrategy": {"type": "root"},
            },
        )
        self.folder = Path(launched["projection"]["thread"]["worktreePath"])

    def _run(self, coroutine):
        # Playwright keeps its own loop marked as running on this thread.
        running = asyncio.events._get_running_loop()
        asyncio.events._set_running_loop(None)
        try:
            return self._loop.run_until_complete(coroutine)
        finally:
            asyncio.events._set_running_loop(running)

    async def _start(self):
        await self._client._open()
        return await self._client._shell()

    def _call(self, tag, payload, **options):
        async def call():
            await self._client._open()
            return await self._client._call(tag, payload, **options)

        return self._run(call())

    def projection(self):
        return self._call(
            "orchestration.subscribeThread",
            {"threadId": self.id, "acceptBoundedSnapshot": True},
            first_value=True,
        )["projection"]

    def said(self):
        return [m["text"] for m in self.projection()["messages"] if m["role"] == "user"]

    def runs(self):
        return [r["status"] for r in self.projection()["runs"]]

    def archive(self):
        self._call(
            "orchestration.dispatchCommand",
            {"type": "thread.archive", "commandId": t3_client._new_id("command"), "threadId": self.id},
        )

    def close(self):
        self._run(self._client._drop())
        self._client.revoke_old_sessions()
        self._loop.close()
