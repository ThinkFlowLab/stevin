"""The environment that grades a proof (invariant 5): enough to rebuild it on another machine and
grade the same proof the same way. Mathlib changes and breaks proofs, so every certificate carries this block, taken
at the check, not at export.

    grading_env(...)   the toolchain, every Lake package at its revision, the checker's tools at their commits, the
                       permitted axioms; the same for every certificate of one kernel until its files change
    per_check(...)     the hashes of what one check graded: the challenge, the solution, comparator's configuration
    differences(a, b)  the parts of two environments that differ, named, for a re-check that must refuse to grade
                       under another environment

Pure apart from reading the files and asking git for a commit; the kernel calls `grading_env` once per certificate,
which costs a few milliseconds.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path


def sha16(data: str | bytes) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()[:16]


def _commit(repo: Path, binary: Path | None = None) -> dict:
    """A tool's commit and origin, from its git checkout, else from `<binary>.commit` (\"<commit> <url>\") that
    kernel/tools/setup.sh writes beside a binary copied to a machine without the checkout (a server's nanoda); and the
    binary's own hash, which names the build whatever git says."""
    sha = None
    if binary is not None and binary.is_file():
        sha = hashlib.sha256(binary.read_bytes()).hexdigest()[:16]
    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=5)
            return out.stdout.strip() or None if out.returncode == 0 else None
        except Exception:  # noqa: BLE001
            return None
    commit, url = (git("rev-parse", "HEAD"), git("remote", "get-url", "origin")) if repo.is_dir() else (None, None)
    side = binary.with_name(binary.name + ".commit") if binary is not None else None
    if commit is None and side is not None and side.is_file():
        commit, _, url = side.read_text().strip().partition(" ")
        url = url or None
    return {"commit": commit, "url": url, "binarySha": sha}


def packages(manifest: dict) -> dict[str, dict]:
    """A Lake manifest's packages: git ones by URL and revision, path ones by their path (resolved by another manifest)."""
    out = {}
    for p in manifest.get("packages") or []:
        if p.get("type") == "git":
            out[p["name"]] = {"rev": p.get("rev"), "url": p.get("url")}
        else:
            out[p["name"]] = {"path": p.get("dir")}
    return out


def grading_env(*, lean_dir: Path, mathlib_project: Path, comparator_root: Path, lean4export_root: Path, nanoda_root: Path,
                nanoda_enabled: bool, permitted_axioms: list[str], binaries: dict[str, Path] | None = None) -> dict:
    """What grades a proof here. The kernel's own project names Mathlib and its dependencies by path into the Mathlib
    project, so their revisions come from that project's manifest; a git package of the kernel's own (Cli) from its."""
    toolchain = (lean_dir / "lean-toolchain").read_text().strip()
    pkgs: dict[str, dict] = {}
    manifest_sha = None
    try:
        raw = (mathlib_project / "lake-manifest.json").read_bytes()
        manifest_sha = sha16(raw)
        pkgs.update({k: v for k, v in packages(json.loads(raw)).items() if "rev" in v})
    except (OSError, ValueError):
        pass
    try:
        pkgs.update({k: v for k, v in packages(json.loads((lean_dir / "lake-manifest.json").read_text())).items() if "rev" in v})
    except (OSError, ValueError):
        pass
    try:
        project_toolchain = (mathlib_project / "lean-toolchain").read_text().strip()
    except OSError:
        project_toolchain = None
    return {
        "toolchain": toolchain,
        "mathlibToolchain": project_toolchain,
        "mathlib": (pkgs.get("mathlib") or {}).get("rev"),
        "packages": dict(sorted(pkgs.items())),
        "manifestSha": manifest_sha,
        "tools": {"comparator": _commit(comparator_root, (binaries or {}).get("comparator")),
                  "lean4export": _commit(lean4export_root, (binaries or {}).get("lean4export")),
                  "nanoda": {**_commit(nanoda_root, (binaries or {}).get("nanoda")), "enabled": nanoda_enabled},
                  "leanchecker": {"from": "toolchain"}},
        "permittedAxioms": sorted(permitted_axioms),
    }


LAKE_CHECKERS = ("lake", "leanexport", "leanchecker", "nanoda_bin", "leanchecker-paranoid", "lean4lean", "con-leche", "con-ron")


def lake_grading_env(*, lean_dir: Path, mathlib_project: Path, sysroot: Path, paranoid: bool, permitted_axioms: list[str]) -> dict:
    """What grades a proof on Lean's own `lake comparator` (v4.35.0): the toolchain, every Lake package at
    its revision, the checker named as `lake comparator` with `--paranoid` or not, and the hash of each binary of the
    toolchain that takes part (the exporter and every kernel), which names the build whatever the version string says."""
    base = grading_env(lean_dir=lean_dir, mathlib_project=mathlib_project, comparator_root=Path("/nonexistent"),
                       lean4export_root=Path("/nonexistent"), nanoda_root=Path("/nonexistent"), nanoda_enabled=True,
                       permitted_axioms=permitted_axioms)
    bins = {}
    for b in LAKE_CHECKERS:
        f = sysroot / "bin" / b
        bins[b] = hashlib.sha256(f.read_bytes()).hexdigest()[:16] if f.is_file() else None
    base["checker"] = {"name": "lake comparator", "paranoid": bool(paranoid)}
    base["tools"] = {"lake": {"from": "toolchain", "binaries": bins}}
    return base


