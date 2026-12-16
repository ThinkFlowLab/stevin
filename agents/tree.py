"""The tree of hidden steps under a row (doc/spec/4-proof/hidden-step-trees.md).

Prove on a row whose selected answer has steps the mathematician did not adopt starts a tree. The hidden steps are stated
in one call, each a top-level theorem with its own hypotheses, and each is a job of its own: attacked first (the
Critic, a counterexample confirmed by a second program), stated again once when refuted (the counterexample and the drift
lines in hand), taken as false when refuted again, then searched for 10 turns, and planned when stuck (the planner of
R-115, its lemmas hidden steps one level down; at most 3 levels, at most 12 lemmas a plan). The row's own search runs
beside them with the adopted steps and the hidden steps as stubs (R-91); its conditional proof is put together with
the closed nodes' files and the adopted rows' accepted proofs, and only that whole file goes to the certificate check
against the row's signed statement (invariant 1: a node compiles, it is never `proved`).

Every change of a node is a `subgoal` event on the row (server/plans.py); its search, attack and evidence carry `node`
and are the node's records, never the row's (`NodeBus`). No step becomes a row: a stuck search's lemmas go into the
tree, not into the margin."""

from __future__ import annotations

import asyncio
import re
import time

from agents import assemble, contexts, definitions, faults, leanfile, page_lean, planner, well_formed
from agents.bus import new_id
from agents.schemas import extract_json, step_title
from agents.views import marked
from kernel import leanid
from server.plans import node_fault, unfinished  # noqa: F401  (the fold and Prove agree on what is unfinished)

NODE_TURNS = contexts.CONTEXT_TURNS   # a step's context; its search is a row's (agents/contexts.py): the rounds are its contexts
MAX_LEVEL = 3
_ALIAS = re.compile(rf"^\s*(?:noncomputable\s+)?(?:def|abbrev)\s+({leanid.IDENT})\s*(?P<args>(?:\([^()]*\)\s*)*)(?::[^=]*)?:=\s*"
                    rf"(?P<body>{leanid.IDENT}(?:\s+[^\s()]+)*)\s*$", re.S)
LIVE = ("stated", "attacking", "restating", "searching", "planning")
KEPT = ("closed", "false", "dead", "superseded", "unused", "residue", "stopped")     # a node no plan's end touches
# what a node was doing when a Stop or a hold's cancel cut it (else every step says "stopped", and the Chair takes steps
# whose searches had ended long before for searches cut short)
DOING = {"stated": "waiting to start", "attacking": "under the Critic's attack", "restating": "being stated again",
         "planning": "being planned one level down", "planned": "waiting for the lemmas of its plan"}


ORDINAL = {2: "second", 3: "third", 4: "fourth"}


def cut_why(state: str | None, round_: int | None = None) -> str:
    """The why of a node a stop cut: "stopped while <what it was doing>"; a plain "stopped" when that is not known."""
    if state == "searching":
        doing = (f"in its {ORDINAL.get(round_, f'{round_}th')} round (the planner's sheet and toolkit, then {NODE_TURNS} more turns)"
                 if (round_ or 0) >= 2 else "in its first search")
    else:
        doing = DOING.get(state or "")
    return f"stopped while {doing}" if doing else "stopped"


def is_stopped(why: object) -> bool:
    """A node's why says a stop cut it ("stopped", "stopped while …")."""
    return str(why or "").startswith("stopped")
class NodeBus:
    """The page bus for one node's jobs: every event it appends carries `node`, so that the node's search, attack and
    evidence are its own records and never the row's (server/store.py files them under by_type["node"])."""

    def __init__(self, bus, node: str):
        self._bus, self.node = bus, node

    def __getattr__(self, k):
        return getattr(self._bus, k)

    async def append(self, ev: dict) -> dict:
        return await self._bus.append({**ev, "node": self.node})


def theorem_for(parent_theorem: str, item: str, taken: set[str] | frozenset = frozenset()) -> str:
    """A hidden step's theorem: the row's theorem and the step's item, `claim_x_s3`; `claim_x_s3_2` (and on) when an
    earlier plan's step holds that name (`taken`). Items are numbered per plan, and a plan may rest on an earlier plan's
    proved steps (R-193): two plans' s3 would otherwise be one name twice in one assembly, which Lean refuses."""
    name, k = f"{parent_theorem}_{item}", 2
    while name in taken:
        name, k = f"{parent_theorem}_{item}_{k}", k + 1
    return name


def aliases(rows: list[dict]) -> dict[str, str]:
    """{name: what it stands for} of the page's definitions that only name another page definition at fixed arguments
    (`N0 := NumberWithExactlyPartial a p b 0`). A hidden step writes them out in full. A rule on text (R-237): it reads
    the signed definition rows, which the fold holds as text with no kernel at hand, and it only refuses (a hidden step
    told to write the alias out, `alias_refusal`), never accepts. Tests: tests/test_hidden_subgoals.py."""
    names = {n for r in rows for n in r["names"]}
    out = {}
    for r in rows:
        m = _ALIAS.match(" ".join(r["decl"].split()))
        if m and len(r["names"]) == 1 and m.group("body").split()[0] in names - {m.group(1)}:
            out[m.group(1)] = m.group("body")
    return out


def alias_refusal(text: str, al: dict[str, str]) -> str | None:
    used = [n for n in al if page_lean.mentions(text, n)]
    if not used:
        return None
    return ("write the page's aliases out in full in a hidden step: " + "; ".join(f"`{n} …` is `{al[n]}`" for n in used))


def uncommented(text: str) -> str:
    return re.sub(r"--[^\n]*", "", re.sub(r"/-.*?-/", "", text, flags=re.S))


REFUSED = {"axiom", "example", "instance", "lemma", "opaque", "variable", "namespace", "universe"}


def gate(text: str, theorem: str, prefix: str | None = None, cmds: list[dict] | None = None) -> str | None:
    """Why a hidden step's Lean is refused before compiling, or None, from what Lean's parser read in it (`cmds`, the
    outline of `text`; read here when not given, by a caller that asked Lean first): one theorem by its name, `:= by
    sorry` or `:= sorry` its body and no `sorry` in its statement, its own definitions named `<theorem>_…`, nothing
    refused at the top level. What is inside a declaration (`admit`, `native_decide`, a `sorry` in a definition) is the
    compile's to say (`check`)."""
    from agents import lean_read, lean_shape as sh
    cmds = lean_read.cached(text) if cmds is None else cmds
    bad = sorted({sh.word(c) for c in cmds if sh.word(c) in REFUSED})
    if bad:
        return f"no {', '.join(bad)} in a hidden step"
    found = [c["name"] for c in sh.theorems(cmds)]
    if found != [theorem]:
        return f"exactly one theorem, named {theorem}" + (f", not {', '.join(found)}" if found else "")
    thm = sh.theorems(cmds)[0]
    if not thm.get("sorryBody") or thm.get("sorryInSig"):
        return "the theorem's body is `:= by sorry`, the only sorry"
    # a notion of the steps' own is named after the row (`prefix`), so that the steps that share it share its name
    # (a plan's polynomial h, used by several steps, cannot be named after each)
    own = prefix or theorem
    bad = [c["name"] for c in sh.declarations(cmds) if c.get("keyword") in ("definition", "abbrev")
           and not c["name"].startswith(own + "_")]
    if bad:
        return f"name a notion of the steps' own {own}_…, not {', '.join(bad)}"
    return None


def own_defs(cmds: list[dict]) -> list[str]:
    """The definitions a step declares, as Lean's parser read them."""
    from agents import lean_shape as sh
    return [c["name"] for c in sh.declarations(cmds) if c.get("keyword") in ("definition", "abbrev")]


