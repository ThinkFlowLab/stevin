"""Assumption rows (agents/assumptions.py, server/assumptions.py): binders, signed once, put by code
before the theorem of every claim that uses their variables; set aside per claim; drift against them shown by the kernel.
Fast: a fake kernel that answers the binder probe by the names (h… is a hypothesis) and closes a check when its goal is
among its hypotheses, or is `Continuous F` from `ContDiff ℝ 1 F`."""

import asyncio
import json
import re

from agents import assumptions as A, definitions, formaliser, page_lean as pl
from agents.ledger import Ledger
from agents.llm import FakeLLM
from server import defs as page_defs
from server.marks import mark_of, worked
from server.negation import negation
from server.store import fold, validate

AB = "(a b : ℕ) (ha : 0 < a) (hb : 0 < b)"
P = "(p : ℕ) (hp : Nat.Prime p) (hp5 : 5 < p)"
DIV = "(hN : p ^ 3 ∣ N a p b)"


def run(coro):
    return asyncio.run(coro)


def implied(goal: str, given: list[str]) -> bool:
    g = " ".join(goal.split())
    return g in given or (g.startswith("Continuous ") and "ContDiff ℝ 1 " + g.split(" ", 1)[1] in given)


class Kernel:
    """Reads the probe and the drift checks as Lean would, by the rules above; compiles everything else clean."""

    def __init__(self):
        self.sources = []

    async def compile(self, source, names=None, timeout_s=None, inspect=False, **kw):
        self.sources.append(source)
        msgs = []
        m = re.search(r"find\? `Page\.(\S+)", source)
        if m:
            parts = A._header(source, m.group(1))
            names_ = [b["name"] for b in A.binders_of(parts[1])] if parts else []
            msgs.append({"severity": "information", "line": 99, "col": 0,
                         "text": A.MARKER + " " + "\n".join(f"{n}\t{str(n.startswith('h')).lower()}" for n in names_)})
        lines = source.splitlines()
        copy = next((i for i, l in enumerate(lines, 1) if "_trivial" in l and l.lstrip().startswith("theorem")), None)
        if copy:                                        # the trivial copy fails: the statement says something
            msgs.append({"severity": "error", "line": copy + 2, "col": 0, "text": "Tactic `assumption` failed"})
        for i, line in enumerate(lines, 1):
            d = re.match(r"theorem (jm_drift_\d+) ", line)
            if not d:
                continue
            head = A._header(line, d.group(1))
            given = [b["type"] for b in A.binders_of(head[1]) if b["name"].startswith("jm_h")]
            goal = head[2][1:].split(":= by")[0].strip()
            if not implied(goal, given):
                msgs.append({"severity": "error", "line": i + 1, "col": 0, "text": "aesop: failed to prove the goal"})
        return {"messages": msgs, "axioms": {n: ["propext"] for n in names or []}, "seconds": 0.1}

    async def add_challenge(self, name, lean):
        return 200, {"built": True}


def row(cid, ref, binders, uses=(), signed=True):
    bs = A.binders_of(binders)
    return {"claimId": cid, "ref": ref, "statementId": f"st-{cid}", "binders": binders,
            "vars": [b["name"] for b in bs if not b["name"].startswith("h")],
            "types": {b["name"]: b["type"] for b in bs if not b["name"].startswith("h")},
            "hyps": [{"name": b["name"], "type": b["type"]} for b in bs if b["name"].startswith("h")],
            "uses": list(uses), "signed": signed, "readback": ""}


ROWS = [row("ca1", "a1", AB), row("ca2", "a2", P), row("ca3", "a3", DIV, uses=["a", "b", "p"])]


# ---- the gate, the binders ----

def test_the_gate_takes_binders_only_under_the_names_the_row_fixes():
    assert A.gate(AB, ["a", "b"], {}) is None
    assert "fixed by a1" in A.gate("(a : ℕ) (hp : 0 < a)", [], {"a": "a1"})
    assert "nothing to declare" in A.gate("def a : ℕ := 1", ["a"], {})         # an invented definition, refused
    assert "variable" in A.gate("variable (a : ℕ)", ["a"], {})
    assert "outside every group" in A.gate("(a : ℕ) ha : 0 < a", ["a"], {})
    assert "in parentheses" in A.gate("{a : ℕ}", ["a"], {})
    assert "bind it under that name" in A.gate("(n : ℕ)", ["a"], {})
    assert "bound twice" in A.gate("(a : ℕ) (a : ℤ)", ["a"], {})
    assert A.fixes_of({"fixes": ["$a$", "$b$"]}) == ["a", "b"]