def per_check(env: dict, *, challenge: str, solution: str, config: dict) -> dict:
    """The environment of one check: the shared block and the hashes of what was graded."""
    return {**env, "challengeSha": sha16(challenge), "solutionSha": sha16(solution),
            "configSha": sha16(json.dumps(config, sort_keys=True, separators=(",", ":")))}


# What must agree for a re-check to grade the same way. The hashes of the files are compared by the re-check itself.
GRADING_KEYS = ("toolchain", "mathlib", "permittedAxioms")


def differences(archived: dict, here: dict) -> list[str]:
    """The parts of `archived` that `here` does not reproduce, one line each; empty when the two grade alike."""
    out = []
    for k in GRADING_KEYS:
        if archived.get(k) != here.get(k):
            out.append(f"{k}: archived {archived.get(k)}, here {here.get(k)}")
    a_pk, h_pk = archived.get("packages") or {}, here.get("packages") or {}
    for name in sorted(set(a_pk) | set(h_pk)):
        a, h = (a_pk.get(name) or {}).get("rev"), (h_pk.get(name) or {}).get("rev")
        if a != h:
            out.append(f"package {name}: archived {a}, here {h}")
    if (archived.get("checker") or {}) != (here.get("checker") or {}):
        out.append(f"checker: archived {archived.get('checker') or 'leanprover/comparator'}, "
                   f"here {here.get('checker') or 'leanprover/comparator'}")
    a_t, h_t = archived.get("tools") or {}, here.get("tools") or {}
    if "lake" in a_t or "lake" in h_t:
        ab, hb = (a_t.get("lake") or {}).get("binaries") or {}, (h_t.get("lake") or {}).get("binaries") or {}
        for b in sorted(set(ab) | set(hb)):
            if ab.get(b) != hb.get(b):
                out.append(f"binary {b}: archived {ab.get(b)}, here {hb.get(b)}")
        return out
    for name in ("comparator", "lean4export", "nanoda"):
        a, h = (a_t.get(name) or {}).get("commit"), (h_t.get(name) or {}).get("commit")
        if a != h:
            out.append(f"{name}: archived {a}, here {h}")
    if bool((a_t.get("nanoda") or {}).get("enabled")) != bool((h_t.get("nanoda") or {}).get("enabled")):
        out.append(f"nanoda enabled: archived {(a_t.get('nanoda') or {}).get('enabled')}, here {(h_t.get('nanoda') or {}).get('enabled')}")
    return out


def key(env: dict) -> str:
    """A short name for an environment, for a directory in an archive: the toolchain's version and Mathlib's revision."""
    return f"{str(env.get('toolchain', '?')).rsplit(':', 1)[-1]}-mathlib-{str(env.get('mathlib') or 'unknown')[:12]}"


def lake_project(env: dict) -> dict[str, str]:
    """The files of a Lake project that rebuilds this environment on another machine: the toolchain, Mathlib at its
    revision (its own manifest pins the rest, and `packages` lists them to compare after `lake update`), and the
    checker's tools at their commits, as a README of commands."""
    pk = env.get("packages") or {}
    mathlib = pk.get("mathlib") or {}
    lakefile = ('name = "stevin-recheck"\n\n[leanOptions]\nautoImplicit = false\n\n'
                f'[[require]]\nname = "mathlib"\ngit = "{mathlib.get("url") or "https://github.com/leanprover-community/mathlib4"}"\n'
                f'rev = "{env.get("mathlib") or ""}"\n\n'
                '[[lean_lib]]\nname = "Challenges"\nglobs = ["Challenges.+"]\n\n[[lean_lib]]\nname = "Solutions"\nglobs = ["Solutions.+"]\n')
    tools = env.get("tools") or {}
    lines = [f"# The environment {key(env)}", "",
             "Rebuild it, then re-check the archive with it (`uv run python -m kernel.recheck <archive>` on a kernel built here):", "",
             "```", f"elan toolchain install {env.get('toolchain')}", "lake update && lake exe cache get", "```", "",
             "After `lake update`, every package in `environment.json` must be at the revision named there.", "",
             "The certificate check's tools, each at its commit:", ""]
    if "lake" in tools:
        lines[-1] = (f"The certificate check is the toolchain's own `lake comparator`"
                     f"{' --paranoid' if (env.get('checker') or {}).get('paranoid') else ''}; its binaries' hashes:")
        lines += [f"- {b}: `{h}`" for b, h in ((tools.get("lake") or {}).get("binaries") or {}).items()]
    for name in (() if "lake" in tools else ("comparator", "lean4export", "nanoda")):
        t = tools.get(name) or {}
        lines.append(f"- {name}: `{t.get('url') or '?'}` at `{t.get('commit') or '?'}`"
                     + (" (off when graded)" if name == "nanoda" and not t.get("enabled") else ""))
    lines += ["", f"Permitted axioms: {', '.join(env.get('permittedAxioms') or [])}.", ""]
    shared = {k: v for k, v in env.items() if k not in ("challengeSha", "solutionSha", "configSha")}
    return {"lean-toolchain": f"{env.get('toolchain')}\n", "lakefile.toml": lakefile, "README.md": "\n".join(lines),
            "environment.json": json.dumps(shared, indent=1, sort_keys=True) + "\n"}
