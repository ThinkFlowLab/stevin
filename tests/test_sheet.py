"""The capable model's cheat sheet for a cheaper prover (agents/sheet.py, R-196)."""

import asyncio
import json

from agents import sheet
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.search import fresh_context

INDEX = {"extremePoints_convexHull_subset": {"statement": "theorem extremePoints_convexHull_subset {A : Set E} : "
                                                           "Set.extremePoints 𝕜 ((convexHull 𝕜) A) ⊆ A"},
         "Real.sq_sqrt": {"statement": "theorem Real.sq_sqrt {x : ℝ} (h : 0 ≤ x) : √x ^ 2 = x"}}
get = INDEX.get
near = lambda name: [{"name": "extremePoints_convexHull_subset"}] if "extreme" in name.lower() else []
ST = {"theorem": "claim_g_s3", "lean": "theorem claim_g_s3 : True := by\n  sorry"}


def reply(**kw):
    return json.dumps({"declarations": [{"name": "extremePoints_convexHull_subset", "use": "the hull's extreme points are vertices"},
                                        {"name": "extremePoints_convexHull_eq", "use": "invented"},
                                        {"name": "claim_g_tk_phi_sq", "use": "φ² = φ + 1"}],
                       "tactics": ["norm_num [Real.sq_sqrt]"], "sketch": "intro x hx; apply extremePoints_convexHull_subset",
                       "pitfalls": ["Set.extremePoints takes the field first"], **kw})


def test_names_are_checked_against_the_pinned_mathlib_and_the_statements_are_the_index_s():
    llm = FakeLLM([{"tag": "planner.sheet", "match": "", "reply": reply()}], Ledger())
    got = asyncio.run(sheet.write(llm, ST, get=get, near=near, own={"claim_g_tk_phi_sq": "φ ^ 2 = φ + 1"},
                                  attempt={"file": "theorem claim_g_s3 : True := by\n  simp", "message": "simp made no progress"}))
    assert got["kept"] == ["extremePoints_convexHull_subset", "claim_g_tk_phi_sq"]
    assert got["dropped"] == [{"name": "extremePoints_convexHull_eq", "near": ["extremePoints_convexHull_subset"]}]
    text = got["text"]
    assert "Set.extremePoints 𝕜 ((convexHull 𝕜) A) ⊆ A" in text and "`claim_g_tk_phi_sq` (the page or the toolkit)" in text
    assert "Not in Mathlib, dropped: extremePoints_convexHull_eq (nearest: extremePoints_convexHull_subset)" in text
    assert "simp made no progress" in llm.calls[0]["last"], "after a failure the sheet is told the last attempt"
    assert len(llm.calls) == 1 and llm.calls[0]["tools"] == [], "one call, no tool loop"
    assert "must be self-contained" in llm.prompts[0] and "16000 characters" in llm.prompts[0]


def test_the_sheet_is_never_cut_and_survives_a_restart_in_the_prover_s_context():
    # a limit per item cuts a sketch mid-line: no limit at all, the prover reads it whole
    s = sheet.parse(reply(sketch="step one; " * 300, lemmas="theorem claim_g_s3_h : True := trivial", pitfalls=["mind the coercion " * 20]))
    kept, dropped = sheet.check(s, get=get, near=near)
    text = sheet.render(s, kept, dropped)
    assert s["sketch"] in text and ("mind the coercion " * 20).strip() in text and "theorem claim_g_s3_h" in text, "nothing cut on its own"
    huge = sheet.render({**s, "sketch": "word " * 5000}, kept, dropped)      # the prover reads the sheet whole
    assert ("word " * 5000).strip() in huge and "left out" not in huge and huge.startswith(sheet.HEAD)
    ctx = fresh_context(ST, {}, "theorem claim_g_s3 : True := by\n  simp", "error", sheet=text)
    assert text in ctx[1]["content"]