def test_binders_read_by_group_and_name():
    assert [(b["name"], b["type"]) for b in A.binders_of(AB)] == [("a", "ℕ"), ("b", "ℕ"), ("ha", "0 < a"), ("hb", "0 < b")]
    assert A.parse_group("(f : ℕ → (ℕ × ℕ))") == {"bracket": "(", "names": ["f"], "type": "ℕ → (ℕ × ℕ)"}


def test_compile_asks_lean_which_binder_is_a_hypothesis_after_the_earlier_rows():
    k = Kernel()
    got, why = run(A.compile_assumption(k, DIV, ROWS[:2], []))
    assert why is None and got["vars"] == [] and got["hyps"] == [{"name": "hN", "type": "p ^ 3 ∣ N a p b"}]
    assert got["uses"] == ["a", "b", "p"] and got["usesRows"] == ["ca1", "ca2"]
    assert f"set_option autoImplicit false in\ntheorem {A.PROBE_NAME} {AB} {P} {DIV} : True := trivial" in k.sources[0]


# ---- a claim under them: global, reached by variables ----

def test_a_claim_is_under_the_assumptions_its_variables_reach():
    names = lambda rows: [r["ref"] for r in rows]
    assert names(A.under(ROWS, "theorem t : Nat.choose (a * p) (b * p) % p ^ 3 = Nat.choose a b % p ^ 3")) == ["a1", "a2", "a3"]
    assert names(A.under(ROWS, "theorem t : p ∣ Nat.choose p 1")) == ["a2"]            # a3 needs a and b too
    assert names(A.under(ROWS, "theorem t (x : ℝ) : x ^ 2 ≥ 0")) == []
    # a lemma that proves what a3 assumes sets a3 aside; setting a1 aside sets aside a3, which assumes something of a and b
    assert names(A.under(ROWS, "theorem t : p ^ 3 ∣ N a p b", ["ca3"])) == ["a1", "a2"]
    assert names(A.under(ROWS, "theorem t : p ^ 3 ∣ N a p b", ["ca1"])) == ["a2"]


def test_the_binders_go_first_and_a_restated_binder_is_dropped_a_rebound_one_refused():
    text = "theorem t (a b : ℕ) (p : ℕ) (hp : Nat.Prime p) (x : ℝ) : p ∣ a * b + x.toNat := by\n  sorry"
    got, why, dropped = A.put_under(text, "t", ROWS[:2])
    assert why is None
    assert got.startswith(f"theorem t\n    {AB} {P}\n    (x : ℝ) : p ∣")
    assert {d["name"] for d in dropped} == {"a", "b", "p", "hp"}
    got, why, _ = A.put_under("theorem t (p : ℤ) : p ∣ p := by\n  sorry", "t", ROWS[1:2])
    assert got is None and "`p` is fixed by a2 (ℕ)" in why and "set a2 aside" in why
    assert A.own_part(f"theorem t\n    {AB}\n    (x : ℝ) : a = a", "t", ROWS[:1]) == "theorem t\n    (x : ℝ) : a = a"
    assert A.under_line(ROWS[:2]) == "Under a1, a2: "