async def check(kernel, text: str, theorem: str, rows: list[dict], al: dict[str, str], *,
                prefix: str | None = None) -> tuple[dict | None, str | None]:
    """({lean, theorem, ownDefs}, None) for a hidden step that compiles on the page's definitions with its one `sorry`, or
    (None, why). autoImplicit is off in the kernel (M): every variable is bound in the header. The top level is read by
    Lean's parser before the compile, what is inside a declaration by the compile (`own`): only the theorem rests on
    `sorry`, and nothing rests on an axiom beyond the permitted ones."""
    from agents import lean_read, lean_shape as sh
    body = page_lean.without_page_scope(text.strip())
    body = "\n".join(l for l in body.splitlines() if not l.startswith("import "))
    cmds = (await lean_read.outlines(kernel, [body]))[0]
    why = gate(body, theorem, prefix, cmds) or alias_refusal(body, al)
    if why:
        return None, why
    body = sh.noncomputable(body, cmds)
    secs = [{"names": r["names"], "decl": r["decl"]} for r in definitions.needed(rows, [body])]
    lean = page_lean.page_file(secs, body)
    c = await kernel.compile(lean, [theorem], inspect=True, own=True)
    errors = [m for m in c.get("messages") or [] if m.get("severity") == "error"]
    if errors:
        return None, "\n".join(f"line {e.get('line')}: {e.get('text')}" for e in errors)        # every error, whole
    ax = set((c.get("axioms") or {}).get(theorem, []))
    if "sorryAx" not in ax:
        return None, "the theorem must rest on its one sorry"
    beyond = sh.resting({n: d for n, d in (c.get("own") or {}).items() if sh.own_name(n) != theorem},
                        sh.PERMITTED) | {k: v for k, v in sh.resting({n: d for n, d in (c.get("own") or {}).items()
                                                                       if sh.own_name(n) == theorem},
                                                                      sh.PERMITTED | {"sorryAx"}).items()}
    if beyond:
        said = sorted({sh.axiom_word(a) for v in beyond.values() for a in v})
        if said == ["sorry"]:
            return None, "the theorem's body is `:= by sorry`, the only sorry"
        return None, f"no {', '.join(w for w in said if w != 'sorry')} in a hidden step"
    th = ((c.get("inspect") or {}).get(theorem.rsplit(".", 1)[-1]) or {}).get("typeHash")
    return {"lean": lean, "theorem": theorem, "ownDefs": own_defs(cmds), **({"typeHash": th} if th else {})}, None


def lemma_lean(statement: dict, lemma: dict) -> str:
    """A planner's lemma as a node's statement file: the stuck statement's preamble, the lemma `:= by sorry`, its trailer."""
    return f"{planner.preamble_of(statement)}\n{planner.lemma_source(lemma)} := by\n  sorry\n{planner.trailer_of(statement)}"


def lemma_file(statement: dict, lemma: dict) -> str:
    """A planner's lemma with the proof it wrote in its own file: the preamble, the lemma and its kept
    proof, the trailer. Its siblings it names (`rests`) are put above it when the node's file is put together."""
    return f"{planner.preamble_of(statement)}\n{planner.lemma_source(lemma)} :={lemma['proof']}\n{planner.trailer_of(statement)}"


def restated_hash(node: dict) -> None:
    """A node stated again takes its new statement's type hash, the one Lean read when the restatement was checked
    (`_restatedHash`, set by the restate callback), or none: the old hash names the statement it no longer has, and the
    assembly would refuse the step for it (`assemble.postcondition`)."""
    th = node.pop("_restatedHash", None)
    if th:
        node["typeHash"] = th
    else:
        node.pop("typeHash", None)


def needed_kids(n: dict, kids: list[dict], by_id: dict[str, dict]) -> list[dict]:
    """The lemmas a planned node's proof uses, followed through kept proofs' `rests` (R-179): the node is
    ready once these are; without a plan's proof, all of them."""
    main = n.get("main") or n.get("_main")
    direct = n.get("lemmaUses")
    if not main or direct is None or not all(k.get("theorem") for k in kids):
        # without Lean's answer (an older plan): every lemma is needed, never a guess from the text
        return kids
    rows = [{"name": k["theorem"], "rests": [by_id[r]["theorem"] for r in k.get("rests") or [] if r in by_id]} for k in kids]
    names = set(planner.used_lemmas(list(direct), rows))
    return [k for k in kids if k["theorem"] in names]


# a node and an adopted step compared both ways by the kernel: one stated from the other by these tactics
BRIDGE = ("  (try casesm* _ ∧ _)\n  first\n    | (apply {by} <;> first | assumption | omega | "
          "(refine ⟨?_, ?_⟩ <;> first | assumption | omega | (norm_num; done)) | (norm_num; done))\n"
          "    | (simp_all [{by}]; done)\n")
_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_'.]*")
_SYMBOL = re.compile(r"(?<![A-Za-z0-9_'.])\d+|[^\sA-Za-z0-9_'.(){}\[\]:,⟨⟩⦃⦄]")


def bridge_file(lean: str, theorem: str, by: str, unfold: list[str] | tuple = ()) -> str:
    """`theorem`'s statement file with its `sorry` replaced by the bridge from `by`, which a stub then states above it.
    `unfold`: the page's definitions, unfolded first, so that a row stated through them meets a node stated
    without them; `intros` first, so that `∀ q, 0 < q → …` meets binders."""
    from agents.search import theorem_parts
    pre, header, post = theorem_parts(lean, theorem)          # read by Lean (the caller asked it first)
    core = (f"((try casesm* _ ∧ _) <;> first | (apply {by} <;> first | assumption | omega | "
            f"(refine ⟨?_, ?_⟩ <;> first | assumption | omega | (norm_num; done)) | (norm_num; done)) | (simp_all [{by}]; done))")
    ways = [core] + ([f"((try simp only [{', '.join(unfold)}] at *); {core})"] if unfold else []) \
        + [f"((try simp only [{', '.join([*unfold, 'one_div'])}] at *); {core})"]
    body = "  (try intros)\n  first\n" + "".join(f"    | {w}\n" for w in ways)
    return f"{pre}{header}\n{body}{post}"


def conclusion(lean: str, theorem: str) -> str:
    """The statement's conclusion: its header after the first `:` outside brackets (two statements of one fact share
    their conclusion however their hypotheses are written).
    A rule on text (R-237) for ranking similar statements; it decides no mark."""
    m = re.search(rf"theorem\s+{re.escape(theorem)}(?!{leanid.CONT})([\s\S]*?):=", lean)
    if not m:
        return ""
    head, depth, cut = m.group(1), 0, -1
    for i, ch in enumerate(head):
        if ch in "([{⦃⟨":
            depth += 1
        elif ch in ")]}⦄⟩":
            depth -= 1
        elif ch == ":" and depth == 0 and head[i + 1:i + 2] != "=":
            cut = i
            break
    return head[cut + 1:] if cut >= 0 else head


def _final(text: str) -> str:
    """The conclusion with its leading `∀ …,` and its hypotheses `A →` taken off: `∀ q : ℚ, 0 < q → P q` is `P q`, as
    `(q : ℚ) (hq : 0 < q) : P q` is."""
    t = text.strip()
    while True:
        if t.startswith("∀"):
            depth = 0
            for i, ch in enumerate(t):
                depth += ch in "([{⦃⟨"
                depth -= ch in ")]}⦄⟩"
                if ch == "," and depth == 0:
                    t = t[i + 1:].strip()
                    break
            else:
                return t
            continue
        depth, cut = 0, -1
        for i, ch in enumerate(t):
            depth += ch in "([{⦃⟨"
            depth -= ch in ")]}⦄⟩"
            if ch == "→" and depth == 0:
                cut = i
        if cut < 0:
            return t
        t = t[cut + 1:].strip()


def conclusion_words(lean: str, theorem: str) -> set[str]:
    """The names, operators and numerals of the conclusion proper (`_final`), bound variables left out.
    A rule on text (R-237) for ranking similar statements; it decides no mark."""
    whole = conclusion(lean, theorem)
    head = _final(whole)
    bound = set(re.findall(r"[∀∃λ]\s*([^,:]+?)\s*[,:]", whole))
    names = {w for b in bound for w in re.split(r"[\s()]+", b) if w}
    m = re.search(rf"theorem\s+{re.escape(theorem)}(?!{leanid.CONT})([\s\S]*?):=", lean)
    binders = set(re.findall(r"[({\[⦃]\s*([^:()]*?)\s*:", m.group(1))) if m else set()
    names |= {w for b in binders for w in b.split()}
    words = {w for w in _IDENT.findall(head) if w not in names and (len(w) > 1 or "." in w)}
    return words | set(_SYMBOL.findall(head))


