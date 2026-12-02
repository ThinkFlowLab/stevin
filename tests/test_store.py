import json

import pytest

from server.store import PageStore, fold, validate


def stroke(i, n=3):
    return {"type": "stroke", "id": f"s-{i}", "board": "t", "page": "1", "author": "a", "t0": 1000 + i,
            "pointerId": 1, "pointerType": "pen", "tool": "pen", "colour": "graphite",
            "points": [[10.0 * k, 5.0, 0.5, 0, 0, 16 * k] for k in range(n)]}


def test_stroke_then_erase_folds_and_reloads(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    assert st.seq == 0
    s1 = st.append(stroke(1))
    s2 = st.append(stroke(2))
    s3 = st.append({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "a", "t0": 2000, "strokeIds": ["s-1"]})
    assert (s1, s2, s3) == (1, 2, 3)
    state = st.state()
    assert [s["id"] for s in state["strokes"]] == ["s-2"]
    assert state["seq"] == 3

    again = PageStore(tmp_path, "t", "1")
    assert again.seq == 3
    assert again.state() == state
    assert again.append(stroke(3)) == 4


def test_lasso_logged_not_folded(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    st.append({"type": "lasso", "id": "l-1", "board": "t", "page": "1", "author": "a", "t0": 3000,
               "polygon": [[0, 0], [100, 0], [100, 100]], "strokeIds": ["s-1"]})
    assert [e["type"] for e in st.events] == ["stroke", "lasso"]
    assert [s["id"] for s in st.state()["strokes"]] == ["s-1"]
    assert "l-1" in st.raw()


def test_malformed_trailing_line_is_skipped(tmp_path, caplog):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    with st.path.open("a") as f:
        f.write('{"type":"stroke","id":"s-2","poi')   # crash mid-write
    again = PageStore(tmp_path, "t", "1")
    assert [e["id"] for e in again.events] == ["s-1"]
    assert again.seq == 1
    assert "unreadable" in caplog.text
    again.append(stroke(3))
    lines = [json.loads(l) for l in again.path.read_text().splitlines() if l.startswith('{"type":"stroke","id":"s-3"')]
    assert lines and lines[0]["seq"] == 2


def test_a_power_cut_tail_of_zeros_is_skipped_and_the_next_event_is_read(tmp_path):
    # after a power cut the file's length may reach the disk and its last kilobyte not
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    with st.path.open("ab") as f:
        f.write(b"\x00" * 1065)
    again = PageStore(tmp_path, "t", "1")
    assert [e["id"] for e in again.events] == ["s-1"]
    again.append(stroke(2))
    assert [e["id"] for e in PageStore(tmp_path, "t", "1").events] == ["s-1", "s-2"]


def test_the_export_read_back_skips_a_power_cut_line_as_the_store_does(tmp_path):
    # else the Chair's timeline falls on it: "JSONDecodeError: Expecting value: line 1 column 1 (char 0)"
    from server.store import parse_log
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    with st.path.open("ab") as f:
        f.write(b"\x00" * 300)
    st.append(stroke(2))
    assert [e["id"] for e in parse_log(st.raw())] == ["s-1", "s-2"] == [e["id"] for e in PageStore(tmp_path, "t", "1").events]


def test_every_append_is_on_disk_and_a_new_page_in_its_directory(tmp_path, monkeypatch):
    import os
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(os.path.realpath(f"/proc/self/fd/{fd}")), real(fd)))
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    assert synced == [str(st.path), str(st.path.parent)]
    st.append(stroke(2))
    assert synced[2:] == [str(st.path)]


def test_fold_seq_monotone():
    evs = [dict(stroke(1), seq=1), dict(stroke(2), seq=2), {"type": "erase", "id": "e", "strokeIds": ["s-2"], "seq": 3}]
    assert fold(evs) == {"seq": 3, "strokes": [dict(stroke(1), seq=1)], "recognitions": [], "claims": [], "regions": [], "order": [], "texts": [], "thread": [], "assumptions": [],
                         "papers": [], "reports": [], "page": {"kind": "research", "subject": None, "origin": None, "tutorPages": []},
                         "definitions": [], "pending": None, "offerChoices": [], "history": {"branch": "main", "branches": [{"name": "main", "fromCommit": None, "parent": None,
                                                                                       "ts": None, "commits": []}]},
                         "settings": {}, "lookupCount": 0}


@pytest.mark.parametrize("bad, reason", [
    ({"type": "nope", "id": "x"}, "unknown type"),
    ({"type": "stroke", "id": "x", "points": []}, "without points"),
    ({"type": "stroke", "id": "x", "points": [[1, 2, 3]]}, "each point"),
    ({"type": "erase", "id": "x"}, "without strokeIds"),
    ({"type": "lasso", "id": "x", "strokeIds": [], "polygon": [[0, 0]]}, "polygon"),
    ("not an object", "not an object"),
])
def test_validate_rejects(bad, reason):
    assert reason in validate(bad)


def test_validate_accepts_good_events():
    assert validate(stroke(1)) is None


def test_bad_names_rejected(tmp_path):
    with pytest.raises(ValueError):
        PageStore(tmp_path, "../etc", "1")


def test_recognition_follows_its_strokes(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1)); st.append(stroke(2))
    rec = {"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 9,
           "strokeIds": ["s-1", "s-2"], "kind": "expression", "latex": "x+y", "text": "x+y", "description": None,
           "model": "m", "machine": "box", "seconds": 0.5}
    assert validate(rec) is None
    st.append(rec)
    assert [r["id"] for r in st.state()["recognitions"]] == ["r-1"]
    st.append({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "a", "t0": 10, "strokeIds": ["s-1"]})
    assert [r["id"] for r in st.state()["recognitions"]] == ["r-1"]      # one stroke survives
    st.append({"type": "erase", "id": "e-2", "board": "t", "page": "1", "author": "a", "t0": 11, "strokeIds": ["s-2"]})
    assert st.state()["recognitions"] == []
    assert "kind must be" in validate(dict(rec, kind="scribble"))
    assert "needs text" in validate({k: v for k, v in rec.items() if k not in ("text", "description")})


def test_restore_undoes_an_erase_and_brings_recognitions_back(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1)); st.append(stroke(2))
    st.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 9,
               "strokeIds": ["s-1"], "kind": "expression", "text": "x", "model": "m", "machine": "b", "seconds": 0.1})
    st.append({"type": "erase", "id": "e-1", "board": "t", "page": "1", "author": "a", "t0": 10, "strokeIds": ["s-1"]})
    assert [x["id"] for x in st.state()["strokes"]] == ["s-2"] and st.state()["recognitions"] == []
    assert validate({"type": "restore", "id": "u-1", "strokeIds": []}) == "restore without strokeIds"
    st.append({"type": "restore", "id": "u-1", "board": "t", "page": "1", "author": "a", "t0": 11, "strokeIds": ["s-1", "never"]})
    state = st.state()
    assert sorted(x["id"] for x in state["strokes"]) == ["s-1", "s-2"]
    assert [r["id"] for r in state["recognitions"]] == ["r-1"]
    again = PageStore(tmp_path, "t", "1")
    assert sorted(x["id"] for x in again.state()["strokes"]) == ["s-1", "s-2"]