def test_the_statement_is_assembled_under_them_and_records_them():
    defs = {"table": [], "prose": []}
    pa = {"rows": ROWS, "claims": {"claim_cong": {"selfContained": False, "setAside": []},
                                   "claim_step": {"selfContained": True, "setAside": []}}}
    t1, t2 = definitions.PAGE_DEFS.set(defs), A.PAGE_ASSUMPTIONS.set(pa)
    try:
        got, why = run(formaliser.check_statement(Kernel(), "theorem claim_cong : Nat.choose (a * p) (b * p) % p ^ 3 = Nat.choose a b % p ^ 3 := by\n  sorry",
                                                  {}, "claim_cong", "claim"))
        step, _ = run(formaliser.check_statement(Kernel(), "theorem claim_step (p k : ℕ) (hp : Nat.Prime p) : p ∣ Nat.choose p k := by\n  sorry",
                                                 {}, "claim_step", "claim"))
    finally:
        definitions.PAGE_DEFS.reset(t1)
        A.PAGE_ASSUMPTIONS.reset(t2)
    assert why is None and [a["ref"] for a in got["assumptions"]] == ["a1", "a2", "a3"]
    assert f"theorem claim_cong\n    {AB} {P} {DIV} :" in got["lean"]
    assert got["drift"]["items"] == []                          # it adds nothing to what it is under
    # the negation is of the assembled statement's type, its binders included: true statements stay unrefutable
    assert "theorem claim_cong_neg : ¬ (type_of% @claim_cong)" in negation(got["lean"], "claim_cong")
    # a step states its own: not put under them, and its drift says what it does without
    assert step["assumptions"] == [] and "theorem claim_step (p k : ℕ)" in step["lean"]
    assert step["drift"]["selfContained"] and step["drift"]["rows"] == ["a2"]
    assert [i["what"] for i in step["drift"]["items"]] == ["restates", "leaves out"] and step["drift"]["items"][1]["hyp"] == "5 < p"
    fields = formaliser.page_fields(got, [])
    assert fields["assumptions"] == [{"claimId": "ca1", "statementId": "st-ca1", "ref": "a1"}, {"claimId": "ca2", "statementId": "st-ca2", "ref": "a2"},
                                     {"claimId": "ca3", "statementId": "st-ca3", "ref": "a3"}]
    assert formaliser.under_prefix(got) == "Under a1, a2, a3: "
    assert AB not in formaliser.statement_part(got["lean"], got)


def test_calculus_4_a_claim_that_strengthens_its_assumption_says_so_before_the_signature():
    rows = [row("cd1", "a1", "(F G : ℝ → ℝ) (hF : Continuous F) (hG : Continuous G)")]
    lean = pl.page_file([], "theorem claim_div\n    (F G : ℝ → ℝ) (hF : Continuous F) (hG : Continuous G)\n"
                            "    (h1 : ContDiff ℝ 1 F) (h2 : ContDiff ℝ 1 G) : F = F := by\n  sorry")
    d = run(A.drift(Kernel(), lean, "claim_div", rows, [], under_rows=rows))
    adds = [i for i in d["items"] if i["what"] == "adds"]
    assert [i["hyp"] for i in adds] == ["ContDiff ℝ 1 F", "ContDiff ℝ 1 G"]
    assert adds[0]["stronger"] == ["a1: Continuous F"] and adds[1]["stronger"] == ["a1: Continuous G"]
    line = A.drift_line(d)
    assert "assumes `ContDiff ℝ 1 F` beyond a1 (stronger than a1: Continuous F)" in line


def test_a_step_that_binds_the_page_s_variables_otherwise_is_not_compared():
    rows = [row("ca2", "a2", P)]
    lean = pl.page_file([], "theorem s (p : ℤ) (hp : Prime p) : p ∣ p := by\n  sorry")
    assert run(A.drift(Kernel(), lean, "s", rows, [])) is None


def test_steps_and_helpers_state_their_own_hypotheses():
    assert A.self_contained({"item": "s3", "replyId": "rp"}) and A.self_contained({"helper": "c1"})
    assert not A.self_contained({"proposedBy": "chair", "chairId": "ch"})     # a row the Chair wrote on request
    assert not A.self_contained({"short": "x"})                              # ink


# ---- Formalise on an assumption row ----

class Bus:
    page = "3"

    def __init__(self, state):
        self.events, self._state = [], state

    async def append(self, ev):
        self.events.append(ev)
        return ev

    async def state(self):
        return self._state


