"""A test that does not end says so: its name and where every task waits, after TEST_SECONDS, instead of the suite
running into its wall clock with nothing named. For the suites without a marker (fast); a test that swallows the
interruption ends its worker TEARDOWN_SECONDS later, and the run reports the test that worker was in."""

import asyncio
import io
import os
import signal
import sys

TEST_SECONDS = 120
TEARDOWN_SECONDS = 30
UNTIMED = ("slow", "heavy", "net", "gpu", "docker", "browser")


def waiting() -> str:
    """Where every task of the running event loop is suspended, as text; empty outside a loop."""
    loop = asyncio.events._get_running_loop()
    if loop is None:
        return ""
    out = io.StringIO()
    for t in asyncio.all_tasks(loop):
        t.print_stack(file=out)
    return out.getvalue()


def arm(nodeid: str, seconds: float = TEST_SECONDS, teardown: float = TEARDOWN_SECONDS, say=None) -> None:
    """After `seconds` the test is interrupted with a TimeoutError that names it and its tasks; if it is still running
    `teardown` seconds after that, the report is written to stderr and the process ends."""
    report = {}

    def last(signum, frame):
        (say or (lambda text: None))(report.get("text") or nodeid)
        sys.__stderr__.write((report.get("text") or nodeid) + "\n")
        sys.__stderr__.flush()
        os._exit(3)

    def first(signum, frame):
        report["text"] = f"{nodeid} did not end in {seconds:g} s\n{waiting()}"
        signal.signal(signal.SIGALRM, last)
        signal.setitimer(signal.ITIMER_REAL, teardown)
        raise TimeoutError(report["text"])
    signal.signal(signal.SIGALRM, first)
    signal.setitimer(signal.ITIMER_REAL, seconds)


def disarm() -> None:
    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