def candidates(node: dict, pool: list[dict], k: int = 4) -> list[dict]:
    """The closed facts worth the kernel's comparison with a statement: an equal `typeHash` first,
    with no ranking; then the best by their conclusions' words, at most `k` in all."""
    th = node.get("typeHash")
    exact = [c for c in pool if th and c.get("typeHash") == th]
    mine = conclusion_words(node.get("lean") or "", node["theorem"])
    scored = []
    for c in pool:
        if c in exact or not mine:
            continue
        theirs = conclusion_words(c.get("lean") or "", c["theorem"])
        j = len(mine & theirs) / len(mine | theirs) if theirs else 0.0
        if j >= 0.5:
            scored.append((j, c))
    return (exact + [c for _, c in sorted(scored, key=lambda x: -x[0])])[:k]


def statement_words(lean: str, theorem: str) -> set[str]:
    """The names a statement's header uses beyond its own binders' (`Nat.choose`, `Nat.Prime`, `MOD`), its operators and
    its numerals: what two statements of the same fact share however their variables and hypotheses are named.
    A rule on text (R-237) for ranking similar statements; it decides no mark."""
    m = re.search(rf"theorem\s+{re.escape(theorem)}(?!{leanid.CONT})([\s\S]*?):=", lean)
    if not m:
        return set()
    head = m.group(1)
    bound = set(re.findall(r"[({\[⦃]\s*([^:()]*?)\s*:", head))
    names = {w for b in bound for w in b.split()}
    words = {w for w in _IDENT.findall(head) if w not in names and (len(w) > 1 or "." in w)}
    return words | set(_SYMBOL.findall(head))


def likely_same(node: dict, steps: list[dict], k: int = 2, floor: float = 0.6) -> list[dict]:
    """The adopted steps worth the kernel's comparison with a node, at most `k`: those whose statements share most of
    the node's names (Jaccard ≥ `floor`), best first. Without it every node of a tree would cost two compiles per
    adopted step (page 16's c5 had eight)."""
    mine = statement_words(node.get("lean") or "", node["theorem"])
    if not mine:
        return []
    scored = []
    for s in steps:
        theirs = statement_words(s["lean"], s["theorem"])
        j = len(mine & theirs) / len(mine | theirs) if theirs else 0.0
        if j >= floor:
            scored.append((j, s))
    return [s for _, s in sorted(scored, key=lambda x: -x[0])[:k]]


def stub(node: dict) -> dict:
    """A node as a stub of the search above it (R-91): its statement, the node id in place of a row's."""
    return {"claimId": node["node"], "ref": node.get("title") or node["theorem"], "theorem": node["theorem"], "lean": node["lean"]}


async def state_again(llm, messages: list[dict], check, *, tries: int = 2, log=print) -> tuple[dict | None, str]:
    """A step stated again (TREE_RESTATE): `check(reply text)` -> (got, why), asked once more, told why, when the new
    statement is refused (else a restatement that fails to parse leaves the step open for good). (got, "") or (None, the
    last why)."""
    messages, why = list(messages), ""
    for attempt in range(1, tries + 1):
        r = await llm.chat(messages, tag="formaliser.tree", temperature=0.2)
        got, why = await check(r.get("content") or "")
        if got is not None:
            return got, ""
        log(f"not stated again (attempt {attempt}): {str(why)[:160]}")
        messages += [{"role": "assistant", "content": r.get("content") or ""},
                     {"role": "user", "content": f"That statement was refused: {why}\nFix it and reply with the whole JSON object again."}]
    return None, why or "no statement"


