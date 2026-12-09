"""The tutor's intake and pace (R-145, R-146): the learning plan recorded on the syllabus row and changed by events of
its own, told to every agent on the page; at pace "step" one step a reply, held in code; once it teaches, the tutor's
next step and at most two alternatives."""

import asyncio
import json

from agents import chair
from agents.exercise import compare_prompt
from agents.ledger import Ledger
from agents.llm import FakeLLM
from agents.prompts import GENIUS_HINT
from server import tutor
from server.store import fold, validate
from test_tutor_results import Bus, call, page, tools

PLAN = {"goal": "solve the exercises of the attached sheet", "out": ["the construction of Lebesgue measure"],
        "prerequisites": [{"name": "limits of sequences", "state": "rusty"}, {"name": "open sets in $\\mathbb R$", "state": "solid"}],
        "pace": "step", "proofs": "sketch", "exercises": "section"}
SECTIONS = ["Refresher: limits of sequences", "σ-algebras", "Measures"]


def turn(bus, replies, budget=None):
    llm = FakeLLM([*replies, {"tag": "chair", "match": "", "reply": "Done.\n```actions\n" + json.dumps(
        [{"propose": "task", "text": t} for t in ("Go on: measures", "Slower: another example", "An exercise on this",
                                                   "Teach section 3", "Skip to section 3")]) + "\n```"}], Ledger())
    asyncio.run(chair.turn(bus, llm, [bus.log[-1]], log=lambda *a: None, budget=budget or {"task_writes": 6}))
    return fold(bus.log)


def with_syllabus(plan=None):
    bus = Bus()
    turn(bus, [call("page.syllabus", sections=SECTIONS, **({"plan": plan} if plan else {}))])
    bus._put({"type": "say", "id": "sy-2", "author": "w", "text": "go on", "source": "keyboard"})
    return bus


def rows(st, kind):
    return [c for c in st["claims"] if c.get("kind") == kind]


# ---- the record ----

def test_a_plan_is_checked_and_its_left_out_fields_keep_the_defaults():
    got, why = tutor.clean_plan({"goal": "read §3", "pace": "section"})
    assert why is None and got == {**tutor.DEFAULT_PLAN, "goal": "read §3", "pace": "section"}
    assert "pace" in tutor.clean_plan({"pace": "fast"})[1]
    assert "prerequisites" in tutor.clean_plan({"prerequisites": [{"name": "x", "state": "shaky"}]})[1]
    assert "goal" in tutor.clean_plan({"goal": "x" * (tutor.PLAN_LINE + 1)})[1]       # refused, never cut
    ok = {"type": "plan", "id": "pl", "claimId": "c-y", "author": "chair", "plan": tutor.clean_plan(PLAN)[0]}
    assert validate(ok) is None
    assert validate({**ok, "plan": {"pace": "step"}}) is not None                       # recorded whole
    assert validate({k: v for k, v in ok.items() if k != "claimId"}) is not None


def test_the_syllabus_carries_the_plan():
    bus = with_syllabus(PLAN)
    st = fold(bus.log)
    y = rows(st, "syllabus")[0]
    assert y["sections"] == SECTIONS and y["plan"] == PLAN
    assert tutor.plan_of(st) == PLAN
    assert "the learning plan: The learner's goal: solve the exercises" in chair.rows_block(st)


def test_a_change_of_plan_is_an_event_of_its_own_and_the_newest_is_in_force():
    bus = with_syllabus(PLAN)
    st = turn(bus, [call("page.plan", plan={"pace": "section", "proofs": "full"})])
    plans = bus.of("plan")
    assert len(plans) == 2 and plans[0]["plan"]["pace"] == "step"                     # the older stays in the log
    assert tutor.plan_of(st) == {**PLAN, "pace": "section", "proofs": "full"}


def test_a_page_without_a_plan_folds_to_the_defaults():
    bus = with_syllabus()
    st = fold(bus.log)
    assert "plan" not in rows(st, "syllabus")[0] and tutor.plan_of(st) == tutor.DEFAULT_PLAN
    assert tutor.plan_of(fold(page())) == tutor.DEFAULT_PLAN



GUESSED = {"goal": "use the CRT to solve simultaneous congruences", "out": ["rings", "ideals"],
           "prerequisites": [{"name": "divisibility", "state": "solid"}, {"name": "gcd", "state": "solid"},
                             {"name": "modular arithmetic", "state": "solid"}], "pace": "step"}


def intake(*answers):
    """A tutor page with the learner's answers after its subject, then the tutor's page.syllabus with a plan it guessed."""
    evs = [e for e in page() if e["id"] != "sy-1"]
    evs += [{"type": "say", "id": f"sy-{i}", "author": "w", "text": t, "source": "keyboard"} for i, t in enumerate(answers, 1)]
    bus = Bus(evs)
    st = turn(bus, [call("page.syllabus", sections=SECTIONS, plan=GUESSED)])
    return bus, st


