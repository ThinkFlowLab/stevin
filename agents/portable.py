"""A proved row's proof reused only when it compiles on the kernel's toolchain of today (R-220).

When the installation moves to a new Lean and Mathlib, a proof certified on the old toolchain may no longer compile, and
every step that is handed it as a fact it may use fails before its prover writes a line. The mark stands: a certificate
names the environment that graded it, and a re-check uses that environment (invariant 5). What breaks is reuse, and
that must be said on the row, never fail silently.

So before a job reuses a proved row's proof (a tree's facts, the proved rows a search is given, the parts of an
assembly), a proof from another toolchain is compiled once on this kernel, no model involved, and the result is the
row's `port` event. A proof that compiles is reused as before. One that does not is left out, and the row's small print
says so and that Prove proves it again (`driver.reprove`: a search from the old file and its errors, certified anew).
"""

from __future__ import annotations

import asyncio
import time

COMPILE_TIMEOUT_S = 600         # an assembled proof of several hundred lines; Lean's clock, not money


def toolchain_of(claim: dict) -> str | None:
    return ((claim.get("record") or {}).get("certificate") or {}).get("toolchain")


def reusable_candidate(claim: dict) -> bool:
    """A proved or refuted row with an accepted proof file: what a job might reuse."""
    rec = claim.get("record") or {}
    return bool(set(claim.get("marks") or []) & {"proved", "refuted"} and (rec.get("certificate") or {}).get("solution"))


def needs_check(claim: dict, here: str | None) -> bool:
    """Its certificate names a toolchain other than the kernel's (one that names none is older than R-20)."""
    return reusable_candidate(claim) and here is not None and toolchain_of(claim) != here


def known(claim: dict, here: str) -> bool | None:
    """What the row's `port` says of its certificate on `here`: compiles or not, or None when not checked yet."""
    rec = claim.get("record") or {}
    port, cert = rec.get("port") or {}, rec.get("certificate") or {}
    if port.get("certificateId") == cert.get("id") and port.get("toolchain") == here:
        return port.get("compiles")
    return None


def broken(claim: dict, here: str | None) -> bool:
    """Checked, and does not compile here: Prove proves it again."""
    return needs_check(claim, here) and known(claim, here or "") is False


async def here(ctx: dict) -> str | None:
    """The kernel's toolchain (its /info), asked once per driver; None without a kernel or an answer."""
    if "toolchain_here" not in ctx:
        kernel = ctx.get("kernel")
        try:
            ctx["toolchain_here"] = (await kernel.info()).get("toolchain") if kernel is not None else None
        except Exception:  # noqa: BLE001 — no answer: nothing is left out, as before this check
            ctx["toolchain_here"] = None
    return ctx["toolchain_here"]


async def _check(ctx: dict, claim: dict, tc: str) -> bool:
    rec = claim["record"]
    cert, st = rec["certificate"], rec.get("statement") or {}
    names = [st["theorem"]] if st.get("theorem") else []
    res = await ctx["kernel"].compile(cert["solution"], names, timeout_s=COMPILE_TIMEOUT_S)
    errors = [m for m in res.get("messages") or [] if m.get("severity") == "error"]
    ok = not errors and (not names or names[0] in (res.get("axioms") or {}))
    err = "" if ok else (str(errors[0].get("text")) if errors else f"Lean did not report {names[0]}")[:2000]
    await ctx["bus"].append({"type": "port", "id": f"po-{int(time.time() * 1000)}-{claim['id'][-4:]}", "claimId": claim["id"],
                             "author": "kernel", "certificateId": cert["id"], "toolchain": tc, "from": toolchain_of(claim) or "",
                             "compiles": ok, "error": err})
    ctx["log"](f"{claim.get('ref') or claim['id']}: its proof from {toolchain_of(claim)} "
               + ("compiles on " + tc if ok else f"does not compile on {tc}: {err[:160]}"))
    return ok


async def usable(ctx: dict, claims: list[dict]) -> list[dict]:
    """`claims` without the proved rows whose proof does not compile on the kernel's toolchain; each row from another
    toolchain not yet checked is compiled now, at once with the others, once per certificate for the driver (a second
    job asking meanwhile waits on the same compile)."""
    tc = await here(ctx)
    if tc is None or ctx.get("kernel") is None:
        return list(claims)
    todo = [c for c in claims if needs_check(c, tc) and known(c, tc) is None]
    if todo:
        running = ctx.setdefault("port_checks", {})
        for c in todo:
            key = (c["record"]["certificate"]["id"], tc)
            if key not in running:
                running[key] = asyncio.ensure_future(_check(ctx, c, tc))
        got = await asyncio.gather(*[running[(c["record"]["certificate"]["id"], tc)] for c in todo], return_exceptions=True)
        verdict = {c["id"]: g for c, g in zip(todo, got)}
    else:
        verdict = {}
    out = []
    for c in claims:
        if needs_check(c, tc):
            v = verdict.get(c["id"], known(c, tc))
            if v is not True:           # False, or a compile that failed to run: not reused this time (an error is retried)
                if isinstance(v, BaseException):
                    ctx.get("port_checks", {}).pop((c["record"]["certificate"]["id"], tc), None)
                continue
        out.append(c)
    return out


async def needs_repair(ctx: dict, claim: dict) -> bool:
    """A proved row whose proof, from another toolchain, does not compile here: checked now if it was not yet."""
    tc = await here(ctx)
    if not needs_check(claim, tc):
        return False
    return not await usable(ctx, [claim])


def version(toolchain: str | None) -> str:
    """`leanprover/lean4:v4.35.0` as `v4.35.0`."""
    return str(toolchain or "?").rsplit(":", 1)[-1]


def left_out(before: list[dict], after: list[dict]) -> list[str]:
    """The refs of the proved rows `usable` left out."""
    kept = {c["id"] for c in after}
    return [c.get("ref") or c["id"] for c in before if reusable_candidate(c) and c["id"] not in kept]