def test_no_sheet_when_the_prover_runs_on_the_planner_s_model():
    from agents import driver

    class M:
        def __init__(self, model):
            self.model = model
    ctx = {"kernel": object(), "log": lambda *a: None}
    assert asyncio.run(driver.sheet_for(ctx, M("anthropic/opus"), M("anthropic/opus"), ST)) == {}


def test_the_steps_own_notions_and_the_toolkit_are_kept_with_or_without_page():
    """`Page.claim_rotation_group_answer_D0` and the toolkit's entries named with `Page.` are not dropped as "not in
    Mathlib"."""
    lean = ("import Mathlib\n\nnamespace Page\n\n-- the statement\nnoncomputable def c_D0 (φ : ℝ) : Set ℝ := {φ}\n\n"
            "theorem c_s1 (φ : ℝ) : φ ∈ c_D0 φ := by\n  sorry\n\nend Page\n")
    own = {**sheet.own_names(lean), "c_tk_phi_sq": "(φ : ℝ) : φ ^ 2 = φ + 1"}
    got = {"declarations": [{"name": "Page.c_D0", "use": "the set"}, {"name": "c_D0", "use": ""},
                            {"name": "Page.c_tk_phi_sq", "use": ""}, {"name": "Page.nothing", "use": ""}]}
    kept, dropped = sheet.check(got, get=lambda n: None, near=lambda n: [], own=own)
    assert [d["name"] for d in kept] == ["Page.c_D0", "c_D0", "Page.c_tk_phi_sq"] and [d["name"] for d in dropped] == ["Page.nothing"]
    assert kept[0]["statement"].startswith("noncomputable def c_D0")


def test_a_sheet_is_compiled_sent_back_once_and_its_lemmas_left_out_when_they_still_fail():
    """The check reports a declaration the sheet names but Mathlib lacks (`Basis.ext`) as "not in the pinned Mathlib",
    and a helper lemma that still does not compile after one round is left out of the sheet."""
    import asyncio
    import json
    from agents.ledger import Ledger
    from agents.llm import FakeLLM
    st = {"theorem": "c_s1", "lean": "import Mathlib\n\nnamespace Page\n\ntheorem c_s1 : (1 : ℕ) + 1 = 2 := by\n  sorry\n\nend Page\n"}
    bad = json.dumps({"sketch": "norm_num", "declarations": [{"name": "Basis.ext"}], "lemmas": "theorem aux : (2 : ℕ) = 3 := by\n  rfl"})
    good = json.dumps({"sketch": "norm_num", "lemmas": "theorem c_s1_two : (1 : ℕ) + 1 = 2 := by\n  norm_num"})

    class K:
        def __init__(self):
            self.files = []

        async def compile(self, source, names=None, **kw):
            self.files.append(source)
            if "(2 : ℕ) = 3" in source:
                line = next(i + 1 for i, l in enumerate(source.splitlines()) if "(2 : ℕ) = 3" in l)
                return {"messages": [{"severity": "error", "line": line + 1, "text": "The rfl tactic failed"}]}
            return {"messages": [{"severity": "warning", "line": 1, "text": "declaration uses 'sorry'"}]}
    llm = FakeLLM([{"tag": "planner.sheet", "match": "Code checked your sheet", "reply": good},
                   {"tag": "planner.sheet", "match": "", "reply": bad}], Ledger())
    got = asyncio.run(sheet.write(llm, st, get=lambda n: None, near=lambda n: [{"name": "Basis.ext_elem"}], kernel=K()))
    assert "c_s1_two" in got["text"] and "aux" not in got["text"]
    problems = asyncio.run(sheet.compile_check(K(), st, sheet.accept(bad, st, get=lambda n: None, near=lambda n: [])))
    assert any("not in the pinned Mathlib" in p for p in problems)
    assert not any("rename" in p for p in problems), "a helper's name is the planner's to choose (R-252)"
    assert any("do not compile: line 2 of `lemmas`: The rfl tactic failed" in p for p in problems), problems
    stubborn = FakeLLM([{"tag": "planner.sheet", "match": "", "reply": bad}], Ledger())
    got = asyncio.run(sheet.write(stubborn, st, get=lambda n: None, near=lambda n: [], kernel=K()))
    assert "(2 : ℕ) = 3" not in got["text"] and "did not compile and were left out" in got["text"]


