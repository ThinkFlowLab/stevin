"""Re-check a page archive (R-20) on this machine with the same certificate check the kernel
service runs, without the workspace server, the agents or the proxy:

    uv run python -m kernel.recheck <archive.zip | unpacked dir> [--all] [--keep] [--out result.json]

For every accepted certificate in the archive's manifest (every certificate with --all): verify the
manifest's hashes, check the solution file against the certificate's solutionSha, write the archived
statement as a fresh challenge `Recheck_<name>` (the committed challenges of this repository are never
touched), build it, run comparator on the archived solution (statement match as elaborated terms, sorry
and axiom check, replay in the kernel and in nanoda), then leanchecker, and print the six steps beside
the archived verdict. Exit code 0 only if everything passed. Needs kernel/tools/setup.sh to have run.

A certificate that names the environment that graded it (kernel/env.py, invariant 5) is graded only
under the same one: when the toolchain, a package's revision, a checker tool's commit or the permitted axioms differ
here, the pair is not graded and each difference is named; `--anyway` grades it regardless and says so. The archive's
`lean/environments/` holds a Lake project that rebuilds each environment.

A SIGTERM stops the re-check as a cancellation: every Lean run under way is stopped (a unit behind the walls by its
name, `sandbox/runner.py`; an unconfined run by its process group, `kernel/service.py`), the `Recheck_*` files are
removed, no result is written, and the exit code is 143.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import signal
import sys
import time
import zipfile
from pathlib import Path

from kernel import env as grading
from kernel.certificate import certificate_accepted, valid_module_name
from kernel.service import LEAN, Kernel, lean_file, load_config
from server.paths import inside

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "Recheck_"


def sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class Archive:
    """A zip or an unpacked directory, read by path relative to the archive root."""

    def __init__(self, where: Path):
        self.where = where
        self.zip = zipfile.ZipFile(where) if where.is_file() else None
        if self.zip:
            roots = {n.split("/", 1)[0] for n in self.zip.namelist() if "/" in n}
            self.root = roots.pop() + "/" if len(roots) == 1 else ""
        else:
            self.root = ""

    def read(self, path: str) -> bytes:
        """A file the manifest names, by its path inside the archive: a folder's file is never read from outside it
        (`ValueError` for `..`, an absolute path or an empty part); a zip's entry is read by its name, never from disk."""
        if self.zip:
            return self.zip.read(self.root + path)
        return inside(self.where, *path.split("/")).read_bytes()

    def text(self, path: str) -> str:
        return self.read(path).decode("utf-8")


def verify_manifest(read, manifest: dict) -> list[str]:
    """Every file's sha256 and size against the manifest; the problems, empty when all is well."""
    problems = []
    for path, meta in (manifest.get("files") or {}).items():
        try:
            data = read(path)
        except Exception as e:  # noqa: BLE001
            problems.append(f"{path}: missing ({type(e).__name__})")
            continue
        if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
            problems.append(f"{path}: sha256 differs from the manifest")
        elif len(data) != meta.get("bytes"):
            problems.append(f"{path}: size differs from the manifest")
    return problems


def pairs_of(manifest: dict, *, all_certs: bool = False) -> list[dict]:
    """The certificates to re-check: the accepted ones with a solution file, or all with a solution file."""
    return [c for c in manifest.get("certificates", []) if c.get("solutionFile") and c.get("challengeFile") and (all_certs or c.get("accepted"))]


def _lean_path(p: str) -> Path:
    q = Path(p).expanduser()
    return q if q.is_absolute() else Path(__file__).resolve().parent.parent / q


def _remove(lean: Path, rname: str) -> None:
    for p in (lean_file(lean, "Challenges", rname), lean_file(lean, "Solutions", rname), inside(lean, ".certify", f"{rname}.json")):
        if p.exists():
            p.chmod(0o644)
            p.unlink()