def test_claim_events_fold_into_marks(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    assert "may not carry a mark" in validate({"type": "claim", "id": "c", "strokeIds": ["s-1"], "prose": "p", "short": "arc", "marks": ["proved"], **base})
    assert "short must be" in validate({"type": "claim", "id": "c", "strokeIds": ["s-1"], "prose": "p", "short": "Arc!", **base})
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ["s-1"], "prose": "the arc is sum-free", "short": "arc", "kind": "claim", **base})
    s = st.state()
    assert [c["id"] for c in s["claims"]] == ["c-arc"] and s["claims"][0]["marks"] == ["open"] and s["claims"][0]["smallPrint"] == "no evidence yet"
    assert "module name" in validate({"type": "statement", "id": "st", "claimId": "c-arc", "name": "bad name", "lean": "sorry", "theorem": "t", "readback": "r", **base})
    st.append({"type": "statement", "id": "st-1", "claimId": "c-arc", "name": "CArcV1", "theorem": "arc", "lean": "theorem arc : True := by\n  sorry\n", "readback": "true", **base})
    assert st.state()["claims"][0]["smallPrint"] == "statement awaits signature"
    st.append({"type": "signature", "id": "sg-1", "claimId": "c-arc", "statementId": "st-1", "signer": "author1", **base})
    st.append({"type": "search", "id": "se-1", "claimId": "c-arc", "status": "running", "turn": 3, "maxTurns": 40, "lastMessage": "unsolved goals", **base})
    assert st.state()["claims"][0]["smallPrint"] == "proof search: turn 3 of 40 · unsolved goals"
    steps = [{"name": n, "ok": True} for n in ("build_solution", "statement_match", "axioms", "replay_kernel", "replay_leanchecker")]
    st.append({"type": "certificate", "id": "ce-1", "claimId": "c-arc", "statementId": "st-1", "steps": steps, "seconds": {"comparator": 50.0, "leanchecker": 5.0}, **base})
    c = st.state()["claims"][0]
    assert c["marks"] == ["proved"] and c["complete"] is False and c["signedStatementId"] == "st-1"
    st.append({"type": "breakdown", "id": "b-1", "claimId": "c-arc", "certificateId": "ce-1", "text": "cases", **base})
    c = st.state()["claims"][0]
    assert c["marks"] == ["proved"] and c["complete"] and c["smallPrint"] == "kernel 55.0 s" and c["kernelSeconds"] == 55.0
    st.append({"type": "question", "id": "q-1", "claimId": "c-arc", "text": "x = y?", "options": ["yes", "no"], **base})
    assert st.state()["claims"][0]["openQuestion"]["id"] == "q-1"
    st.append({"type": "answer", "id": "a-1", "questionId": "q-1", "choice": 0, **base})
    assert st.state()["claims"][0]["openQuestion"] is None
    # erasing the claim's ink drops the claim, mark and all
    st.append({"type": "erase", "id": "e-1", "strokeIds": ["s-1"], **base})
    assert st.state()["claims"] == []
    assert PageStore(tmp_path, "t", "1").state()["claims"] == []


def test_request_validates_and_folds(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "author1", "t0": 1}
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ["s-1"], "prose": "the arc is sum-free", "short": "arc", "kind": "claim", **base})
    assert validate({"type": "request", "id": "rq", "claimId": "", "verb": "prove", **base}) == "request without claimId"
    assert "verb must be" in validate({"type": "request", "id": "rq", "claimId": "c-arc", "verb": "dance", **base})
    st.append({"type": "request", "id": "rq-1", "claimId": "c-arc", "verb": "right", **base})
    c = st.state()["claims"][0]
    assert c["smallPrint"] == "no evidence yet" and [r["verb"] for r in c["record"]["requests"]] == ["right"]
    st.append({"type": "request", "id": "rq-2", "claimId": "c-arc", "verb": "prove", **base})
    c = st.state()["claims"][0]
    assert c["marks"] == ["open"] and c["smallPrint"] == "prove requested · waiting for the agents"
    assert [r["verb"] for r in c["record"]["requests"]] == ["right", "prove"] and c["evidence"] == {"requestId": "rq-2"}


def test_record_behind_the_mark(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ["s-1"], "prose": "the arc is sum-free", "short": "arc", "kind": "claim", **base})
    st.append({"type": "statement", "id": "st-1", "claimId": "c-arc", "name": "CArcV1", "theorem": "arc", "lean": "theorem arc : True := by\n  sorry\n",
               "readback": "true", "audit": [{"notion": "True", "meaning": "the true proposition"}], "agree": False, "agreeHow": "comparator: differ",
               "preambleDecls": 0, "preambleList": [], "second": {"lean": "theorem arc2 : True := by sorry", "readback": "also true"}, **base})
    r = st.state()["claims"][0]["record"]
    assert r["statement"]["readback"] == "true" and r["statement"]["agree"] is False and r["statement"]["second"] == {"readback": "also true"}
    assert "lean" not in r["statement"]["second"] and r["signature"] is None and r["certificate"] is None and r["citations"] == []
    st.append({"type": "signature", "id": "sg-1", "claimId": "c-arc", "statementId": "st-1", "signer": "author1", **base})
    c = st.state()["claims"][0]
    assert c["smallPrint"] == "signed · freezing the statement" and c["record"]["signature"]["signer"] == "author1"
    st.append({"type": "search", "id": "se-1", "claimId": "c-arc", "status": "running", "turn": 3, "maxTurns": 40, "lastMessage": "unsolved goals\n⊢ x", **base})
    assert st.state()["claims"][0]["record"]["search"] == {"id": "se-1", "statementId": None, "status": "running", "turn": 3, "maxTurns": 40, "note": None, "tokens": None,
                                                           "cost": None, "assumes": None, "leftOut": None, "t0": 1, "lastMessage": "unsolved goals"}
    steps = [{"name": n, "ok": True, "detail": "x" * 500} for n in ("build_solution", "statement_match", "axioms", "replay_kernel", "replay_leanchecker")]
    st.append({"type": "certificate", "id": "ce-1", "claimId": "c-arc", "statementId": "st-1", "steps": steps, "seconds": {"comparator": 50.0, "leanchecker": 5.0},
               "axioms": ["propext"], "turns": 4, "solution": "theorem arc : True := trivial", "log": "l" * 10000, **base})
    st.append({"type": "breakdown", "id": "b-1", "claimId": "c-arc", "certificateId": "ce-1", "text": "cases", "helpers": [], **base})
    st.append({"type": "citation", "id": "ci-1", "claimId": "c-arc", "paperId": "2502.08624", "passage": "the interval (1/3, 2/3) is sum-free",
               "locator": {"page": 1, "paragraph": 2}, "polarity": "states", "verified": True, "authors": "Bedert", "year": 2025, **base})
    st.append({"type": "citation", "id": "ci-2", "claimId": "c-arc", "paperId": "x", "passage": "nope", "polarity": "states", "verified": False, **base})
    c = st.state()["claims"][0]
    assert c["marks"] == ["proved", "known"] and c["evidence"] == {"certificateId": "ce-1", "citationIds": ["ci-1"]}
    r = c["record"]
    assert r["certificate"]["seconds"] == {"comparator": 50.0, "leanchecker": 5.0} and r["certificate"]["steps"][0] == {"name": "build_solution", "ok": True}
    assert "log" not in r["certificate"] and r["certificate"]["solution"].startswith("theorem")
    assert r["breakdown"]["text"] == "cases"
    assert [x["label"] for x in r["citations"]] == ["Bedert 2025"] and r["citations"][0]["locator"] == {"page": 1, "paragraph": 2}
    assert len(json.dumps(r)) < 3000