class Tree:
    """One tree under one row: its nodes, their jobs, and the records they leave."""

    def __init__(self, ctx: dict, parent: dict, statement: dict, *, reply: dict | None, slots: asyncio.Semaphore,
                 attack, search, plan, restate, recheck, on_false=None, log=print, begin=None, end=None, link=None,
                 on_closed=None, readback=None, second=None, coverage=None, compare=None, cover=None):
        self.ctx, self.parent, self.statement, self.reply = ctx, parent, statement, reply
        self.bus = ctx["bus"]
        self.slots = slots
        self.attack, self.search, self.plan, self.restate, self.recheck = attack, search, plan, restate, recheck
        self.on_false = on_false
        self.begin, self.end = begin, end          # a node's own job record (driver: its `told`)
        # an adopted step that says what a node says: `link` compares them by the kernel, `on_closed` gives a
        # closed node's proof to the step's row; `conditions` are the adopted steps, signed, as stubs
        self.link, self.on_closed = link, on_closed
        self.second = second                       # what a failure earns the node's next context (a sheet, or its last file)
        self.contexts = contexts.of(ctx.get("budgets"))[0]   # a step's rounds: the contexts of agents/contexts.py
        # a restatement's fit, its adaptation and its write are one step, so two siblings see each other
        self.plan_lock = asyncio.Lock()
        self.at_rows: set[str] = set()             # adopted rows proved while a node saying the same was at work
        self.toolkit_lock = asyncio.Lock()         # what is added to the toolkit, one writer at a time
        self.readback = readback                   # the node's statement in textbook notation, from its Lean
        self.coverage = coverage                   # the coverage lookup on a stated node
        # closed work reused: `compare` finds a closed fact a stated node
        # follows from, `cover` compares a closed node with the nodes still open and the rows not yet proved
        self.compare, self.cover = compare, cover
        self.conditions: list[dict] = []
        # a step of the row's own plan taken as false or dead ends the plan: its
        # siblings are stopped and `on_dead` is called once (the driver stops the row's own search and asks for ideas)
        self.dead: dict | None = None
        self.skeleton: str | None = None           # the plan's proof when the plan compiled as one file (R-194)
        self.toolkit: dict | None = None           # the capable model's toolkit for a cheaper prover (agents/toolkit.py, R-197)
        self.on_dead = None
        self.log = log
        self.nodes: dict[str, dict] = {}
        self.solutions: dict[str, str] = {}
        self.tasks: list[asyncio.Task] = []
        self.t0 = time.monotonic()
        # every step's first round before any sheet: the nodes not yet
        # past their first round, and a condition a node's second round waits on until there are none
        self.firsts: set[str] = set()
        self.firsts_done = asyncio.Condition()
        self.on_change = None                      # told of every change of a node's state (the forecast, agents/forecast_live)

    async def first_done(self, node: dict) -> None:
        """The node is past its first round (closed, failed it, or ended otherwise): the second rounds may go once none is left."""
        if node["node"] in self.firsts:
            async with self.firsts_done:
                self.firsts.discard(node["node"])
                self.firsts_done.notify_all()

    async def after_firsts(self, node: dict) -> None:
        """Wait, visibly, until every step of the tree is past its first round, before this node's sheet."""
        await self.first_done(node)
        if not self.firsts:
            return
        await self.put(node, state="searching", round=2, why="waiting for every step's first round before its sheet")
        async with self.firsts_done:
            await self.firsts_done.wait_for(lambda: not self.firsts)

    async def put(self, node: dict, **changes) -> dict:
        """A new `subgoal` event with the node as it now stands."""
        node.update({k: v for k, v in changes.items() if v is not None})
        # the node's files as they now stand, however they were set (a kept proof's file is set when the node is made)
        await self.read_parts(node, [node.get("solution"), node.get("main"), node.get("bridge")])
        ev = {"type": "subgoal", "id": new_id("sg"), "claimId": self.parent["id"], "author": "formaliser",
              "statementId": self.statement["id"], **{k: v for k, v in node.items() if not k.startswith("_")}}
        if "solution" in changes and changes["solution"]:
            ev["solution"] = changes["solution"]
            self.solutions[node["node"]] = changes["solution"]
            if (part := leanfile.known(changes["solution"])) is not None:
                ev["part"] = part.as_dict()
        ev.pop("_children", None)
        await self.bus.append(ev)
        if self.on_change is not None and ({"state", "round", "costClass"} & set(changes)):
            try:                                # the forecast as the tree changes (agents/forecast_live.Watch): never awaited
                self.on_change(self, node)
            except Exception as e:  # noqa: BLE001
                self.log(f"tree: the forecast was not told of {node.get('theorem')}: {e!r}"[:200])
        return node

    async def read_parts(self, node: dict, texts: list) -> None:
        """A node's file, plan proof or bridge Lean has not read yet (a kept lemma, the planner's file, a node's plan, the
        bridge from the adopted step it says the same as) made a Part now, so that its assembly joins Parts; the
        toolkit's macros read first."""
        todo = [t for t in texts if t and not leanfile.known(t)]
        if not todo or "kernel" not in self.ctx:
            return
        pre = [self.toolkit["file"]] if (self.toolkit or {}).get("file") else []
        try:
            await well_formed.read_parts(self.ctx["kernel"], [well_formed.item(t, node.get("theorem") or "", node.get("lean") or "",
                                                                                preludes=pre) for t in todo], log=self.log)
        except Exception as e:  # noqa: BLE001  (read again at the next change; a join that needs it ends on NotRead)
            self.log(f"tree: {node.get('theorem')}'s file not read as a part: {e!r}"[:200])

    def new_node(self, *, level: int, theorem: str, lean: str, title: str | None, origin: str, parent_node: str | None = None,
                 item: str | None = None, text: str = "", own_defs=(), statement: dict | None = None) -> dict:
        nid = new_id("nd")
        node = {"node": nid, "parentNode": parent_node, "level": level, "item": item, "replyId": (self.reply or {}).get("id") if level == 1 and origin == "answer" else None,
                "title": step_title(title) or step_title(theorem.rsplit("_", 1)[-1]), "theorem": theorem, "lean": lean,
                "origin": origin, "state": "stated", "ownDefs": list(own_defs) or None, "_text": text, "_tries": 0, "_replans": 0}
        self._mark_since(node)
        self.nodes[nid] = node
        return node

    def _mark_since(self, node: dict) -> None:
        """A step of the answer carries what changed since the answer was written, in the rows it names (agents/since.py)."""
        if node.get("level") == 1 and node.get("replyId") and node.get("replyId") == (self.reply or {}).get("id") and (self.reply or {}).get("since"):
            node["_since"] = self.reply["since"]

    def known_node(self, ev: dict, solution: str) -> dict:
        """A node closed by an earlier tree on the same statement and answer, taken as it stands (work kept, B)."""
        node = {k: ev.get(k) for k in ("node", "parentNode", "level", "item", "replyId", "title", "theorem", "lean", "origin", "ownDefs")}
        node.update(state="closed", _text="", _tries=0, _replans=0)
        self.nodes[node["node"]] = node
        self.solutions[node["node"]] = solution
        return node

    def resumed_node(self, ev: dict) -> dict:
        """A node a restart or a Stop cut off, run again from its statement under the same id (its old lemmas, if it had
        planned, are superseded by the caller)."""
        node = {k: ev.get(k) for k in ("node", "parentNode", "level", "item", "replyId", "title", "theorem", "lean", "origin", "ownDefs",
                                       "readback")}       # read back already: not asked again
        node.update(state="stated", _text="", _tries=0, _replans=0, _resume=True)
        self._mark_since(node)
        # past its attack before it was cut (searching, planning, left open after its turns): not attacked again
        # (a resumed step is not paid for twice)
        if ev.get("state") not in ("stated", "attacking", "restating") or ev.get("turn"):
            node["_attacked"] = True
        if (f := node_fault(ev)):               # the failure it ran into: the same one again is a bug a tap cannot help
            node["fault"] = f
        self.nodes[node["node"]] = node
        return node

    def kept_node(self, ev: dict) -> dict:
        """A node of an earlier run, taken as it stands and not run again (open after its turns, false, dead, a residue's)."""
        node = {k: v for k, v in ev.items() if k not in ("id", "type", "seq", "ts", "t0", "solution", "claimId", "author", "statementId",
                                                          "board", "page")}
        node.update(_text="", _tries=0, _replans=0, _keep=True)
        self.nodes[node["node"]] = node
        return node

    def rebuilt(self, ev: dict, latest: dict[str, dict], sols: dict[str, str]) -> dict | None:
        """A node of an earlier run of this tree, as Prove takes it up again: kept when closed, run again from
        its statement when it is unfinished, and, when it planned and a lemma below it is unfinished, its plan kept and
        only that lemma run again; None when nothing under it is to be run."""
        nid = ev["node"]
        if nid in sols:
            n = self.known_node(ev, sols[nid])
            n["_keep"] = True
            return n
        if ev.get("lean") and unfinished(ev):
            return self.resumed_node(ev)
        if ev.get("kept") and ev.get("main"):     # a kept proof waiting for its siblings: kept as it stands, never run
            return self.kept_node(ev)
        kids = [k for k in latest.values() if k.get("parentNode") == nid and k.get("state") != "superseded"]

        def pending(k: dict) -> bool:
            return unfinished(k) or any(pending(x) for x in latest.values() if x.get("parentNode") == k["node"] and x.get("state") != "superseded")
        if ev.get("state") == "planned" and ev.get("main") and kids and any(pending(k) for k in kids):
            node = self.kept_node(ev)
            node.pop("_keep")
            node.update(_main=ev["main"], _kids=[self.rebuilt(k, latest, sols) or self.kept_node(k) for k in kids])
            return node
        return None

    def children(self, node: dict) -> list[dict]:
        return [n for n in self.nodes.values() if n.get("parentNode") == node["node"] and n["state"] not in ("superseded", "unused")]

    def start(self, node: dict) -> None:
        """The node's run as a task of the tree; its lemmas run inside it, so cancelling it stops the whole branch."""
        task = asyncio.create_task(self.run(node))
        node["_task"] = task
        self.tasks.append(task)

    async def set_aside(self, used: list[str]) -> list[dict]:
        """The row's proof was found resting on `used` (node ids and adopted rows): every other step at level 1 that is
        not closed or refuted, with its lemmas, is stopped and marked `unused` (a tree may otherwise run
        many steps to their end for a proof that uses few). The steps used, and
        what is under them, go on. Returns the nodes set aside."""
        keep = set(used)
        out = []
        for n in [n for n in self.nodes.values() if n.get("level", 1) == 1 and n["node"] not in keep]:
            if n["state"] in ("closed", "false", "superseded", "unused", "residue"):
                continue
            if (task := n.get("_task")) is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            branch = [n]
            while branch:
                x = branch.pop()
                branch += [k for k in self.nodes.values() if k.get("parentNode") == x["node"]]
                if x["state"] not in ("closed", "false", "superseded"):
                    await self.put(x, state="unused", why="the row's proof does not use it")
                    out.append(x)
        return out

    async def row_proved(self, claim_id: str, ref: str | None) -> list[dict]:
        """An adopted row proved elsewhere while nodes that say the same search on: they stop, and are ready by
        that row's proof (`node_ready`). Whoever is proved first, one proof."""
        out = []
        self.at_rows.add(claim_id)
        for n in [n for n in self.nodes.values() if n.get("sameAs") == claim_id and n["state"] in LIVE]:
            if (task := n.get("_task")) is not None and not task.done() and task is not asyncio.current_task():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await self.put(n, state="open", why=f"{ref or claim_id} is proved, and it says the same")
            out.append(n)
        return out

    async def stop_siblings(self, node: dict) -> list[dict]:
        """A node taken as false (or a step of the row's plan left dead) ends its plan (its siblings would search on,
        planning lemmas, for a plan that cannot close):
        every sibling still at work, with its lemmas, is stopped and marked `stopped`. Closed and false nodes are kept:
        they are facts the next plan is told. Returns the nodes stopped."""
        why = f"{node.get('title') or node['theorem']} is {'false' if node['state'] == 'false' else 'dead'}: the plan cannot close"
        out = []
        for n in [n for n in self.nodes.values() if n.get("parentNode") == node.get("parentNode") and n["node"] != node["node"]]:
            if n["state"] in KEPT:
                continue
            if (task := n.get("_task")) is not None and not task.done() and task is not asyncio.current_task():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            branch = [n]
            while branch:
                x = branch.pop()
                branch += [k for k in self.nodes.values() if k.get("parentNode") == x["node"]]
                if x["state"] in LIVE or x["state"] == "planned" or (x["state"] == "open" and is_stopped(x.get("why"))):
                    await self.put(x, state="stopped", why=why)
                    out.append(x)
        if out:
            self.log(f"tree: {node['theorem']} {'false' if node['state'] == 'false' else 'dead'}: {len(out)} node(s) stopped")
        return out

    async def plan_dead(self, node: dict) -> None:
        """A step of the row's own plan (level 1) taken as false or left dead: the plan is dead, its siblings stopped."""
        await self.stop_siblings(node)
        if node.get("level", 1) == 1 and self.dead is None:
            self.dead = {"node": node["node"], "title": node.get("title") or node["theorem"], "state": node["state"]}
            if self.on_dead:
                try:
                    await self.on_dead(self, node)
                except Exception as e:  # noqa: BLE001
                    self.log(f"tree: the dead plan was not handled: {e!r}"[:200])

    # ---- one node ----

    async def run(self, node: dict) -> str:
        """A node's whole life, as a job of its own with its own `told` record (`begin`, `end`): attacked, searched,
        planned when stuck; returns its final state. A failure in its chain leaves the node open with a warning sign on
        the row's detail (`fault`), and the other nodes go on."""
        t0 = time.monotonic()
        node["_busy"] = True
        node["_faults"] = faults.collect()      # this node's own: its task's context, not the row job's
        node.pop("_cut", None)
        before = node.pop("fault", None)        # running again: the failure that left it open is history
        if before:
            node.pop("why", None)
        if self.second and node.get("_kids") is None and not node.get("_keep"):
            self.firsts.add(node["node"])
        if self.begin:
            await self.begin(self, node)
        state = "open"
        try:
            state = await self._run(node)
            return state
        except asyncio.CancelledError:
            state = "stopped"
            node.setdefault("_cut", cut_why(node["state"], node.get("_round")))     # a plan waiting for its lemmas
            raise
        except Exception as e:  # noqa: BLE001  (one node's failure is its own)
            text = f"{type(e).__name__}: {e}"[:300]
            faults.fault(f"Formaliser (hidden step {node['theorem']})", text)
            # the same failure of our own code a second time: a tap cannot help, and the tree goes on without the node
            again = bool(before) and before.get("cls") == "workspace" and before.get("text") == text
            await self.failed(node, {"cls": "workspace", "text": text}, again=again)
            return "open"
        finally:
            node["_busy"] = False
            try:
                await asyncio.shield(self.first_done(node))
            except asyncio.CancelledError:
                pass
            if node.get("_kids") is None and "node" in node:
                # the node's cost class, as the forecast counts it
                try:
                    from agents.forecast_rates import node_class
                    # on the node for the `end` callback's put (the driver's, with the node's cost): no event of its own
                    node["costClass"] = node_class(node, len(self.children(node)), (node.get("_round") or 1) >= 2)
                except Exception as e:  # noqa: BLE001
                    self.log(f"tree: {node['theorem']}'s class not recorded: {e!r}"[:200])
            if self.end:
                try:
                    await self.end(self, node, state, time.monotonic() - t0)
                except Exception as e:  # noqa: BLE001
                    self.log(f"tree: {node['theorem']}'s told record not written: {e!r}"[:200])

    async def failed(self, node: dict, f: dict, *, again: bool = False, why: str | None = None) -> None:
        """A failure left the node open: its fault with how to recover, or why it cannot be; a node
        that cannot be recovered is skipped, so that Prove does not run it again."""
        mine = [x for x in node.get("_faults") or [] if x.get("kind") != "degraded"]
        f = {**({"ts": mine[-1]["ts"]} if mine else {}), **f}           # "the log" opens where it failed
        how, why_not = faults.recovery(f, lane="formal", again=again)
        fault = {"cls": f.get("cls") or "workspace", "text": str(f.get("text") or "")[:300], "ts": f.get("ts") or int(time.time() * 1000),
                 "at": time.strftime("%H:%M:%S"), **({"how": how} if how else {}), **({"whyNot": why_not} if why_not else {})}
        await self.put(node, state="open", why=why or ("failed: the workspace" if fault["cls"] == "workspace" else "failed: a service"),
                       fault=fault, skipped=True if why_not else None)

    async def linked(self, node: dict) -> None:
        """The adopted step the node says the same as, both ways, by the kernel (`link`): {sameAs, sameRef, gives, bridge}
        on the node, or nothing. Ready when that row is proved; its proof given to the row when the node closes first."""
        if not (self.link and self.conditions and node.get("lean")):
            return
        try:
            got = await self.link(self, node)
        except Exception as e:  # noqa: BLE001  (a comparison that fails says nothing)
            self.log(f"tree: {node['theorem']} not compared with the adopted steps: {e!r}"[:200])
            return
        if got:
            await self.put(node, sameAs=got.get("sameAs"), gives=got.get("gives"), sameRef=got.get("ref"), bridge=got.get("bridge"))

    async def read_back(self, node: dict) -> None:
        """The node's Lean read back in textbook notation when it is stated, and again when it is stated again, so that
        the tree in the row's detail does not show the Lean alone. A read-back that fails says nothing; the node goes on."""
        if not (self.readback and node.get("lean")):
            return
        try:
            text = await self.readback(self, node)
        except Exception as e:  # noqa: BLE001
            self.log(f"tree: {node['theorem']} not read back: {e!r}"[:200])
            return
        if text:
            await self.put(node, readback=text)

    async def look_up(self, node: dict) -> None:
        """The node's Mathlib coverage as it is stated (agents/coverage.py): its call on the node, for the forecast. A
        lookup that fails or gives no call says nothing; the node goes on, and the forecast keeps the pooled rates."""
        if not (self.coverage and node.get("lean")):
            return
        try:
            got = await self.coverage(self, node)
        except Exception as e:  # noqa: BLE001
            self.log(f"tree: {node['theorem']} not looked up in Mathlib: {e!r}"[:200])
            return
        if got and got.get("call"):
            await self.put(node, coverage={k: got.get(k) for k in ("call", "declarations", "why")})

    async def closed(self, node: dict) -> None:
        """A node closed: its proof given to the adopted step it states, then every node that now follows by use closed
        too."""
        await self._gives(node)
        await self.settle(node)
        self.covered(node)

    def covered(self, node: dict) -> None:
        """The closed node compared, in a task of the tree's own, with the nodes still open and the rows not yet proved
        (the gate at closure): a duplicate is closed by its proof, never searched on."""
        if self.cover is None or node.get("_covered"):
            return
        node["_covered"] = True

        async def go():
            try:
                await self.cover(self, node)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  (a comparison that fails says nothing)
                self.log(f"tree: {node['theorem']} not compared with what is open: {e!r}"[:200])
        self.tasks.append(asyncio.create_task(go()))

    async def same_as(self, node: dict) -> str | None:
        """The gate at stating: a node that follows by the kernel from a closed fact of the page is closed by
        its proof, and one a deciding tactic closes as stated by that tactic (`decided`); never attacked or searched. None
        when neither closes it."""
        if self.compare is None or not node.get("lean") or node.get("_resume"):
            return None
        try:
            got = await self.compare(self, node)
        except Exception as e:  # noqa: BLE001  (a comparison that fails says nothing)
            self.log(f"tree: {node['theorem']} not compared with what is closed: {e!r}"[:200])
            return None
        if not got:
            return None
        if got.get("decided"):
            await self.put(node, state="closed", solution=got["solution"], why=f"decided as stated by `{got['decided']}`: no search")
        else:
            await self.put(node, state="closed", solution=got["solution"], sameRef=got.get("ref"),
                           why=f"follows from {got.get('ref')}, closed already: its proof")
        await self.closed(node)
        return "closed"

    async def close_from(self, n: dict, solution: str, ref: str) -> bool:
        """A node still open closed by the proof of a fact that closed meanwhile (the gate at closure): its own work
        stopped first, then written closed, under the tree's lock so that two closures do not both write it (invariant 9)."""
        async with self.plan_lock:
            if n["state"] not in ("stated", "attacking", "restating", "searching", "planning", "planned", "open") or n.get("kept"):
                return False
            done = asyncio.Event()
            n["_closing"] = done
            try:
                if (task := n.get("_task")) is not None and not task.done() and task is not asyncio.current_task():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                for k in [k for k in self.nodes.values() if k.get("parentNode") == n["node"]]:
                    branch = [k]
                    while branch:
                        y = branch.pop()
                        branch += [z for z in self.nodes.values() if z.get("parentNode") == y["node"]]
                        if y["state"] not in ("closed", "false", "superseded", "unused"):
                            await self.put(y, state="unused", why=f"{n.get('title') or n['theorem']} is closed by {ref}'s proof")
                await self.put(n, state="closed", solution=solution, sameRef=ref, why=f"says what {ref} says: closed by its proof")
            finally:
                done.set()
        await self.closed(n)
        return True

    async def _gives(self, node: dict) -> None:
        if self.on_closed and node.get("gives"):
            try:
                await self.on_closed(self, node)
            except Exception as e:  # noqa: BLE001  (the row's own search goes on)
                self.log(f"tree: {node['theorem']}'s proof not given to {node.get('sameRef')}: {e!r}"[:200])

    # ---- closed by use (R-179) ----

    async def keep_lemmas(self, kids: list[dict], lemmas: list[dict], st: dict) -> list[dict]:
        """The lemmas whose proof the planner wrote and the kernel compiled in the plan's file: never attacked or searched
        (R-177). One that names no sibling is closed now; one that does is closed by code once
        those are. Returns the kept nodes."""
        by_name = {k["theorem"]: k for k in kids}
        kept = []
        for k, l in zip(kids, lemmas):
            if not l.get("proof"):
                continue
            k.update(main=lemma_file(st, l), rests=[by_name[r]["node"] for r in l.get("rests") or [] if r in by_name], kept=True,
                     _keep=True, _attacked=True)
            kept.append(k)
        for k in kept:
            if not k["rests"]:
                await self.put(k, state="closed", solution=k["main"], why="proved in the planner's own file: kept")
            else:
                names = ", ".join(self.nodes[r].get("title") or self.nodes[r]["theorem"] for r in k["rests"])
                await self.put(k, state="planned", why=f"proved in the planner's own file from {names}: closed when they are")
        for k in kept:
            if k["state"] == "closed":
                await self.closed(k)
        return kept

    def needed(self, n: dict) -> list[dict]:
        return needed_kids(n, self.children(n), self.nodes)

    def ready(self, n: dict) -> bool:
        """The node's proof is complete by what has closed: closed; a kept lemma whose `rests` are; or a planned node whose
        proof's lemmas are (never one that rests on adopted steps: those wait for the rows' proofs)."""
        if n["state"] == "closed":
            return True
        if n.get("kept"):
            return all(r in self.nodes and self.ready(self.nodes[r]) for r in n.get("rests") or [])
        if not (n.get("main") or n.get("_main")) or n.get("uses") or n["state"] != "planned":
            return False
        need = self.needed(n)
        return bool(need) and all(self.ready(k) for k in need)

    def file_of(self, n: dict) -> str | None:
        if n["state"] == "closed":
            return self.solutions.get(n["node"]) or n.get("solution")
        if n.get("kept"):
            parts = [self.file_of(self.nodes[r]) for r in n.get("rests") or []]
            return assemble.assemble(parts, n["main"]) if all(parts) else None
        parts = [self.file_of(k) for k in self.needed(n)]
        return assemble.assemble(parts, n.get("main") or n["_main"]) if parts and all(parts) else None

    async def settle(self, start: dict) -> None:
        """After a closure: the kept lemmas beside it and the node above it that now follow are closed, and so on upwards;
        a planned node closed so stops the lemmas its proof does not use (`unused`)."""
        queue = [start]
        while queue:
            x = queue.pop(0)
            par = self.nodes.get(x.get("parentNode")) if x.get("parentNode") else None
            cands = [n for n in self.nodes.values() if n.get("kept") and n["state"] == "planned"
                     and n.get("parentNode") == x.get("parentNode") and n["node"] != x["node"]]
            if par is not None and par["state"] == "planned" and par not in cands:
                cands.append(par)
            for n in cands:
                if n["state"] == "closed" or not self.ready(n):
                    continue
                whole = self.file_of(n)
                if not whole:
                    continue
                await self.put(n, state="closed", solution=whole,
                               why="its kept proof's lemmas closed" if n.get("kept") else "closed by the lemmas its proof uses")
                if not n.get("kept"):
                    await self.drop_unneeded(n)
                await self._gives(n)
                queue.append(n)

    async def drop_unneeded(self, n: dict) -> list[dict]:
        """The lemmas of a closed node's plan its proof does not use, with what is under them: stopped and `unused`."""
        need = {k["node"] for k in self.needed(n)}
        out = []
        for k in [k for k in self.children(n) if k["node"] not in need and k["state"] not in ("closed", "false")]:
            if (task := k.get("_task")) is not None and not task.done() and task is not asyncio.current_task():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            branch = [k]
            while branch:
                y = branch.pop()
                branch += [z for z in self.nodes.values() if z.get("parentNode") == y["node"]]
                if y["state"] not in ("closed", "false", "superseded", "unused"):
                    await self.put(y, state="unused", why=f"{n.get('title') or n['theorem']}'s proof does not use it")
                    out.append(y)
        if out:
            self.log(f"tree: {n['theorem']} closed by its proof's lemmas: {len(out)} node(s) not needed, stopped")
        return out

    async def settle_all(self) -> None:
        """Every node checked once (the second chance before a residue is refused)."""
        for n in [n for n in self.nodes.values() if n["state"] == "closed"]:
            await self.settle(n)

    async def _run(self, node: dict) -> str:
        if node.get("_kids") is not None:       # its plan kept from an earlier run: only its unfinished lemmas run (rebuilt)
            kids = node.pop("_kids")
            uses = list(node.get("uses") or [])
            refs = ", ".join(c.get("ref") or c["theorem"] for c in self.conditions if c["claimId"] in uses)
            await self.put(node, state="planned", why=f"{len(kids)} lemmas, the unfinished run again")
            return await self.finish_plan(node, kids, uses, refs)
        try:
            same = await self.same_as(node)
            if same is not None:
                return same
            await asyncio.gather(self.linked(node), self.read_back(node) if not node.get("readback") else asyncio.sleep(0),
                                 self.look_up(node) if not node.get("coverage") else asyncio.sleep(0))
            while not node.pop("_attacked", False):
                await self.put(node, state="attacking")
                witness = await self.attack(self, node)
                if witness:
                    if await self.refuted(node, witness) == "restated":
                        continue
                    return "false"
                break
            # a node taken up again with its own failed attempt goes straight to what that failure earns
            resumed = node.pop("_resume", False) and self.second
            node["_round"] = 2 if resumed else 1
            if resumed:
                await self.after_firsts(node)
                await self.second(self, node)
            ended: list[str] = []

            async def run(k: int) -> dict | None:
                async with self.slots:          # alone, then a sheet and the toolkit after each failure, in a fresh context
                    await self.put(node, state="searching", round=node["_round"])
                    got = await self.search(self, node)
                if k == 0:
                    await self.first_done(node)
                return got

            async def next_(k: int, got: dict | None) -> bool:
                if node["_round"] == 1 and (got or {}).get("declined") and not node.get("_lead_attacked"):
                    # the prover said in words that the step is false: put to the test once per node, by the Critic's
                    # attack with its words as the lead; only a witness a second program confirms counts
                    node["_lead_attacked"] = True
                    await self.put(node, state="attacking")
                    witness = await self.attack(self, node, lead=str(got["declined"]))
                    if witness:
                        # stated again: compared, read back, attacked and searched again from the start, as after a
                        # restatement on the planner's word
                        ended.append(await self._run(node) if await self.refuted(node, witness, again=False) == "restated"
                                     else "false")
                        return False
                if not self.second:
                    return False
                node["_round"] += 1             # the sheet and the toolkit are written now, outside the slots
                if node["_round"] == 2:
                    await self.after_firsts(node)   # every step's first round before any sheet
                return bool(await self.second(self, node))
            got = await contexts.over(max(1, self.contexts - (node["_round"] - 1)), run,
                                      lambda g: bool(g and g.get("status") == "closed"), next_)
            if ended:
                return ended[0]
            if got and got.get("status") == "closed":
                await self.put(node, state="closed", solution=got.get("solution"), why=None)
                await self.closed(node)
                return "closed"
            if node["level"] >= MAX_LEVEL:
                await self.put(node, state="open", why=f"turns spent at level {MAX_LEVEL}, the last level")
                return "open"
            return await self.planned(node)
        except asyncio.CancelledError:
            if node["state"] in LIVE:
                node["_cut"] = cut_why(node["state"], node.get("_round"))
                node["state"] = "open"
                node["why"] = node["_cut"]
            raise

    async def refuted(self, node: dict, witness: str, *, again: bool = True) -> str:
        """A counterexample a second program confirmed: refuted once, the step is taken as a mis-statement and stated
        again once with it ("restated"); refuted again, or not stated again, it is false, its plan dead ("false").
        `again`: the restated step is linked, read back and looked up here (the attack's loop goes on from it); else the
        caller runs it from the start (`_run`), which does that."""
        node["_tries"] += 1
        if node["_tries"] == 1:
            await self.put(node, state="restating", counterexample=witness)
            lean = await self.restate(self, node, witness)
            if lean:
                for k in ("sameAs", "gives", "sameRef", "bridge", "readback"):
                    node.pop(k, None)
                node.pop("coverage", None)
                restated_hash(node)
                await self.put(node, lean=lean, restated=True)
                if again:
                    await asyncio.gather(self.linked(node), self.read_back(node), self.look_up(node))
                return "restated"
        await self.put(node, state="false", counterexample=witness,
                       why="refuted twice: taken as false" if node["_tries"] > 1 else "refuted, and not stated again")
        await self.plan_dead(node)
        if self.on_false:
            await self.on_false(self, node, witness)
        return "false"

    async def planned(self, node: dict) -> str:
        """A stuck node planned (R-115's planner): its lemmas hidden steps one level down, its own proof the skeleton's;
        closed when they all are, its file put together from theirs."""
        await self.put(node, state="planning")
        got = await self.plan(self, node)
        if got and got.get("proved"):             # the planner proved it outright: compiles, closed in the tree
            await self.put(node, state="closed", solution=got["proved"], why="proved outright by the planner")
            await self.closed(node)
            return "closed"
        if got and got.get("failed"):
            # the planner's model did not answer: not the planner's word on the step (else it is stated again as if
            # refuted, then left open for good)
            await self.failed(node, {"cls": got.get("cls") or "service", "text": got["failed"]}, why=f"not planned: {got['failed']}")
            return "open"
        if not got or not (got.get("lemmas") or got.get("uses")):
            why = (got or {}).get("why") or "no plan compiled"
            if node.get("_tries", 0) == 0 and got and got.get("why") and node.get("lean"):
                # the planner's word that the step is false or unprovable as stated is a refutation too: stated again
                # once, told why (a lemma without `0 < p`, false at p = 0, is not left open as "no plan")
                node["_tries"] = 1
                await self.put(node, state="restating", counterexample=why)
                lean = await self.restate(self, node, why, planner=True)
                if lean:
                    for k in ("sameAs", "gives", "sameRef", "bridge", "readback"):
                        node.pop(k, None)
                    restated_hash(node)
                    await self.put(node, lean=lean, restated=True)
                    return await self._run(node)            # compared and read back again at its start
            for k in node.pop("_proved", None) or []:
                await self.put(k, state="superseded", why="no new plan")
            if node.get("_restate_failed"):          # the planner's reason stands, but no new statement compiled: Prove tries again
                await self.failed(node, {"cls": "restatement", "text": node.pop("_restate_failed")},
                                  why=f"not stated again: {why}")
                return "open"
            await self.put(node, state="open", why=why)
            return "open"
        node["_main"] = got["main"]
        if got.get("mainUses") is not None:     # the lemmas its proof uses, as Lean says
            node["lemmaUses"] = list(got["mainUses"])
        st = {"lean": node["lean"], "theorem": node["theorem"]}
        kids = [self.new_node(level=node["level"] + 1, theorem=l["name"], lean=lemma_lean(st, l), title=l.get("title") or l["name"],
                              origin="planner", parent_node=node["node"]) for l in got.get("lemmas") or []]
        for k, l in zip(kids, got.get("lemmas") or []):
            if l.get("typeHash"):
                k["typeHash"] = l["typeHash"]
        for k in kids:
            await self.put(k, state="stated")
        await self.keep_lemmas(kids, got.get("lemmas") or [], st)
        uses = list(got.get("uses") or [])       # adopted steps the plan's proof rests on beside its lemmas
        # lemmas of the old plan, proved, that the new one names: kept as its lemmas; the others superseded
        proved = node.pop("_proved", None) or []
        for k in proved:
            if k["node"] in uses:
                k["_keep"] = True
                kids.append(k)
            else:
                await self.put(k, state="superseded", why="the new plan does not use it")
        uses = [u for u in uses if u not in {k["node"] for k in proved}]
        refs = ", ".join(c.get("ref") or c["theorem"] for c in self.conditions if c["claimId"] in uses)
        await self.put(node, state="planned", why=f"{len(kids)} lemmas" + (f", and {refs}" if refs else ""), main=node["_main"],
                       uses=uses or None)
        return await self.finish_plan(node, kids, uses, refs)

    async def finish_plan(self, node: dict, kids: list[dict], uses: list[str], refs: str) -> str:
        """A planned node's lemmas run, and the node closed, waiting, planned again or left as their states say."""
        async def go(k: dict) -> str:
            return k["state"] if k.get("_keep") else await self.run(k)
        if node["state"] != "closed" and self.ready(node):
            # its proof complete already by kept lemmas: nothing under it is searched
            whole = self.file_of(node)
            if whole:
                await self.put(node, state="closed", solution=whole, why="closed by the lemmas its proof uses")
                await self.drop_unneeded(node)
                await self.closed(node)
                return "closed"
        # each lemma a task of its own, so that a false one can stop the others; cancelling this node's run
        # cancels the gather and with it every lemma's task. One lemma's failure is its own (a refused record must not
        # end a whole plan, and the tree, mid-run)
        if node.get("_main") or node.get("main"):
            need = {k["node"] for k in self.needed(node)}
            for k in kids:                      # a lemma the plan's proof does not use is never started
                if k["node"] not in need and k["state"] not in ("closed", "false", "unused") and not k.get("_keep"):
                    await self.put(k, state="unused", why=f"{node.get('title') or node['theorem']}'s proof does not use it")
        for k in kids:
            if k["state"] in ("unused",):
                continue
            k["_task"] = asyncio.create_task(go(k))
        kids = [k for k in kids if "_task" in k]
        got = await asyncio.gather(*(k["_task"] for k in kids), return_exceptions=True)
        for k in kids:                              # a lemma closed by another's proof is written closed before it counts
            if (ev := k.get("_closing")) is not None:
                await ev.wait()
        got = ["closed" if k["state"] == "closed" else x for k, x in zip(kids, got)]
        if node["state"] == "closed":               # closed by use while its lemmas ran (settle); the rest set aside
            return "closed"
        unneeded = {k["node"] for k in kids} - {k["node"] for k in self.needed(node)}
        kids, got = [k for k in kids if k["node"] not in unneeded] or kids, [x for k, x in zip(kids, got) if k["node"] not in unneeded] or got
        states = ["waiting" if k.get("sameAs") in self.at_rows else x if isinstance(x, str) else ("stopped" if k["state"] == "stopped" else "open")
                  for k, x in zip(kids, got)]
        if uses and all(s in ("closed", "waiting") for s in states):
            # its file is put together at the row's assembly, once the adopted steps it uses are proved (node_ready)
            await self.put(node, state="planned", why=f"rests on {refs}: waiting for its proof")
            return "waiting"
        if all(s == "closed" for s in states):
            whole = self.file_of(node) if node["state"] == "planned" else None
            whole = whole or assemble.assemble([self.solutions[k["node"]] for k in kids], node["_main"])
            await self.put(node, state="closed", solution=whole, why=None)
            await self.closed(node)
            return "closed"
        if any(s == "false" for s in states) and node["_replans"] < 1:
            # a lemma of this node's plan is false: the node is planned again once, told which (D: a node is planned
            # again before its lesson goes further up)
            node["_replans"] += 1
            node["_failed"] = [k for k, s in zip(kids, states) if s == "false"]
            # the closed lemmas are facts: told to the new plan as lemmas it may use by name, and
            # kept under the node when it does; the rest of the old plan is superseded
            node["_proved"] = [k for k in kids if k["state"] == "closed"]
            for k in kids:
                if k["state"] in ("open", "stopped"):
                    await self.put(k, state="superseded")
            return await self.planned(node)
        if all(s in ("closed", "waiting") for s in states):
            await self.put(node, state="planned", why="a lemma of its plan waits for an adopted step's proof")
            return "waiting"
        dead = "a lemma of its plan is false" if any(s == "false" for s in states) else "a lemma of its plan stayed open"
        await self.put(node, state="dead" if "false" in dead else "planned", why=dead)
        if "false" in dead:
            await self.plan_dead(node)
        return "dead" if "false" in dead else "open"

    # ---- the leaves a residue is made of ----

    def solution_of(self, node: dict) -> str | None:
        return self.solutions.get(node["node"])

    def open_leaves(self) -> list[dict]:
        """The nodes whose `sorry` the row's proof would still rest on: open ones with no children, under closed or
        planned nodes only (a dead branch is not a residue's); a node still at work is never one, nor one that rests on an
        adopted step or says the same as one: that step is a row already."""
        out = []
        for n in self.nodes.values():
            if n["state"] in ("closed", "superseded", "unused", "false", "dead", "residue", "stopped") or (n["state"] in LIVE and n.get("_busy")):
                continue
            if n.get("uses") or n.get("sameAs") or n.get("kept"):
                continue
            if self.children(n):
                continue
            out.append(n)
        return out

    def seconds(self) -> float:
        return round(time.monotonic() - self.t0, 1)


