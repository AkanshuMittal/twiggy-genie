import asyncio
import logging
import queue
import threading
from collections.abc import Iterator
from datetime import datetime

from genie.agent import GenieAgent
from genie.mcp_client import GenieSession

logger = logging.getLogger("genie")


class Turn:
    """One user message being answered in a background thread.

    The web page reads events as they arrive. If the page reruns in the middle,
    it keeps reading the same object, so nothing is lost or sent twice.
    """

    def __init__(
        self,
        agent: GenieAgent,
        api_url: str,
        token: str,
        thread_id: str,
        text: str,
        profile: dict,
        now: datetime,
        approve_id: str | None = None,
    ):
        self.text = ""  # reply so far
        self.steps: dict[str, dict] = {}  # tool calls, by call id
        self.error = ""
        self.done = False
        self._events: queue.Queue = queue.Queue()

        async def work() -> None:
            async with GenieSession(api_url, token) as session:
                async for event in agent.stream(
                    session, thread_id, text, profile, now, approve_id
                ):
                    self._events.put(event)

        def target() -> None:
            try:
                asyncio.run(work())
            except BaseException as error:  # shown to the user, without internals
                logger.warning("turn failed: %s", type(error).__name__)
                self._events.put({"type": "error"})
            finally:
                self._events.put(None)

        threading.Thread(target=target, daemon=True).start()

    def events(self) -> Iterator[dict]:
        while not self.done:
            event = self._events.get()
            if event is None:
                self.done = True
                return
            if event["type"] == "token":
                self.text += event["text"]
            elif event["type"] == "tool":
                self.steps[event["id"]] = event
            elif event["type"] == "error":
                self.error = "I could not reach the food service. Please try again."
            yield event