def test_a_gap_is_validated_and_folds_into_the_record(tmp_path):
    from server.store import PageStore, validate
    ok = {"type": "gap", "id": "gp1", "claimId": "c1", "author": "formaliser", "text": "a notion of the area of a triangle",
          "version": 2, "temperature": 0.7, "model": "m", "board": "t", "page": "1", "t0": 5}
    assert validate(ok) is None
    assert "text" in validate({**ok, "text": " "})
    assert "claimId" in validate({k: v for k, v in ok.items() if k != "claimId"})
    st = PageStore(tmp_path, "t", "1")
    st.append({"type": "stroke", "id": "s1", "points": [[1, 2, 0.5, 0, 0, 0]], "color": "#111", "width": 2, "board": "t", "page": "1"})
    st.append({"type": "claim", "id": "c1", "strokeIds": ["s1"], "prose": "Δ ≤ (3√3/4)R²", "short": "arc", "kind": "claim", "board": "t", "page": "1"})
    st.append({"type": "request", "id": "rq1", "claimId": "c1", "verb": "formalise", "author": "w", "board": "t", "page": "1", "t0": 4})
    st.append(ok)
    c = st.state()["claims"][0]
    assert c["marks"] == ["open"] and c["smallPrint"] == "not formalised: Mathlib lacks a notion of the area of a triangle"
    assert c["statementId"] is None
    assert c["record"]["gap"] == {"id": "gp1", "text": "a notion of the area of a triangle", "version": 2, "temperature": 0.7, "model": "m", "t0": 5}


def test_recognition_carries_its_open_question(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "conjecturer", "t0": 1}
    st.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 9,
               "strokeIds": ["s-1"], "kind": "expression", "text": "Are", "model": "m", "machine": "b", "seconds": 0.1})
    st.append({"type": "question", "id": "q-1", "claimId": "", "recognitionId": "r-1", "text": "Are or Arc?", "options": ["Are", "Arc", "neither"], **base})
    r = st.state()["recognitions"][0]
    assert r["openQuestion"]["id"] == "q-1" and r["claimIds"] == []
    assert "openQuestion" not in st.events[1]            # the fold does not touch the log's events
    st.append({"type": "answer", "id": "a-1", "questionId": "q-1", "choice": 1, "author": "author1", "board": "t", "page": "1", "t0": 2})
    st.append({"type": "claim", "id": "c-1", "strokeIds": ["s-1"], "recognitionId": "r-1", "prose": "arc", "short": "arc", "kind": "claim", **base})
    r = st.state()["recognitions"][0]
    assert r["openQuestion"] is None and r["claimIds"] == ["c-1"]