def words(node: dict) -> str:
    """A node's step as a model is told it: its text (or title), and what changed since in the rows it names (R-221)."""
    text = node.get("_text") or node.get("title") or ""
    return f"{text}\n{node['_since']}" if node.get("_since") else text


def lemma_names(nodes: list[dict]) -> list[str]:
    return [n["theorem"] for n in nodes]


def parse_steps(reply: str) -> dict[str, str]:
    d = extract_json(reply or "")
    out = {}
    for s in (d or {}).get("steps") or [] if isinstance(d, dict) else []:
        if isinstance(s, dict) and isinstance(s.get("item"), str) and isinstance(s.get("lean"), str):
            out[s["item"].strip()] = s["lean"]
    return out


def latest(events: list[dict], claim_id: str) -> dict[str, dict]:
    """{node: its newest subgoal event} under a row, with the newest solution and main of each kept beside it."""
    out: dict[str, dict] = {}
    for e in events:
        if e.get("type") == "subgoal" and e.get("claimId") == claim_id:
            prev = out.get(e["node"]) or {}
            out[e["node"]] = {**e, **({"solution": prev["solution"]} if prev.get("solution") and not e.get("solution") else {}),
                              **({"main": prev["main"]} if prev.get("main") and not e.get("main") else {})}
    return out