def test_just_start_before_any_answer_records_the_default_plan():
    for said in ("Just start", "just start."):
        bus, st = intake(said)
        assert [p["plan"] for p in bus.of("plan")] == [tutor.DEFAULT_PLAN]
        assert tutor.plan_of(st) == tutor.DEFAULT_PLAN and rows(st, "syllabus")[0]["plan"]["goal"] is None
        told = tutor.plan_lines(tutor.plan_of(st))
        assert "The learner stated no goal." in told and "Solid already" not in told and "divisibility" not in told


def test_the_tutor_is_told_the_defaults_were_recorded():
    bus = Bus([e for e in page() if e["id"] != "sy-1"] + [{"type": "say", "id": "sy-1", "author": "w", "text": "Just start"}])
    got = asyncio.run(tools(bus)["page.syllabus"].handler({"sections": SECTIONS, "plan": GUESSED}))
    assert "tapped Just start without answering: the default plan is recorded" in got


def test_just_start_after_an_answer_keeps_the_plan_given():
    bus, st = intake("Some prerequisites are rusty", "Just start")
    assert tutor.plan_of(st) == tutor.clean_plan(GUESSED)[0]


def test_a_full_intake_keeps_the_plan_given():
    bus, st = intake("Solve simultaneous congruences", "All solid", "Defaults", "Go")
    assert tutor.plan_of(st) == tutor.clean_plan(GUESSED)[0]

# ---- the pace ----

def lesson():
    return [call("page.write", kind="definition", text="A $\\sigma$-algebra on $X$ is …", defines="sigma-algebra", section=2),
            call("page.write", kind="example", text="The power set of $X$.", section=2),
            call("page.write", kind="example", text="Not one: the finite subsets of $\\mathbb N$.", section=2),
            call("page.write", kind="definition", text="A measure on $(X, \\mathcal A)$ is …", defines="measure", section=3),
            call("page.write", kind="definition", text="A null set is …", defines="null set", section=3),
            call("page.write", kind="exercise", text="Show that $\\{\\emptyset, X\\}$ is a $\\sigma$-algebra.", section=2, level="easy"),
            call("page.write", kind="exercise", text="Show that a countable union …", section=2, level="medium")]


def test_a_tutor_reply_writes_one_definition():
    st = turn(with_syllabus(PLAN), lesson())
    assert [c["defines"] for c in rows(st, "definition")] == ["sigma-algebra"]
    assert len(rows(st, "example")) == 2 and len(rows(st, "exercise")) == 1


def test_the_refusal_says_to_stop_and_end_with_the_next_step():
    bus = with_syllabus(PLAN)
    tools = {t.name: t for t in chair.task_tools(bus, chair.Task(), "ch-x", chair.Ticker(bus, []), tutoring=True,
                                                 step_limits=chair.STEP_LIMITS)}
    w = tools["page.write"].handler
    assert not asyncio.run(w({"kind": "definition", "text": "A $\\sigma$-algebra …", "defines": "sigma-algebra", "section": 2})).startswith("refused")
    out = asyncio.run(w({"kind": "definition", "text": "A measure …", "defines": "measure", "section": 3}))
    assert out.startswith("refused: one step per reply") and "check question" in out and "first proposal" in out


def test_a_section_at_a_time_writes_a_sections_rows():
    st = turn(with_syllabus({**PLAN, "pace": "section"}), lesson(), budget={"task_writes": 6, "section_task_writes": 20})
    assert len(rows(st, "definition")) == 3 and len(rows(st, "exercise")) == 2


def test_once_it_teaches_a_reply_offers_its_next_step_and_two_alternatives():
    bus = with_syllabus(PLAN)
    turn(bus, [])
    reply = [e for e in bus.log if e["type"] == "chair"][-1]
    assert [p["text"] for p in reply["proposals"] if p["kind"] == "task"] == ["Go on: measures", "Slower: another example",
                                                                               "An exercise on this"]


def test_the_intake_keeps_its_choices():
    bus = Bus()
    turn(bus, [])
    reply = [e for e in bus.log if e["type"] == "chair"][-1]
    assert len([p for p in reply["proposals"] if p["kind"] == "task"]) == 5


# ---- what every agent is told ----

def test_every_tutor_prompt_carries_the_plan():
    bus = with_syllabus(PLAN)
    claims = fold(bus.log)["claims"]
    lines = tutor.plan_context(claims)
    assert "solve the exercises of the attached sheet" in lines and "Rusty or new to them: limits of sequences" in lines
    assert "Taught so far: nothing yet" in lines and "proof sketches" in lines
    assert lines in compare_prompt("E", "A", {"lean": "L"}, None, lines)
    assert lines in GENIUS_HINT.format(plan=lines, exercise="E", answer="A", hints="H", gaps="G")
    assert "The learner stated no goal." in compare_prompt("E", "A", {"lean": "L"}, {"solution": "S"})     # defaults


def test_the_skill_asks_the_intake_and_leads_the_pace():
    sk = {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in chair.skill().items()}
    assert "Just start" in sk["scope"] and "Refresher:" in sk["scope"] and "page.plan" in sk["scope"]
    assert "check question" in sk["register"] and "FIRST" in sk["register"]