async def recheck(where: Path, *, all_certs: bool = False, keep: bool = False, anyway: bool = False, kernel: Kernel | None = None,
                  earlier: list | None = None, log=print) -> dict:
    arc = Archive(where)
    manifest = json.loads(arc.text("manifest.json"))
    k = kernel or Kernel(load_config())
    here = k.info_cache
    kernels = [k]

    def earlier_kernels() -> list[Kernel]:
        """`[kernel] earlier`: the kernel projects of environments kept for re-checks, each with its Mathlib project."""
        if len(kernels) == 1 and earlier is not None:
            kernels.extend(earlier)
        elif len(kernels) == 1 and kernel is None:
            cfg = load_config()
            for e in cfg.get("earlier") or []:
                d = _lean_path(e["lean_dir"])
                if (d / "lean-toolchain").exists():
                    kernels.append(Kernel({**cfg, **{x: y for x, y in e.items() if x != "lean_dir"}}, d))
        return kernels
    result = {"date": time.strftime("%Y-%m-%d %H:%M"), "archive": str(where), "board": manifest.get("board"), "page": manifest.get("page"),
              "versions_archived": manifest.get("versions"), "versions_here": {"toolchain": here.get("toolchain"), "mathlib_rev": here.get("mathlib_rev"),
                                                                                 "comparator_tag": (here.get("comparator") or {}).get("tag"),
                                                                                 "machine": here.get("machine")},
              "manifest_problems": verify_manifest(arc.read, manifest), "pairs": [], "ok": False}
    for what in ("toolchain", "mathlib_rev", "comparator_tag"):
        a, b = (manifest.get("versions") or {}).get(what), result["versions_here"].get(what)
        if a and b and a != b:
            log(f"note: {what} here is {b}, the archive was made with {a}")
    if result["manifest_problems"]:
        for p in result["manifest_problems"]:
            log(f"manifest: {p}")
    else:
        log(f"manifest: {len(manifest.get('files') or {})} files verified")

    for c in pairs_of(manifest, all_certs=all_certs):
        name, theorem = c["name"], c["theorem"]
        try:
            if not valid_module_name(name):     # it becomes Recheck_<name>.lean in the kernel's project: never a path
                raise ValueError(f"a certificate's name must be a module's name, not {name!r}")
            challenge, solution = arc.text(c["challengeFile"]), arc.text(c["solutionFile"])
        except (ValueError, KeyError, OSError) as e:
            problem = f"{name!r}: {e}"
            result["manifest_problems"].append(problem)
            log(f"manifest: {problem}; not graded")
            continue
        row = {"name": name, "theorem": theorem, "archivedAccepted": c.get("accepted"), "solutionSha": c.get("solutionSha"),
               "sha_ok": (sha16(solution) == c["solutionSha"]) if c.get("solutionSha") else None, "steps": [], "seconds": {}, "accepted": False}
        log(f"{name} ({theorem}): solution sha {'ok' if row['sha_ok'] else 'not recorded' if row['sha_ok'] is None else 'DIFFERS'}")
        k = kernels[0]
        if isinstance(c.get("env"), dict):
            # the kernel here, else a kept earlier environment that reproduces the certificate's (v4.34.1 and comparator
            # d03acab, kept for re-checks: kernel/lean-v4.34.1)
            k = next((kk for kk in earlier_kernels() if not grading.differences(c["env"], kk.grading_env())), kernels[0])
            row["envDiffers"] = grading.differences(c["env"], k.grading_env())
            if k is not kernels[0] and not row["envDiffers"]:
                log(f"  environment: graded by the kept earlier environment in {k.lean}")
            for d in row["envDiffers"]:
                log(f"  environment: {d}")
            if row["envDiffers"] and not anyway:
                row["steps"] = [{"name": "environment", "ok": False, "detail": "; ".join(row["envDiffers"])}]
                log(f"  NOT GRADED: graded under {c.get('environment') or grading.key(c['env'])}, which this machine does not reproduce"
                    " (lean/environments/ rebuilds it; --anyway grades here regardless)")
                result["pairs"].append(row)
                continue
        else:
            row["envDiffers"] = None
            log("  environment: not recorded (a certificate from before 2026-10-06); graded under this machine's")
        rname = PREFIX + name
        _remove(k.lean, rname)
        try:
            built = await k.add_challenge(rname, challenge)
            if not built.get("built"):
                row["steps"] = [{"name": "build_challenge", "ok": False, "detail": built.get("log", "")[-500:]}]
                log(f"  build_challenge: FAILED ({built.get('seconds')} s)")
            else:
                row["seconds"]["build_challenge"] = built.get("seconds")
                if c.get("moduleFiles") and c.get("solutionModuleFile"):      # graded as modules: graded so again
                    mods = {m: arc.text(f) for m, f in c["moduleFiles"].items()}
                    res = await k.certify(rname, arc.text(c["solutionModuleFile"]), [theorem], parts=mods)
                else:
                    res = await k.certify(rname, solution, [theorem])
                row["steps"] = [{"name": "build_challenge", "ok": True}] + res["steps"]
                row["seconds"].update(res.get("seconds") or {})
                row["accepted"] = bool(res.get("accepted"))
                for s in row["steps"]:
                    log(f"  {s['name']:20s} {'ok' if s['ok'] else 'not reached' if s['ok'] is None else 'FAILED'}"
                        + (f"  ({s.get('detail', '')[:100]})" if s.get("detail") and s["ok"] is False else ""))
                log(f"  {'ACCEPTED' if row['accepted'] else 'REFUSED'} here; archived verdict: {'accepted' if c.get('accepted') else 'refused'}"
                    f" · {' · '.join(f'{k2} {v} s' for k2, v in row['seconds'].items())}")
        finally:
            if not keep:
                _remove(k.lean, rname)
        result["pairs"].append(row)
    result["ok"] = (not result["manifest_problems"] and all(r["sha_ok"] is not False for r in result["pairs"])
                    and all(r["accepted"] for r in result["pairs"] if r["archivedAccepted"]))
    log(f"result: {'OK' if result['ok'] else 'NOT OK'} · {len(result['pairs'])} pair(s) re-checked")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("archive")
    ap.add_argument("--all", action="store_true", help="re-check refused certificates too")
    ap.add_argument("--keep", action="store_true", help="leave the Recheck_* files in kernel/lean")
    ap.add_argument("--anyway", action="store_true", help="grade a pair whose environment differs from this machine's")
    ap.add_argument("--out", help="write the result as JSON")
    args = ap.parse_args(argv)

    async def stoppable() -> dict:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
        return await recheck(Path(args.archive), all_certs=args.all, keep=args.keep, anyway=args.anyway)
    try:
        result = asyncio.run(stoppable())
    except asyncio.CancelledError:
        print("stopped: SIGTERM")
        return 143
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(result, indent=1, ensure_ascii=False))
        print(f"written: {args.out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