def node_ready(nid: str, nodes: dict[str, dict], proved: set[str]) -> bool:
    """A node the row's proof may rest on now: closed; in a residue whose row is proved; or planned with every lemma of
    its plan ready."""
    n = nodes.get(nid)
    if n is None:
        return False
    if n.get("state") == "closed":
        return True
    if n.get("sameAs") and n["sameAs"] in proved:    # the adopted step it says the same as is proved
        return True
    if n.get("state") == "residue":
        return ((n.get("residue") or {}).get("claimId") in proved)
    if n.get("kept") and n.get("state") == "planned":   # a kept proof: ready once the siblings it names are
        return all(node_ready(r, nodes, proved) for r in n.get("rests") or [])
    kids = needed_kids(n, [k for k in nodes.values() if k.get("parentNode") == nid and k.get("state") not in ("superseded", "unused")], nodes)
    uses = n.get("uses") or []
    return (bool(kids) or bool(uses)) and n.get("state") in ("planned", "open") and all(u in proved for u in uses) \
        and all(node_ready(k["node"], nodes, proved) for k in kids)


def projection_of(n: dict) -> str | None:
    """A residue's leaf proved from the residue, the file code writes for it (`server/plans.projection_file`): the one
    text a residue's leaf joins, which Lean reads as a Part before it is joined (`driver.read_glue`). None for a node
    that is no residue leaf, or whose statement cannot be read."""
    from server.plans import projection_file
    if n.get("state") != "residue":
        return None
    r = n.get("residue") or {}
    return projection_file(n, r.get("theorem") or "", int(r.get("k") or 0), int(r.get("n") or 1))