def test_a_name_the_index_lacks_but_lean_knows_is_kept_with_leans_statement():
    """`not_forall` (Lean's core) is not dropped from a sheet as "not in Mathlib"."""
    import asyncio
    import json

    class K:
        async def compile(self, source, names=None, **kw):
            out = []
            for i, l in enumerate(source.splitlines(), 1):
                if l == "#check @not_forall":
                    out.append({"severity": "information", "line": i, "text": "@not_forall : ∀ {α : Sort u_1} {p : α → Prop}, (¬∀ (x : α), p x) ↔ ∃ x, ¬p x"})
                elif l.startswith("#check"):
                    out.append({"severity": "error", "line": i, "text": "unknown identifier"})
            return {"messages": out}
    st = {"theorem": "c_s1", "lean": "theorem c_s1 : True := by\n  sorry\n"}
    got = sheet.accept(json.dumps({"sketch": "push_neg", "declarations": [{"name": "not_forall"}, {"name": "no_such"}]}), st,
                       get=lambda n: None, near=lambda n: [])
    got = asyncio.run(sheet.rescue(K(), got, st, get=lambda n: None, near=lambda n: []))
    assert got["kept"] == ["not_forall"] and [d["name"] for d in got["dropped"]] == ["no_such"]
    assert "(¬∀ (x : α), p x) ↔ ∃ x, ¬p x" in got["text"]


def test_the_sheet_s_writer_is_told_whether_the_prover_is_given_the_attempt_again():
    att = {"file": "theorem claim_g_s3 : True := by\n  simp", "message": "simp made no progress"}
    plain = sheet.request(ST, attempt=att)[1]["content"]
    again = sheet.request(ST, attempt=att, given_again=True)[1]["content"]
    assert "The prover's last attempt, which failed:\n```lean" in plain and "given this file" not in plain
    assert ("The prover's last attempt, which failed (the prover is given this file and the compiler's message again):\n"
            "```lean") in again


def test_a_row_s_sheet_reads_the_attempt_the_earlier_search_note_shows_and_never_the_negation_s():
    """A row's search stopped on its statement; then its negation's search (same claim, no node) and a hidden step's
    search kept files. The row's sheet is told the row's own attempt, flagged as given again, since the earlier-search
    note shows that same file; a hidden step's is not flagged."""
    from agents import driver

    class Bus:
        def __init__(self, evs):
            self.evs = evs

        async def events(self):
            return self.evs

        async def event(self, i):
            return next((e for e in self.evs if e.get("id") == i), None)
    row = "import Mathlib\n\nnamespace Page\n\n-- the statement\ntheorem c_t : True := by\n  simp\n\nend Page\n"
    evs = [{"type": "output", "id": "o-row", "text": row},
           {"type": "search", "claimId": "c", "statementId": "st", "status": "stopped", "turn": 40, "note": "no proof",
            "file": "o-row", "lastMessage": "simp made no progress"},
           {"type": "output", "id": "o-neg", "text": "theorem c_t_neg : ¬ True := by\n  simp"},
           {"type": "search", "claimId": "c", "statementId": "st-neg", "status": "stopped", "file": "o-neg", "lastMessage": "x"},
           {"type": "output", "id": "o-node", "text": "theorem c_t_s1 : True := by\n  simp"},
           {"type": "search", "claimId": "c", "statementId": "st-n1", "node": "n1", "status": "stopped", "file": "o-node", "lastMessage": "y"}]
    bus = Bus(evs)
    assert asyncio.run(driver.last_attempt(bus, "c"))["fileId"] == "o-neg", "by claim and node alone, the negation's"
    att = asyncio.run(driver.last_attempt(bus, "c", statement_id="st"))
    assert att["fileId"] == "o-row" and att["file"] == row
    note, shown = asyncio.run(driver.earlier_search(bus, {"id": "c", "short": "c"}, {"id": "st"}))
    assert note and shown == "o-row" and driver.given_again(note, shown, att)
    assert not driver.given_again("", None, att) and not driver.given_again(note, shown, {**att, "fileId": "o-neg"})
    node = asyncio.run(driver.last_attempt(bus, "c", "n1"))
    assert node["fileId"] == "o-node"
    assert "(the prover is given this file" not in sheet.request(ST, attempt=node)[1]["content"]


