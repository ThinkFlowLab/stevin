"""The sections taught (R-146): a teaching row of the tutor's names its syllabus section, and a section is taught once
such a row is on the page or a reply answered a tap on its Teach me this; what every agent is told and the learning
report follow."""

import asyncio

from agents import chair
from server import report_tex, tutor
from server.store import fold
from test_tutor_plan import PLAN, SECTIONS, rows, turn, with_syllabus
from test_tutor_results import Bus, call


def go_on(bus, text):
    """The learner's tap on the tutor's next step: a message, with no tap on a section of the syllabus."""
    bus._put({"type": "say", "id": f"sy-{len(bus.log)}", "author": "w", "text": text, "source": "keyboard"})


def led_lesson():
    """A lesson the tutor leads: the learner only follows its "Go on" proposals and never taps a section."""
    bus = with_syllabus(PLAN)
    turn(bus, [call("page.write", kind="definition", text="A sequence converges to $L$ if …", defines="limit", section=1)])
    go_on(bus, "Go on: σ-algebras")
    turn(bus, [call("page.write", kind="definition", text="A $\\sigma$-algebra on $X$ is …", defines="sigma-algebra", section=2),
               call("page.write", kind="example", text="The power set of $X$.", section=2)])
    go_on(bus, "Go on: measures")
    return bus


def test_the_sections_the_tutor_led_through_are_taught():
    bus = led_lesson()
    st = fold(bus.log)
    assert not any(e.get("syllabus") for e in bus.of("say"))               # no section was ever tapped
    y = rows(st, "syllabus")[0]
    assert y["taught"] == [0, 1] and "3 sections, 2 taught" in y["smallPrint"]
    assert [c["section"] for c in rows(st, "definition")] == [1, 2] and rows(st, "example")[0]["section"] == 2
    assert f"Taught so far: {SECTIONS[0]}; {SECTIONS[1]}." in tutor.plan_context(st["claims"])


def test_the_learning_report_counts_them():
    p = report_tex.Page("t", "1", led_lesson().log)
    tex = report_tex.syllabus_tex(p, "y1")
    assert "2 of 3 sections taught" in tex and tex.count(r"\checkmark") == 2
    assert "of which 2 were taught" in report_tex.default_prose_learning(p, {})["abstract"]


def tools(bus, task=None):
    return {t.name: t for t in chair.task_tools(bus, task or chair.Task(), "ch-x", chair.Ticker(bus, []), tutoring=True)}


def test_a_teaching_row_without_its_section_is_refused_once_the_syllabus_exists():
    w = tools(with_syllabus(PLAN))["page.write"].handler
    out = asyncio.run(w({"kind": "definition", "text": "A measure …", "defines": "measure"}))
    assert out.startswith("refused: name the section of the syllabus (y1)") and "1 to 3" in out and '"none"' in out
    assert asyncio.run(w({"kind": "example", "text": "Counting measure.", "section": 4})).startswith("refused: name the section")
    assert asyncio.run(w({"kind": "note", "text": "Why it matters.", "section": "2"})).endswith("written")


def test_a_row_outside_the_syllabus_counts_towards_nothing():
    bus = with_syllabus(PLAN)
    out = asyncio.run(tools(bus)["page.write"].handler({"kind": "note", "text": "An aside on history.", "section": "none"}))
    assert out.endswith("written")
    st = fold(bus.log)
    assert "section" not in rows(st, "note")[0] and rows(st, "syllabus")[0]["taught"] == []


def test_before_the_syllabus_no_section_is_asked():
    bus = Bus()
    out = asyncio.run(tools(bus)["page.write"].handler({"kind": "definition", "text": "A metric …", "defines": "metric"}))
    assert not out.startswith("refused") and "section" not in rows(fold(bus.log), "definition")[0]


def test_a_question_and_an_exercise_teach_nothing():
    bus = with_syllabus(PLAN)
    w = tools(bus)["page.write"].handler
    assert asyncio.run(w({"kind": "question", "text": "What is a null set?"})).startswith("q")
    assert asyncio.run(w({"kind": "exercise", "text": "Show …", "section": 3, "level": "easy"})).startswith("w1 written")
    assert rows(fold(bus.log), "syllabus")[0]["taught"] == []


def test_a_forgotten_row_no_longer_counts():
    bus = led_lesson()
    st = fold(bus.log)
    first = rows(st, "definition")[0]
    bus._put({"type": "forget", "id": "fg-1", "author": "w", "claimId": first["id"]})
    assert rows(fold(bus.log), "syllabus")[0]["taught"] == [1]


def test_a_tap_on_teach_me_this_still_ticks_its_section_and_an_older_page_folds_as_before():
    bus = with_syllabus(PLAN)
    y = rows(fold(bus.log), "syllabus")[0]
    bus._put({"type": "say", "id": "sy-t", "author": "w", "text": "Teach me: Measures", "source": "keyboard",
              "syllabus": {"claimId": y["id"], "section": 2, "ask": "teach"}})
    turn(bus, [])
    assert rows(fold(bus.log), "syllabus")[0]["taught"] == [2]
    old = [{"type": "chair", "id": "r", "sayIds": ["a"]}, {"type": "say", "id": "a", "syllabus": {"claimId": "y", "section": 0, "ask": "teach"}}]
    rows_without = [{"kind": "definition", "proposedBy": "chair"}, {"kind": "example", "proposedBy": "chair"}]
    assert tutor.taught(old, "y", rows_without) == tutor.taught(old, "y") == [0]
    assert tutor.taught([], "y", [{"kind": "definition", "proposedBy": "w", "section": 1}]) == []     # the learner's own row