def leaves(nid: str, nodes: dict[str, dict], residues: dict[str, list[str]]) -> list[str] | None:
    """A ready node's proof as the files it is made of, in order, never joined: what the row's assembly writes with a
    namespace each (R-252), however deep the node. As `solution` reads the tree: a closed node's own file (or, planned,
    its needed lemmas' leaves and its plan's proof); a kept proof's rests and its own; a proved row's parts and the
    bridge from it; a residue's parts and the leaf's projection; a planned node's adopted steps' parts, its lemmas'
    leaves and its plan's proof. `residues`: {proved row: the files of its proof, in order}. None when one is missing."""
    n = nodes.get(nid)
    if n is None:
        return None

    def of(ids):
        got = [leaves(i, nodes, residues) for i in ids]
        return None if any(g is None for g in got) else [x for g in got for x in g]
    if n.get("kept") and n.get("main") and n.get("state") in ("planned", "closed"):
        # closed or not: the file recorded when it closed was its rests joined with it, a second copy of each sibling
        got = of(n.get("rests") or [])
        return got + [n["main"]] if got is not None else None
    kids = needed_kids(n, [k for k in nodes.values() if k.get("parentNode") == nid and k.get("state") not in ("superseded", "unused")], nodes)
    if n.get("state") == "closed":
        if n.get("main") and kids and not n.get("uses") and not n.get("kept"):
            got = of([k["node"] for k in kids])
            if got is not None:
                return got + [n["main"]]
        return [n["solution"]] if n.get("solution") else None
    if n.get("sameAs") and residues.get(n["sameAs"]) and n.get("bridge"):
        return [*residues[n["sameAs"]], n["bridge"]]
    if n.get("state") == "residue":
        sol = residues.get((n.get("residue") or {}).get("claimId") or "")
        proj = projection_of(n)
        return [*sol, proj] if sol and proj else None
    used = [residues.get(u) for u in n.get("uses") or []]
    got = of([k["node"] for k in kids])
    if not n.get("main") or got is None or any(u is None for u in used) or not (used or kids):
        return None
    return [x for u in used for x in u] + got + [n["main"]]