def test_agreement_event_and_progress_on_a_recognition(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    st.append({"type": "recognition", "id": "r-1", "board": "t", "page": "1", "author": "a", "t0": 9,
               "strokeIds": ["s-1"], "kind": "expression", "text": "x", "model": "m", "machine": "b", "seconds": 0.1})
    st.append({"type": "progress", "id": "pg-0", "claimId": "", "recognitionId": "r-1", "agent": "Conjecturer", "text": "reading", **base})
    assert st.state()["recognitions"][0]["progress"]["text"] == "reading"
    st.append({"type": "claim", "id": "c-1", "strokeIds": ["s-1"], "recognitionId": "r-1", "prose": "p", "short": "arc", "kind": "claim", **base})
    assert st.state()["recognitions"][0]["progress"] is None
    st.append({"type": "statement", "id": "st-1", "claimId": "c-1", "name": "CArcV1", "theorem": "arc", "lean": "theorem arc : True := by\n  sorry\n",
               "readback": "true", "agree": None, "agreeHow": "checking", **base})
    assert "needs statementId" in validate({"type": "agreement", "id": "ag", "claimId": "c-1", "statementId": "st-1", "agree": "yes", "how": "?", **base})
    r = st.state()["claims"][0]["record"]["statement"]
    assert r["agree"] is None and r["agreeHow"] == "checking"
    st.append({"type": "agreement", "id": "ag-1", "claimId": "c-1", "statementId": "st-1", "agree": False, "how": "comparator: differ", **base})
    r = st.state()["claims"][0]["record"]["statement"]
    assert r["agree"] is False and r["agreeHow"] == "comparator: differ"


def test_librarian_done_is_remembered(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    st.append({"type": "claim", "id": "c-1", "strokeIds": ["s-1"], "prose": "p", "short": "arc", "kind": "claim", **base})
    assert st.state()["claims"][0]["record"]["librarianDone"] is False
    st.append({"type": "progress", "id": "pg-1", "claimId": "c-1", "agent": "Librarian", "text": "nothing cited", "done": True, **base})
    assert st.state()["claims"][0]["record"]["librarianDone"] is True


def test_timing_events_are_logged_with_the_server_clock_and_not_folded(tmp_path):
    import time as _t
    st = PageStore(tmp_path, "t", "1")
    base = {"board": "t", "page": "1", "author": "author1", "t0": 1}
    assert validate({"type": "timing", "id": "tm", "kind": "pen", "medianMs": 5.2, "p90Ms": 9, "samples": 60, **base}) is None
    assert "lassoToRecognitionMs" in validate({"type": "timing", "id": "tm", "kind": "lasso", "lassoId": "l-1", "lassoToCardMs": 812, **base})   # format 0's name
    assert "needs medianMs" in validate({"type": "timing", "id": "tm", "kind": "pen", "medianMs": "5", **base})
    assert "needs lassoId" in validate({"type": "timing", "id": "tm", "kind": "lasso", "lassoToRecognitionMs": 1, **base})
    assert "kind must be" in validate({"type": "timing", "id": "tm", "kind": "voice", **base})
    before = int(_t.time() * 1000)
    st.append(stroke(1))
    st.append({"type": "timing", "id": "tm-1", "kind": "pen", "medianMs": 5.2, "p90Ms": 9, "samples": 60, **base})
    assert [e["type"] for e in st.events] == ["stroke", "timing"] and all(before <= e["ts"] <= before + 5000 for e in st.events)
    state = st.state()
    assert [s["id"] for s in state["strokes"]] == ["s-1"] and state["claims"] == [] and "timing" not in json.dumps(state)
    assert PageStore(tmp_path, "t", "1").state() == state


# ---- lassoed regions, forgetting, moving and ordering ----

B = {"board": "t", "page": "1", "author": "a", "t0": 1}


def pen(sid, xs, y=5.0):
    """A stroke through the given x positions at height y."""
    return {"type": "stroke", "id": sid, **B, "pointerId": 1, "pointerType": "pen", "tool": "pen",
            "points": [[float(x), y, 0.5, 0, 0, 16 * k] for k, x in enumerate(xs)]}


SQUARE = [[0, 0], [100, 0], [100, 100], [0, 100]]


def lasso(lid, ids, polygon=SQUARE, region=True):
    return {"type": "lasso", "id": lid, **B, "polygon": polygon, "strokeIds": ids, **({"region": True} if region else {})}


def recognition(rid, ids, lid=None, **kw):
    return {"type": "recognition", "id": rid, **B, "strokeIds": ids, "kind": "group", "text": "x + y", "model": "m",
            "machine": "box", "seconds": 0.5, **({"lassoId": lid} if lid else {}), **kw}


def claim(cid, rid, ids, short):
    return {"type": "claim", "id": cid, **B, "strokeIds": ids, "recognitionId": rid, "prose": f"{short} holds", "short": short, "kind": "claim"}


def region(st, lid):
    return next((g for g in st.state()["regions"] if g["lassoId"] == lid), None)


def test_a_region_lives_through_recognising_conjecturing_and_done(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20, 30])); st.append(pen("s-2", [40, 50]))
    st.append(lasso("l-1", ["s-1", "s-2"]))
    g = region(st, "l-1")
    assert g["state"] == "recognising" and g["recognitionId"] is None and g["strokeIds"] == ["s-1", "s-2"] and not g["placeholder"]
    st.append(recognition("r-1", ["s-1", "s-2"], "l-1"))
    assert region(st, "l-1")["state"] == "conjecturing"
    assert st.state()["recognitions"][0]["lassoId"] == "l-1"
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "", "recognitionId": "r-1", "agent": "Conjecturer", "text": "reading"})
    assert region(st, "l-1")["state"] == "conjecturing"
    st.append(claim("c-1", "r-1", ["s-1", "s-2"], "sum"))
    g = region(st, "l-1")
    assert g["state"] == "done" and g["claimIds"] == ["c-1"] and not g["placeholder"]


def test_a_lasso_around_nothing_or_from_before_regions_is_no_region(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append({"type": "lasso", "id": "l-empty", **B, "polygon": SQUARE, "strokeIds": []})
    st.append(lasso("l-old", ["s-1"], region=False))              # logged before regions existed
    st.append(recognition("r-old", ["s-1"], "l-old"))             # a reading names its lasso (server/schema.py)
    assert st.state()["regions"] == []                             # nobody's claim stands on it: no region spinning for ever
    assert st.state()["recognitions"][0]["lassoId"] == "l-old"
    st.append(claim("c-old", "r-old", ["s-1"], "old"))
    g = region(st, "l-old")
    assert g and g["state"] == "done" and g["claimIds"] == ["c-old"]


def test_a_later_stroke_touching_the_loop_makes_a_region_stale(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append(pen("s-before", [60, 70], y=60))                     # written before the lasso, not one of its strokes
    st.append(lasso("l-1", ["s-1"]))
    st.append(recognition("r-1", ["s-1"], "l-1"))
    assert region(st, "l-1")["state"] == "conjecturing"
    st.append(pen("s-outside", [150, 160, 170]))                    # beside the region
    assert region(st, "l-1")["state"] == "conjecturing"
    st.append(pen("s-graze", [150, 120, 99, 130]))                  # one point inside is enough
    g = region(st, "l-1")
    assert g["state"] == "stale" and g["staleBy"] == "s-graze"
    st.append({"type": "erase", "id": "e-undo", **B, "strokeIds": ["s-graze"]})     # undo of the accidental mark
    g = region(st, "l-1")
    assert g["state"] == "conjecturing" and g["staleBy"] is None
    st.append({"type": "restore", "id": "u-redo", **B, "strokeIds": ["s-graze"]})   # and redo makes it stale again
    assert region(st, "l-1")["state"] == "stale"


def test_moving_a_region_moves_its_ink_and_restarts_the_stale_test(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append(lasso("l-1", ["s-1"]))
    st.append(pen("s-old", [210, 220], y=10))                       # lies where the region is about to go
    st.append({"type": "move", "id": "m-1", **B, "lassoId": "l-1", "strokeIds": ["s-1"], "dx": 200, "dy": 0})
    s = st.state()
    g = region(st, "l-1")
    assert g["polygon"][0] == [200.0, 0.0] and g["polygon"][2] == [300.0, 100.0]
    assert next(x for x in s["strokes"] if x["id"] == "s-1")["points"][0][:2] == [210.0, 5.0]
    assert g["state"] == "recognising"                              # ink already there when it arrived does not count
    assert [e["points"][0][0] for e in st.events if e.get("id") == "s-1"] == [10.0]   # the log is never rewritten
    st.append(pen("s-new", [250], y=50))
    assert region(st, "l-1")["state"] == "stale"
    st.append({"type": "erase", "id": "e-1", **B, "strokeIds": ["s-1"]})
    st.append({"type": "restore", "id": "u-1", **B, "strokeIds": ["s-1"]})
    assert next(x for x in st.state()["strokes"] if x["id"] == "s-1")["points"][0][:2] == [210.0, 5.0]   # restored where it was moved to


def test_forgetting_a_claim_forgets_its_records_and_the_last_one_its_region(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20]))
    st.append(lasso("l-1", ["s-1"]))
    st.append(recognition("r-1", ["s-1"], "l-1"))
    st.append(claim("c-1", "r-1", ["s-1"], "one")); st.append(claim("c-2", "r-1", ["s-1"], "two"))
    st.append({"type": "statement", "id": "st-1", **B, "claimId": "c-1", "name": "COneV1", "theorem": "one", "lean": "theorem one : True := sorry", "readback": "r"})
    st.append({"type": "question", "id": "q-1", **B, "claimId": "c-1", "text": "?", "options": ["a", "b"]})
    st.append({"type": "forget", "id": "f-1", **B, "claimId": "c-1"})
    s = st.state()
    assert [c["id"] for c in s["claims"]] == ["c-2"]
    assert region(st, "l-1")["claimIds"] == ["c-2"] and region(st, "l-1")["state"] == "done"
    st.append({"type": "request", "id": "rq-late", **B, "claimId": "c-1", "verb": "prove"})   # an agent's late event on it changes nothing
    assert [c["id"] for c in st.state()["claims"]] == ["c-2"]
    st.append({"type": "forget", "id": "f-2", **B, "claimId": "c-2"})
    s = st.state()
    assert s["claims"] == [] and s["regions"] == [] and s["recognitions"] == []   # nothing left to re-read either
    assert "forget needs" in validate({"type": "forget", "id": "f", **B})


def test_a_region_without_claims_is_a_placeholder_until_it_is_forgotten(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10, 20])); st.append(pen("s-2", [10, 20], y=300))
    st.append(lasso("l-none", ["s-1"]))
    st.append(recognition("r-none", ["s-1"], "l-none"))
    st.append({"type": "progress", "id": "pg-1", **B, "claimId": "", "recognitionId": "r-none", "agent": "Conjecturer", "text": "no claim written", "done": True})
    g = region(st, "l-none")
    assert g["state"] == "done" and g["placeholder"] and g["claimIds"] == []
    square2 = [[0, 250], [100, 250], [100, 350], [0, 350]]
    st.append(lasso("l-fail", ["s-2"], polygon=square2))
    failed = {k: v for k, v in recognition("r-fail", ["s-2"], "l-fail").items() if k != "text"} | {"error": "tunnel down"}
    assert validate(failed) is None
    st.append(failed)
    g = region(st, "l-fail")
    assert g["state"] == "done" and g["placeholder"] and g["error"] == "tunnel down"
    assert [r["id"] for r in st.state()["recognitions"]] == ["r-none"]   # a failed reading is nothing to read
    st.append({"type": "forget", "id": "f-1", **B, "lassoId": "l-none"})
    assert [g["lassoId"] for g in st.state()["regions"]] == ["l-fail"] and [r["id"] for r in st.state()["recognitions"]] == []