def test_formalise_on_an_assumption_row_writes_its_binders_read_back():
    claim = {"id": "ca1", "ref": "a1", "short": "ab-positive", "kind": "assumption", "fixes": ["$a$", "$b$"],
             "prose": "Let $a, b \\in \\mathbb{N}$ with $a, b > 0$.", "strokeIds": ["s"], "place": 0}
    state = {"claims": [claim], "definitions": [], "assumptions": []}
    llm = FakeLLM([{"tag": "formaliser", "match": "", "reply": json.dumps({"binders": "def a : ℕ := 1"}), "once": True},
                   {"tag": "formaliser", "match": "", "reply": json.dumps({"binders": AB, "audit": []})},
                   {"tag": "readback", "match": "", "reply": "Let $a, b \\in \\mathbb{N}$ with $a > 0$ and $b > 0$."}], Ledger())
    ev = run(formaliser.formalise_assumption(Bus(state), llm, Kernel(), claim, state, log=lambda *a: None))
    assert ev["assumption"] and ev["binders"] == AB and ev["attempts"] == 2
    assert ev["vars"] == [{"name": "a", "type": "ℕ"}, {"name": "b", "type": "ℕ"}]
    assert ev["hyps"] == [{"name": "ha", "type": "0 < a"}, {"name": "hb", "type": "0 < b"}]
    assert validate(ev) is None and ev["name"].startswith("A")


# ---- the server: the fold, the gates, outdated, set aside ----

def ev(**kw):
    return {"board": "b", "page": "3", "t0": kw.pop("t0", 0), **kw}


INK = {"type": "stroke", "id": "s", "seq": 0, "points": [[0, 0, 0.5, 0, 0, 0], [5, 5, 0.5, 0, 0, 8]]}


def arow(cid, short, seq, fixes=()):
    return ev(type="claim", id=cid, seq=seq, strokeIds=["s"], short=short, prose="Let …", kind="assumption", fixes=list(fixes))


def astate(cid, sid, binders, seq, version=1):
    bs = A.binders_of(binders)
    return ev(type="statement", id=sid, claimId=cid, seq=seq, name=f"AXV{version}", theorem="", assumption=True, binders=binders,
              vars=[{"name": b["name"], "type": b["type"]} for b in bs if not b["name"].startswith("h")],
              hyps=[{"name": b["name"], "type": b["type"]} for b in bs if b["name"].startswith("h")], uses=[],
              lean=pl.page_file([], f"theorem x {binders} : True := trivial"), readback="…", version=version)


def sig(cid, sid, seq):
    return ev(type="signature", id=f"sg-{sid}", claimId=cid, statementId=sid, signer="w", seq=seq)


def test_the_fold_lists_the_page_s_assumptions_and_its_small_print_says_what_it_fixes():
    evs = [INK, arow("ca1", "ab", 1, ["$a$", "$b$"]), astate("ca1", "st1", AB, 2)]
    s = fold(evs)
    assert s["assumptions"][0]["latest"]["statementId"] == "st1" and s["assumptions"][0]["signed"] is None
    c = s["claims"][0]
    assert c["ref"] == "a1" and c["marks"] == ["open"] and c["smallPrint"] == "assumption · fixes a, b · awaits signature"
    s = fold(evs + [sig("ca1", "st1", 3)])
    assert s["claims"][0]["smallPrint"].startswith("assumption · fixes a, b · signed")
    assert s["claims"][0]["record"]["assumption"]["signed"]["binders"] == AB
    assert worked(c, "formalise") and worked(c, "reformalise") and not worked(c, "prove") and not worked(c, "attack")


def test_one_variable_one_signed_assumption():
    # "continuous" and then "continuously differentiable" on the same F and G
    evs = [INK, arow("ca1", "cont", 1), astate("ca1", "st1", "(F G : ℝ → ℝ) (hF : Continuous F)", 2), sig("ca1", "st1", 3),
           arow("ca2", "c1", 4), astate("ca2", "st2", "(F G : ℝ → ℝ) (hF : ContDiff ℝ 1 F)", 5)]
    s = fold(evs)
    sts = {e["id"]: e for e in evs if e["type"] == "statement"}
    why = page_defs.sign_refusal(s, sig("ca2", "st2", 6), sts)
    assert why and "a1 fixes F, G already" in why and "Re-formalize a1" in why


def claim_under(seq, sid_a="st1"):
    return [ev(type="claim", id="cc", seq=seq, strokeIds=["s"], short="cong", prose="Prove that …", kind="claim"),
            ev(type="statement", id="stc", claimId="cc", seq=seq + 1, name="CCongV1", theorem="claim_cong", readback="Under a1: …",
               lean=pl.page_file([], f"theorem claim_cong\n    {AB} : a = a := by\n  sorry"),
               assumptions=[{"claimId": "ca1", "statementId": sid_a, "ref": "a1"}])]