def solution(nid: str, nodes: dict[str, dict], residues: dict[str, str]) -> str | None:
    """A ready node's whole file: its own when closed; the proof of the adopted step it says the same as with the bridge
    from it; the residue's accepted proof and the leaf's projection from it; or its plan's proof put together with its
    lemmas' files and the adopted steps it uses. `residues`: {proved row (a residue, an adopted step): its accepted
    solution}."""
    n = nodes.get(nid)
    if n is None:
        return None
    if n.get("kept") and n.get("state") == "planned":   # a kept proof put together with the siblings it names
        parts = [solution(r, nodes, residues) for r in n.get("rests") or []]
        return assemble.assemble(parts, n["main"]) if all(parts) else None
    kids = needed_kids(n, [k for k in nodes.values() if k.get("parentNode") == nid and k.get("state") not in ("superseded", "unused")], nodes)
    if n.get("state") == "closed":
        if n.get("main") and kids and not n.get("uses") and not n.get("kept"):
            # put together again from its lemmas' files, not the file stored when it closed: an assembly the code got
            # wrong then is mended by the code now (a stored file may lack one of its lemmas)
            parts = [solution(k["node"], nodes, residues) for k in kids]
            if all(parts):
                return assemble.assemble(parts, n["main"])
        return n.get("solution")
    if n.get("sameAs") and residues.get(n["sameAs"]) and n.get("bridge"):
        return assemble.assemble([residues[n["sameAs"]]], n["bridge"])
    if n.get("state") == "residue":
        sol = residues.get((n.get("residue") or {}).get("claimId") or "")
        proj = projection_of(n)
        return assemble.assemble([sol], proj) if sol and proj else None
    parts = [residues.get(u) for u in n.get("uses") or []] + [solution(k["node"], nodes, residues) for k in kids]
    if not parts or any(p is None for p in parts) or not n.get("main"):
        return None
    return assemble.assemble(parts, n["main"])