def test_order_and_move_validate_and_the_last_order_wins(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    assert "order needs" in validate({"type": "order", "id": "o", **B, "rows": [1]})
    assert "move needs dx" in validate({"type": "move", "id": "m", **B, "lassoId": "l", "strokeIds": [], "dx": "1", "dy": 0})
    st.append({"type": "order", "id": "o-1", **B, "rows": ["c-2", "c-1"]})
    st.append({"type": "order", "id": "o-2", **B, "rows": ["region:l-9", "c-1", "c-2"]})
    assert st.state()["order"] == ["region:l-9", "c-1", "c-2"]


def test_the_state_is_cached_until_the_next_append(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s-1", [10]))
    a = st.state()
    assert st.state() is a
    st.append(pen("s-2", [20]))
    assert st.state() is not a and len(st.state()["strokes"]) == 2


# ---- replies, evidence, lookups, adoption ----

def reply(**kw) -> dict:
    base = {"type": "reply", "id": "rp1", "claimId": "cq", "mode": "answer", "outcome": "answered", "restated": "is D concentrated?",
            "short": "Yes.", "rounds": 2, "further": [{"kind": "question", "text": "for which A is the variance large?"}],
            "steps": [{"kind": "claim", "label": "derived", "text": "Var = sum of covariances", "hypotheses": ["A finite"]},
                      {"kind": "claim", "label": "remembered", "text": "Gál: the GCD sum is at most C n (log log n)^2", "source": "Gál 1949"}],
            "objections": [{"id": "o1", "step": 2, "text": "step 2 is a recollection", "status": "open", "round": 2},
                           {"id": "o0", "step": 1, "text": "equality claimed", "status": "resolved", "round": 1}]}
    return {**B, **base, **kw}


def question_page(tmp_path) -> PageStore:
    st = PageStore(tmp_path, "t", "1")
    st.append(pen("s1", [10, 20]))
    st.append({**B, "type": "claim", "id": "cq", "strokeIds": ["s1"], "prose": "is D concentrated?", "short": "concentrated", "kind": "question"})
    return st


def test_reply_evidence_lookup_and_adopt_validate():
    assert validate(reply()) is None
    assert "label" in validate(reply(steps=[{"label": "certain", "text": "x"}]))
    assert "outcome" in validate(reply(outcome="proved"))
    assert "kind in" in validate(reply(further=[{"kind": "theorem", "text": "x"}]))
    # a step is one kind of row: a claim, a definition or an example, never a question; a step without one is a claim
    assert validate(reply(steps=[{"kind": "definition", "label": "defined", "text": "Let f(n) = n^2."}])) is None
    assert "kind in" in validate(reply(steps=[{"kind": "question", "label": "derived", "text": "x"}]))
    assert validate(reply(further=[{"kind": "definition", "text": "call A good if ..."}, {"kind": "example", "text": "for example A = {1}"}])) is None
    ev = {**B, "type": "evidence", "id": "e1", "claimId": "cq", "purpose": "examples", "status": "no counterexample", "text": "no counterexample in 10^4 sets"}
    assert validate(ev) is None and "status" in validate({**ev, "status": "proved"}) and "160" in validate({**ev, "text": "x" * 161})
    assert validate({**B, "type": "lookup", "id": "l1", "claimId": "cq", "service": "arxiv", "query": "GCD sums", "hits": []}) is None
    assert "200" in validate({**B, "type": "lookup", "id": "l1", "claimId": "cq", "service": "arxiv", "query": "x" * 201, "hits": []})
    assert validate({**B, "type": "adopt", "id": "a1", "claimId": "cq", "replyId": "rp1", "item": "s2"}) is None
    assert "item" in validate({**B, "type": "adopt", "id": "a1", "claimId": "cq", "replyId": "rp1", "item": "../x"})


def test_no_event_carries_a_mark_at_any_depth():
    """R-55: nothing the Genius writes sets a mark, however deep in a reply it is put."""
    assert "mark" in validate(reply(marks=["proved"]))
    assert "mark" in validate(reply(steps=[{"kind": "claim", "label": "derived", "text": "x", "marks": ["proved"]}]))
    assert "mark" in validate(reply(further=[{"kind": "claim", "text": "x", "adopted": {"smallPrint": "proved"}}]))
    assert "mark" in validate({**B, "type": "evidence", "id": "e1", "claimId": "c", "purpose": "refute", "status": "counterexample",
                               "text": "counterexample found", "result": {"mark": "refuted"}})


def test_a_reply_folds_into_the_record_with_its_provenance(tmp_path):
    st = question_page(tmp_path)
    st.append(reply())
    st.append({**B, "type": "evidence", "id": "e1", "claimId": "cq", "replyId": "rp1", "purpose": "refute", "status": "no counterexample",
               "text": "no counterexample in 10^4 random sets", "code": "print(1)" * 500, "stdout": "x" * 3000})
    st.append({**B, "type": "lookup", "id": "l1", "claimId": "cq", "replyId": "rp1", "step": 2, "service": "arxiv", "query": "GCD sums Gal",
               "hits": [{"title": "GCD sums from Poisson integrals"}]})
    c = st.state()["claims"][0]
    assert c["marks"] == ["open"]
    assert c["smallPrint"] == ("Genius · 2 rounds · Critic: 1 objection open · 1 derived, 1 remembered, 0 assumed · no counterexample in 10^4 "
                               "random sets · Librarian: remembered steps not found in the index of named theorems, the papers here or the zbMATH mirror (1 lookup outside)")
    view = c["record"]["replies"]["answer"]
    assert view["provenance"] == c["smallPrint"] and [s["item"] for s in view["steps"]] == ["s1", "s2"]
    assert [o["id"] for o in view["objections"]] == ["o1"] and [o["id"] for o in view["resolved"]] == ["o0"]
    assert "code" not in json.dumps(c["record"]) and "stdout" not in c["record"]["evidence"][0]      # fetched by a tap instead
    assert c["record"]["lookups"][0]["hits"] == 1 and c["record"]["lookups"][0]["titles"] == ["GCD sums from Poisson integrals"]


def test_an_adopted_step_is_a_claim_and_shows_its_mark_on_the_step(tmp_path):
    st = question_page(tmp_path)
    st.append(reply())
    st.append({**B, "type": "claim", "id": "c-rp1-s1", "strokeIds": ["s1"], "prose": "Var = sum of covariances", "short": "concentrated-s1",
               "kind": "claim", "proposedBy": "genius", "replyId": "rp1", "item": "s1"})
    q, a = st.state()["claims"]
    assert a["marks"] == ["open"] and a["smallPrint"] == "proposed by the Genius · step 1 · no evidence yet"
    assert a["record"]["proposed"] == {"by": "genius", "replyId": "rp1", "item": "s1"}
    step = q["record"]["replies"]["answer"]["steps"][0]
    assert step["adopted"] == {"claimId": "c-rp1-s1", "ref": "c1", "marks": ["open"], "smallPrint": a["smallPrint"]}
    assert "adopted" not in q["record"]["replies"]["answer"]["steps"][1] and "marks" not in q["record"]["replies"]["answer"]


def test_a_page_without_replies_keeps_its_record_as_it_was(tmp_path):
    st = question_page(tmp_path)
    r = st.state()["claims"][0]["record"]
    assert not {"replies", "evidence", "lookups", "proposed"} & set(r)


def test_the_old_label_is_refused_its_migration_writes_the_new_one(tmp_path):
    """A step labelled "recalled" is format 0's (a word read as "retracted"); the migration writes "remembered"
    (server/migrate.py) and nothing reads the old word any longer."""
    old = reply()
    old["steps"][1]["label"] = "recalled"
    assert "label" in validate(old)


def test_an_adopted_remembered_step_that_the_librarian_confirmed_is_known_and_stays_so(tmp_path):
    """The passage is filed for step 1 of the reply, under the question: it marks the claim that step
    became, never the question, a step adopted later or earlier alike, and it outlives the question being binned."""
    st = question_page(tmp_path)
    st.append(reply())
    cite = {**B, "type": "citation", "id": "ci1", "claimId": "cq", "replyId": "rp1", "step": 1, "paperId": "pw:7", "title": "Gál's Theorem", "authors": "ProofWiki",
            "sourceKind": "reference", "passage": "the GCD sum is at most …", "polarity": "states", "verified": True, "sense": {"first": "states", "second": "states", "agreed": True}}
    st.append(cite)                                                   # found before the step is adopted
    adopted = {**B, "type": "claim", "strokeIds": ["s1"], "kind": "claim", "proposedBy": "genius", "replyId": "rp1"}
    st.append({**adopted, "id": "c-rp1-s1", "prose": "Var = sum of covariances", "short": "concentrated-s1", "item": "s1"})
    st.append({**adopted, "id": "c-rp1-s2", "prose": "another step", "short": "concentrated-s2", "item": "s2"})
    q, a, b = st.state()["claims"]
    assert q["marks"] == ["open"] and b["marks"] == ["open"]
    assert a["marks"] == ["known"] and a["smallPrint"] == "remembered by the Genius, confirmed · step 1 · ProofWiki · Gál's Theorem"
    assert [(c["id"], c.get("ofStep")) for c in a["record"]["citations"]] == [("ci1", True)] and not b["record"]["citations"]
    assert q["record"]["replies"]["answer"]["steps"][0]["adopted"]["marks"] == ["known"]
    st.append({**B, "type": "citation", **{k: v for k, v in cite.items() if k not in B}, "id": "ci2", "step": 2, "sense": {"agreed": False}})   # a disputed sense vouches for nothing
    assert st.state()["claims"][2]["marks"] == ["open"]
    st.append({**B, "type": "forget", "id": "fg", "claimId": "cq"})
    left = {c["id"]: c["marks"] for c in st.state()["claims"]}
    assert left == {"c-rp1-s1": ["known"], "c-rp1-s2": ["open"]}


def test_refs_count_per_kind_in_log_order_and_are_never_reused(tmp_path):
    from agents.schemas import KINDS_OF_INK
    from server.refs import REF_PREFIX, refs_of
    assert set(KINDS_OF_INK) <= set(REF_PREFIX) and len(set(REF_PREFIX.values())) == len(REF_PREFIX)     # every kind has its own letter
    st = PageStore(tmp_path, "t", "1")
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    for i in range(4):
        st.append(stroke(i))
    st.append({"type": "claim", "id": "c-a", "strokeIds": ["s-0"], "prose": "let a", "short": "def-a", "kind": "definition", "ref": "c9", **base})
    st.append({"type": "claim", "id": "c-b", "strokeIds": ["s-1"], "prose": "b holds", "short": "b", "kind": "claim", **base})
    st.append({"type": "claim", "id": "c-c", "strokeIds": ["s-2"], "prose": "is c?", "short": "c", "kind": "question", **base})
    st.append({"type": "claim", "id": "c-d", "strokeIds": ["s-3"], "prose": "d holds", "short": "d", **base})            # kind missing: a claim
    refs = {c["id"]: c["ref"] for c in st.state()["claims"]}
    assert refs == {"c-a": "d1", "c-b": "c1", "c-c": "q1", "c-d": "c2"}          # the fold's number, not the event's "c9"
    st.append({"type": "forget", "id": "f-1", "claimId": "c-b", **base})
    st.append({"type": "claim", "id": "c-e", "strokeIds": ["s-3"], "prose": "e holds", "short": "e", "kind": "claim", **base})
    refs = {c["id"]: c["ref"] for c in st.state()["claims"]}
    assert refs == {"c-a": "d1", "c-c": "q1", "c-d": "c2", "c-e": "c3"}            # c1 stays with the forgotten claim
    assert refs_of(st.events) == refs_of(list(st.events)) and refs_of(st.events)["c-b"] == "c1"
    assert PageStore(tmp_path, "t", "1").state()["claims"][-1]["ref"] == "c3"


def test_refs_in_prose_and_the_parse_of_a_ref():
    from server.refs import parse_ref, refs_in
    assert parse_ref("c3") == (None, "c3") and parse_ref("p2/d1") == ("2", "d1") and parse_ref("c0") is None and parse_ref("x") is None
    assert refs_in("this is c3 with $e^2$ and see d1, not p1/c2 nor abc4 or c3_x") == ["c3", "d1"]


def told_event(**kw):
    ev = {"type": "told", "id": "td1", "claimId": "c-arc", "author": "driver", "lane": "formal", "verb": "prove", "agent": "Formaliser",
          "status": "proved", "seconds": 41.2, "calls": 3, "cost": 0.0123, "requestId": "rq1",
          "told": {"index": ["q1", "c2"], "definitions": ["d1"], "notes": [], "chars": 3200},
          "pulled": [{"tool": "page.get", "args": '{"ref": "c2"}', "chars": 900}], "prompt": "[system]\nrules\n\n[user]\nThe frozen statement …",
          "board": "t", "page": "1", "t0": 7}
    return {**ev, **kw}


def test_a_told_record_is_validated_and_summarised_without_its_prompt(tmp_path):
    assert validate(told_event()) is None
    assert "lane" in validate(told_event(lane="proving"))
    assert "index" in validate(told_event(told={"index": "q1", "definitions": [], "notes": [], "chars": 1}))
    assert "pulled" in validate(told_event(pulled=[{"tool": "page.get", "args": {"ref": "c2"}, "chars": 1}]))      # args must be one string
    assert "prompt" in validate(told_event(prompt=None))
    assert "may not carry a mark" in validate(told_event(pulled=[{"tool": "page.get", "args": "c2", "chars": 1, "marks": ["proved"]}]))
    st = PageStore(tmp_path, "t", "1")
    st.append(stroke(1))
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    st.append({"type": "claim", "id": "c-arc", "strokeIds": ["s-1"], "prose": "the arc is sum-free", "short": "arc", "kind": "claim", **base})
    st.append(told_event())
    c = st.state()["claims"][0]
    assert c["marks"] == ["open"] and c["smallPrint"] == "no evidence yet"          # evidence of what was told, never a mark
    t = c["record"]["told"][0]
    assert t == {"id": "td1", "lane": "formal", "verb": "prove", "requestId": "rq1", "agent": "Formaliser", "calls": 3, "cost": 0.0123, "seconds": 41.2,
                 "status": "proved", "t0": 7, "index": 2, "definitions": ["d1"], "notes": [], "chars": 3200, "pulled": ['page.get {"ref": "c2"}']}
    assert "prompt" not in json.dumps(c["record"])
    for i in range(4):
        st.append(told_event(id=f"td-{i}", t0=10 + i))
    assert [t["id"] for t in st.state()["claims"][0]["record"]["told"]] == ["td-1", "td-2", "td-3"]


def test_a_note_is_attached_to_the_rows_it_names_else_its_lasso_else_the_page(tmp_path):
    st = PageStore(tmp_path, "t", "1")
    base = {"board": "t", "page": "1", "author": "x", "t0": 1}
    for i in range(3):
        st.append(stroke(i))
    assert "about" in validate({"type": "claim", "id": "n", "strokeIds": ["s-0"], "prose": "p", "short": "n", "kind": "note", "about": ["bad"], **base})
    st.append({"type": "claim", "id": "c-a", "strokeIds": ["s-0"], "prose": "a holds", "short": "a", "kind": "claim", "recognitionId": "r-1", **base})
    st.append({"type": "claim", "id": "c-b", "strokeIds": ["s-1"], "prose": "$b^2 = e2$", "short": "b", "kind": "claim", "recognitionId": "r-2", **base})
    st.append({"type": "claim", "id": "c-d", "strokeIds": ["s-1"], "prose": "let d be", "short": "d", "kind": "definition", **base})
    # (a) a note that names rows, in `about` or in its prose outside formulas, applies to those, on this page only
    st.append({"type": "claim", "id": "n-1", "strokeIds": ["s-2"], "prose": "use induction on $e2$ for c2, see p1/d1", "short": "n1", "kind": "note",
               "about": ["d1", "p3/c9"], "recognitionId": "r-1", **base})
    # (b) a note lassoed with a claim and naming nothing applies to that claim
    st.append({"type": "claim", "id": "n-2", "strokeIds": ["s-2"], "prose": "try Cauchy-Schwarz", "short": "n2", "kind": "note", "about": [], "recognitionId": "r-2", **base})
    # (c) a note on its own applies to the whole page
    st.append({"type": "claim", "id": "n-3", "strokeIds": ["s-2"], "prose": "ignore the earlier answers", "short": "n3", "kind": "note", **base})
    by = {c["id"]: c for c in st.state()["claims"]}
    assert by["n-1"]["ref"] == "n1" and by["n-1"]["appliesTo"] == ["d1", "c2"] and by["n-1"]["smallPrint"] == "note · applies to d1, c2"
    assert by["n-2"]["appliesTo"] == ["c2"] and by["n-3"]["appliesTo"] == "page" and by["n-3"]["smallPrint"] == "note · applies to the whole page"
    assert by["n-1"]["marks"] == ["open"] and by["n-1"]["buttons"] == [] if by["n-1"].get("buttons") is not None else True
    assert [b["ref"] for b in by["c-a"]["record"]["brief"]] == ["n3"]
    assert [b["ref"] for b in by["c-b"]["record"]["brief"]] == ["n1", "n2", "n3"] and by["c-b"]["record"]["brief"][0]["appliesTo"] == "d1, c2"
    assert [b["ref"] for b in by["c-d"]["record"]["brief"]] == ["n1", "n3"] and by["c-d"]["record"]["notes"] == []      # brief, not the lanes at work
    assert "brief" not in by["n-1"]["record"]
    st.append({"type": "forget", "id": "f-1", "claimId": "c-d", **base})
    by = {c["id"]: c for c in st.state()["claims"]}
    assert by["n-1"]["appliesTo"] == ["c2"]                                     # a forgotten target drops out


def test_a_stroke_takes_the_five_colours_of_the_palette_and_no_other():
    from server.store import validate
    ok = {"type": "stroke", "id": "s-c", "board": "b", "page": "1", "author": "author1", "t0": 1, "tool": "pen",
          "points": [[0, 0, 0.5, 0, 0, 0], [1, 1, 0.5, 0, 0, 8]]}
    for c in ("graphite", "blue", "red", "green", "orange"):
        assert validate(dict(ok, colour=c)) is None
    assert "colour" in validate(dict(ok, colour="purple"))


def test_a_stroke_keeps_the_width_and_response_it_was_drawn_with():
    from server.store import validate
    ok = {"type": "stroke", "id": "s-w", "board": "b", "page": "1", "author": "author1", "t0": 1, "tool": "pen", "colour": "graphite",
          "points": [[0, 0, 0.5, 0, 0, 0], [1, 1, 0.5, 0, 0, 8]]}
    assert validate(dict(ok, size=3, thinning=0)) is None and validate(dict(ok, size=8, thinning=0.9)) is None
    assert "size" in validate(dict(ok, size=0)) and "thinning" in validate(dict(ok, thinning=2))


def test_a_straightened_stroke_keeps_its_shape_and_what_was_drawn():
    from server.store import validate
    ok = {"type": "stroke", "id": "s-sh", "board": "b", "page": "1", "author": "author1", "t0": 1, "tool": "pen", "colour": "graphite",
          "points": [[0, 0, 0.4, 0, 0, 0], [100, 0, 0.4, 0, 0, 8]]}
    drawn = [[0, 1, 0.4, 0, 0, 0], [50, -1, 0.4, 0, 0, 8], [100, 2, 0.4, 0, 0, 16]]
    assert validate(dict(ok, shape={"kind": "line", "a": [0, 0], "b": [100, 0]}, drawn=drawn)) is None
    assert "kind" in validate(dict(ok, shape={"kind": "spiral"}, drawn=drawn))
    assert "drawn" in validate(dict(ok, shape={"kind": "line", "a": [0, 0], "b": [100, 0]}))


def _stroke(sid, **kw):
    return {"type": "stroke", "id": sid, "board": "b", "page": "1", "author": "author1", "t0": 1, "tool": "pen", "colour": "graphite",
            "points": [[0, 0, 0.4, 0, 0, 0], [100, 0, 0.4, 0, 0, 8]], **kw}


def test_lassoed_ink_takes_another_colour_and_keeps_it_through_a_move():
    from server.store import fold, validate
    rc = {"type": "recolour", "id": "rc-1", "board": "b", "page": "1", "author": "author1", "t0": 2, "strokeIds": ["s-1"], "colour": "red"}
    assert validate(rc) is None and "colour" in validate(dict(rc, colour="purple")) and "strokeIds" in validate(dict(rc, strokeIds=[]))
    mv = {"type": "move", "id": "m-1", "board": "b", "page": "1", "author": "author1", "t0": 3, "lassoId": "sel-1", "strokeIds": ["s-1"], "dx": 5, "dy": 7}
    st = fold([dict(_stroke("s-1"), seq=1), dict(_stroke("s-2"), seq=2), dict(rc, seq=3), dict(mv, seq=4)])
    s1, s2 = (next(s for s in st["strokes"] if s["id"] == i) for i in ("s-1", "s-2"))
    assert s1["colour"] == "red" and s2["colour"] == "graphite" and s1["points"][0][:2] == [5, 7]


def test_a_straightened_stroke_moves_with_its_shape_and_what_was_drawn():
    from server.store import fold
    line = _stroke("s-1", shape={"kind": "line", "a": [0, 0], "b": [100, 0]}, drawn=[[0, 1, 0.4, 0, 0, 0], [100, -1, 0.4, 0, 0, 8]])
    poly = _stroke("s-2", shape={"kind": "polygon", "v": [[0, 0], [10, 0], [5, 8]]}, drawn=[[0, 0, 0.4, 0, 0, 0], [5, 8, 0.4, 0, 0, 8]])
    mv = {"type": "move", "id": "m-1", "board": "b", "page": "1", "author": "author1", "t0": 3, "lassoId": "l-1", "strokeIds": ["s-1", "s-2"], "dx": 10, "dy": 20}
    st = {s["id"]: s for s in fold([dict(line, seq=1), dict(poly, seq=2), dict(mv, seq=3)])["strokes"]}
    assert st["s-1"]["shape"] == {"kind": "line", "a": [10, 20], "b": [110, 20]} and st["s-1"]["drawn"][0][:2] == [10, 21]
    assert st["s-2"]["shape"]["v"] == [[10, 20], [20, 20], [15, 28]]


def test_inserting_space_moves_the_ink_below_and_its_regions_in_one_event():
    from server.store import fold, validate
    a = _stroke("s-a", points=[[0, 100, 0.4, 0, 0, 0], [50, 100, 0.4, 0, 0, 8]])
    b = _stroke("s-b", points=[[0, 300, 0.4, 0, 0, 0], [50, 310, 0.4, 0, 0, 8]])
    lasso = {"type": "lasso", "id": "l-b", "board": "b", "page": "1", "author": "author1", "t0": 2, "strokeIds": ["s-b"], "region": True,
             "polygon": [[-10, 290], [60, 290], [60, 320], [-10, 320]]}
    mv = {"type": "move", "id": "m-sp", "board": "b", "page": "1", "author": "author1", "t0": 3, "lassoId": "space-1",
          "lassoIds": ["l-b"], "strokeIds": ["s-b"], "dx": 0, "dy": 80}
    assert validate(mv) is None and "lassoIds" in validate(dict(mv, lassoIds="l-b"))
    st = fold([dict(a, seq=1), dict(b, seq=2), dict(lasso, seq=3), dict(mv, seq=4)])
    pts = {s["id"]: s["points"][0][1] for s in st["strokes"]}
    assert pts == {"s-a": 100, "s-b": 380}
    reg = next(r for r in st["regions"] if r["lassoId"] == "l-b")
    assert reg["polygon"][0] == [-10, 370]
