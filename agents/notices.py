"""The Chair's notice of a request refused for want of consent (R-107): a `chair` event with the role "notice", written by
code from the component alone (server/consent.notice), with no model called. A page gets one per component: the event's
id is the component's, and the server keeps an id once.

    listen(bus)                      every refusal in the jobs this task starts is noticed on the bus's page (server/consent.refused)
    write(bus, component, what)      the notice, when the page has none yet; True when it was written now"""

from __future__ import annotations

import asyncio

from server import consent


def notice_id(component: str, branch: str | None = None) -> str:
    return f"notice-{component}" + (f"-{branch}" if branch else "")


async def write(bus, component: str, what: str = "") -> bool:
    st = await bus.state()
    if any(e.get("role") == "notice" and e.get("component") == component for e in st.get("thread") or []):
        return False
    await bus.append({"id": notice_id(component, getattr(bus, "branch", None)), **consent.notice(component, what)})
    return True


def listen(bus, log=print) -> None:
    """The hook of server/consent.refused for this task and every one it starts. It returns at once, from any thread: the
    gateway's client runs in one of its own."""
    loop = asyncio.get_running_loop()
    seen: set[str] = set()
    running: set[asyncio.Task] = set()

    async def put(component: str, what: str) -> None:
        try:
            await write(bus, component, what)
        except Exception as e:  # noqa: BLE001  (the page went away: the refusal itself is the job's to say)
            seen.discard(component)
            log(f"notice of {component}: not written: {type(e).__name__}: {e}")

    def start(component: str, what: str) -> None:
        if component in seen:
            return
        seen.add(component)
        t = asyncio.create_task(put(component, what))
        running.add(t)
        t.add_done_callback(running.discard)

    consent.REFUSED.set(lambda component, what: loop.call_soon_threadsafe(start, component, what))