def test_a_reply_in_words_reaches_the_planner_the_sheet_the_toolkit_and_the_next_search_as_words(monkeypatch):
    """A hidden step's prover that finds the step false says so in words; its reply is kept as an output, and is shown
    to every later call as a reply, never as a Lean file with a compiler's message."""
    from agents import driver, planner, portable, search, toolkit
    from agents import page_lean as pl
    from tests.test_races import small_tree
    prose = "The step is false as stated: at x = 0 the conclusion fails."

    class Bus:
        def __init__(self, evs):
            self.evs = evs

        async def events(self):
            return self.evs

        async def event(self, i):
            return next((e for e in self.evs if e.get("id") == i), None)

        async def state(self):
            return {"claims": [{"id": "c", "ref": "c1"}], "definitions": []}

        async def append(self, ev):
            self.evs.append(ev)
            return ev
    out = {"type": "output", "id": "o-1", "kind": "prover", "text": prose, "tool": f"prover turn 1{search.DECLINED}"}
    stop = {"type": "search", "claimId": "c", "statementId": "st-n", "node": "n", "status": "stopped", "file": "o-1",
            "lastMessage": "declined: " + prose, "declined": prose}
    bus = Bus([out, stop])
    att = asyncio.run(driver.last_attempt(bus, "c", "n"))
    assert att["declined"] is True and att["file"] == prose
    assert search.is_decline(out) and not search.is_decline({**out, "tool": "prover turn 1"})

    def words_only(text: str, head: str):
        assert head + "\n" + prose in text, text
        assert "```lean\n" + prose not in text and "The compiler's last message: declined" not in text
    words_only(sheet.request(ST, attempt=att)[1]["content"],
               "The prover's last attempt ended with a reply in words, with no Lean file (a hidden step's prover is told "
               "to reply so when it finds the step false as stated):")
    assert sheet.request(ST, attempt=att, given_again=True)[1]["content"].endswith(prose + " The prover is given this reply again.")
    words_only(toolkit.request(ST, [], attempt=att)[1]["content"],
               "A search failed; its prover's last reply was in words, with no Lean file:")
    words_only(driver.last_reply(out), "The prover's last reply was in words, with no Lean file:")
    note = driver.earlier_search_note([stop], {"o-1": prose}, {"o-1"})
    words_only(note, "Its last reply was in words, with no Lean file:")
    assert "Its last compiler message" not in note

    # the planner of the hidden step
    node = {"node": "n", "level": 1, "theorem": "c_s1", "lean": pl.page_file([], "theorem c_s1 : True := by\n  sorry"),
            "state": "searching"}
    got = {}

    async def plan(llm, kernel, st, *, context, **kw):
        got["context"] = context
        return {"failed": "no plan", "cls": "model"}
    monkeypatch.setattr(planner, "plan", plan)
    monkeypatch.setattr(portable, "usable", lambda ctx, claims: asyncio.sleep(0, claims))
    ctx = {"bus": bus, "log": lambda *a: None, "llm_for": lambda role: None, "kernel": None, "ledger": None,
           "budgets": {"formal": {"max_concurrent": 2}}}
    cbs = driver.tree_callbacks(ctx, {"id": "c", "ref": "c1"}, {"id": "st", "theorem": "c", "lean": "L"}, None)
    t = small_tree(bus, [node])
    t.conditions = []
    asyncio.run(cbs["plan"](t, node))
    words_only(got["context"], "The prover replied in words, with no Lean file, as it is told to when it finds the step "
                               "false as stated:")
