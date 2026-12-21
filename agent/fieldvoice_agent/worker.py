"""Takes calls from the queue and runs them. One process handles one call at a time.

On SIGTERM (a deploy) it stops taking new calls and finishes the current one; the container's
stop grace period is longer than the longest call. Logs never include what anyone said.
"""

import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path
from types import FrameType

import redis

from fieldvoice_agent.api import AgentAPI
from fieldvoice_agent.call import Limits, run_call
from fieldvoice_agent.line import ScriptedLine

QUEUE = "agent:jobs"
HEARTBEAT = Path(os.environ.get("AGENT_HEARTBEAT", "/tmp/agent-heartbeat"))  # noqa: S108
logger = logging.getLogger("fieldvoice_agent")
stopping = False


def _stop(signum: int, frame: FrameType | None) -> None:
    global stopping
    stopping = True
    logger.info("Stopping after the current call")


def _heartbeat(queue: redis.Redis) -> None:
    """Touch a file while the queue answers. The container's health check reads its age.

    A thread, so a long call does not make the worker look dead.
    """
    while True:
        try:
            queue.ping()
            HEARTBEAT.touch()
        except redis.RedisError:
            logger.warning("Redis is not answering")
        time.sleep(5)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    api_url = os.environ["API_URL"]
    queue = redis.Redis.from_url(os.environ["REDIS_URL"])
    personas = ["cooperative", "cooperative", "cooperative", "silent", "leaves"]
    handled = 0
    threading.Thread(target=_heartbeat, args=(queue,), daemon=True).start()
    logger.info("Agent ready, waiting for calls")
    while not stopping:
        item = queue.brpop([QUEUE], timeout=2)
        if item is None:
            continue
        job = json.loads(item[1])
        persona = os.environ.get("AGENT_PERSONA") or personas[handled % len(personas)]
        handled += 1
        started = time.monotonic()
        try:
            outcome = run_call(
                AgentAPI(api_url, job["token"]), ScriptedLine(persona, seed=handled), Limits()
            )
            logger.info(
                "Call %s ended: %s, %s turns, %.1fs",
                job["room"],
                outcome.reason,
                outcome.turns_sent,
                time.monotonic() - started,
            )
        except Exception:
            # The interview is saved turn by turn; a new call resumes it.
            logger.exception("Call %s failed", job["room"])
    sys.exit(0)


if __name__ == "__main__":
    main()