def test_a_statement_is_signed_only_under_its_assumptions_as_signed():
    evs = [INK, arow("ca1", "ab", 1), astate("ca1", "st1", AB, 2), *claim_under(3)]
    sts = {e["id"]: e for e in evs if e["type"] == "statement"}
    assert page_defs.sign_refusal(fold(evs), sig("cc", "stc", 9), sts) == "waits for the signature of a1"
    evs.append(sig("ca1", "st1", 5))
    assert page_defs.sign_refusal(fold(evs), sig("cc", "stc", 9), sts) is None
    assert validate(evs[4]) is None
    assert validate({**evs[4], "assumptions": [{"claimId": "ca1"}]})


def test_a_proved_claim_is_outdated_once_its_assumption_is_signed_anew():
    cert = ev(type="certificate", id="ce1", claimId="cc", statementId="stc", accepted=True, solution="…", seq=7, author="kernel",
              steps=[{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")],
              axioms=["propext"], env={"toolchain": "v4.34.1", "mathlib": "x"})
    evs = [INK, arow("ca1", "ab", 1), astate("ca1", "st1", AB, 2), sig("ca1", "st1", 3), *claim_under(4), sig("cc", "stc", 6), cert,
           ev(type="breakdown", id="bd1", claimId="cc", certificateId="ce1", text="…", seq=8)]
    c = next(c for c in fold(evs)["claims"] if c["id"] == "cc")
    assert c["marks"] == ["proved"] and "outdated" not in c
    evs += [astate("ca1", "st2", "(a b : ℕ) (ha : 1 < a) (hb : 0 < b)", 9, version=2), sig("ca1", "st2", 10)]
    s = fold(evs)
    c = next(c for c in s["claims"] if c["id"] == "cc")
    assert c["marks"] == ["open"] and c["outdated"]["certificateId"] == "ce1"
    assert c["smallPrint"] == "proved under a1, signed anew since · Bring up to date"
    sts = {e["id"]: e for e in evs if e["type"] == "statement"}
    assert "under a1 as it no longer stands" in page_defs.sign_refusal(s, sig("cc", "stc", 11), sts)


def test_a_conditional_proof_of_a_row_outdated_since_is_not_put_together_by_itself():
    # the fold's `outdated`, as the driver reads it: ready before the assumption was signed anew, not after
    from agents import driver
    cert = ev(type="certificate", id="ce1", claimId="cc", statementId="stc", accepted=True, solution="…", seq=8, author="kernel",
              steps=[{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_nanoda", "replay_kernel", "replay_leanchecker")],
              axioms=["propext"], env={"toolchain": "v4.34.1", "mathlib": "x"})
    evs = [INK, arow("ca1", "ab", 1), astate("ca1", "st1", AB, 2), sig("ca1", "st1", 3), *claim_under(4), sig("cc", "stc", 6),
           ev(type="search", id="se1", claimId="cc", statementId="stc", status="conditional", assumes=[], seq=7), cert,
           ev(type="breakdown", id="bd1", claimId="cc", certificateId="ce1", text="…", seq=9),
           astate("ca1", "st2", "(a b : ℕ) (ha : 1 < a) (hb : 0 < b)", 10, version=2), sig("ca1", "st2", 11)]
    claims = fold(evs)["claims"]
    c = next(c for c in claims if c["id"] == "cc")
    assert c["outdated"] and c["record"]["conditional"]["statementId"] == "stc"
    assert not driver.conditional_ready(c, claims)
    assert driver.conditional_ready({k: v for k, v in c.items() if k != "outdated"}, claims), "only the outdated keeps it back"


def test_setting_an_assumption_aside_is_the_mathematician_s_tap_on_one_claim():
    evs = [INK, arow("ca1", "ab", 1), astate("ca1", "st1", AB, 2), *claim_under(3),
           ev(type="scope", id="sc1", claimId="cc", assumptionId="ca1", out=True, seq=6)]
    s = fold(evs)
    assert next(c for c in s["claims"] if c["id"] == "cc")["setAside"] == ["ca1"]
    s = fold(evs + [ev(type="scope", id="sc2", claimId="cc", assumptionId="ca1", out=False, seq=7)])
    assert "setAside" not in next(c for c in s["claims"] if c["id"] == "cc")
    assert validate(ev(type="scope", id="x", claimId="cc", assumptionId="ca1")) is not None
    assert validate(ev(type="scope", id="x", claimId="cc", assumptionId="ca1", out=True)) is None


def test_the_assumption_statement_is_validated():
    good = astate("ca1", "st1", AB, 2)
    assert validate(good) is None
    assert validate({**good, "binders": ""})
    assert validate({**good, "vars": [{"name": "a b"}]})
    assert validate({**good, "vars": [], "hyps": []})


def test_the_mark_of_an_assumption_row_never_proves_it():
    d = {"id": "ca1", "kind": "assumption"}
    st = ev(type="statement", id="st1", claimId="ca1", assumption=True, vars=[{"name": "p", "type": "ℕ"}], seq=2)
    by = {"statement": [st], "signature": [ev(type="signature", id="sg", claimId="ca1", statementId="st1", seq=3)]}
    m = mark_of(d, by)
    assert m.marks == ["open"] and m.small_print.startswith("assumption · fixes p · signed")


def test_a_variable_with_a_field_after_it_is_used_and_a_condition_on_the_step_s_own_variables_is_its_own():
    assert A.names_var("p.Prime", "p") and A.names_var("Nat.Prime p", "p") and not A.names_var("Nat.p", "p")
    assert not A.names_var("hp", "p") and A.names_var("(p : ℕ)", "p")
    # a step s3: `k ≤ p - 1` speaks of its own k, so it is no drift; it does without a2's 5 < p
    rows = [row("ca2", "a2", "(p : ℕ) (hp : p.Prime) (hp5 : 5 < p)")]
    lean = pl.page_file([], "theorem s3 (p k : ℕ) (h1 : p.Prime) (h3 : k ≤ p - 1) : p ∣ Nat.choose p k := by\n  sorry")
    d = run(A.drift(Kernel(), lean, "s3", rows, []))
    assert [(i["what"], i["hyp"]) for i in d["items"]] == [("restates", "p.Prime"), ("leaves out", "5 < p")]


def test_the_drift_stays_in_the_small_print_after_the_signature():
    evs = [INK, arow("ca1", "cont", 1), astate("ca1", "st1", "(F G : ℝ → ℝ) (hF : Continuous F)", 2), sig("ca1", "st1", 3),
           ev(type="claim", id="cc", seq=4, strokeIds=["s"], short="div", prose="Prove that …", kind="claim"),
           ev(type="statement", id="stc", claimId="cc", seq=5, name="CDivV1", theorem="claim_div", readback="Under a1: …",
              lean=pl.page_file([], "theorem claim_div\n    (F G : ℝ → ℝ) (hF : Continuous F) (h1 : ContDiff ℝ 1 F) : F = F := by\n  sorry"),
              assumptions=[{"claimId": "ca1", "statementId": "st1", "ref": "a1"}],
              drift={"rows": ["a1"], "items": [{"what": "adds", "hyp": "ContDiff ℝ 1 F", "name": "h1", "stronger": ["a1: Continuous F"]}],
                     "selfContained": False}),
           sig("cc", "stc", 6)]
    c = next(c for c in fold(evs)["claims"] if c["id"] == "cc")
    assert c["smallPrint"].endswith("· assumes `ContDiff ℝ 1 F` beyond a1 (stronger than a1: Continuous F)")
    assert c["record"]["statement"]["drift"]["items"][0]["hyp"] == "ContDiff ℝ 1 F"


def test_an_assumption_row_is_assumed_never_open_where_the_agents_read_the_page():
    from agents.context import index_line, assumed
    a = {"id": "ca1", "ref": "a1", "kind": "assumption", "prose": "Let $p$ be prime.", "marks": ["open"], "record": {}}
    assert assumed(a) == "assumed, not signed" and "[assumed, not signed] (assumption)" in index_line({"id": "x"}, a)
    a["record"] = {"assumption": {"signed": {"statementId": "st"}}}
    assert "[assumed] (assumption)" in index_line({"id": "x"}, a)
    assert assumed({"kind": "claim"}) == "" and "[open] (claim)" in index_line({"id": "x"}, {"id": "c", "ref": "c1", "kind": "claim", "prose": "p", "record": {}})
    from server.report_tex import MARK_WORDS
    assert "assumed" not in MARK_WORDS                      # no mark word, so no swatch in the report
