"""The record's event types, declared once (server/schema.py, R-238, R-239)."""
import importlib.util

import pytest

from server import schema, store
from server.schema import SCHEMA, field_problem, socket_refusal

from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("records", ROOT / "scripts" / "records.py")
records = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(records)


def test_every_declaration_is_well_formed():
    for e in SCHEMA.values():
        assert e.meaning.endswith(".") and len(e.meaning) <= 140, e.name
        assert set(e.writers) <= {schema.BROWSER, schema.AGENTS, schema.SERVER, schema.EXTERNAL}, e.name
        assert all(k in schema.KINDS for _, k in e.required()), e.name
    assert store.EVENT_TYPES == set(SCHEMA)
    assert set(store.CLAIM_EVENTS) == {n for n, e in SCHEMA.items() if e.row}


@pytest.mark.parametrize("t,is_agent,refused", [
    ("certificate", False, "an agent's record"),       # the page cannot write the kernel's verdict
    ("told", False, "an agent's record"),
    ("say", True, "the mathematician's tap"),
    ("lesson", True, "the mathematician's tap"),
    ("page", False, "the server's own record"),
    ("paper", True, "the server's own record"),
    ("agreement", True, "the server's own record"),    # written by nobody today
])
def test_a_socket_writes_only_its_types(t, is_agent, refused):
    assert refused in socket_refusal(t, is_agent)


@pytest.mark.parametrize("t,is_agent", [("stroke", False), ("claim", False), ("claim", True), ("request", True),
                                        ("signature", False), ("certificate", True), ("text", True)])
def test_a_writer_is_let_through(t, is_agent):
    assert socket_refusal(t, is_agent) is None


def test_a_declared_field_missing_or_of_the_wrong_kind_is_refused():
    ok = {"type": "port", "id": "p", "claimId": "c1", "certificateId": "ce", "toolchain": "v4", "compiles": True}
    assert field_problem(ok) is None
    assert field_problem({**ok, "compiles": "yes"}) == "port needs compiles (bool)"
    assert field_problem({k: v for k, v in ok.items() if k != "toolchain"}) == "port needs toolchain (str)"
    assert field_problem({k: v for k, v in ok.items() if k != "claimId"}) == "port without claimId"
    assert field_problem({"type": "view", "id": "v", "x0": 0, "y0": 0, "x1": True, "y1": 1}) == "view needs x1 (num)"


def test_the_server_s_own_writes_are_validated(tmp_path):
    st = store.PageStore(tmp_path, "t", "1")
    with pytest.raises(ValueError, match="an invalid say event"):
        st.append({"type": "say", "id": "sy", "text": ""})
    assert not st.path.exists() or st.path.read_text() == ""


def test_the_specification_s_table_is_the_declaration_s():
    assert records.schema_problems() == []


def test_a_stale_table_is_refused(tmp_path, monkeypatch):
    (tmp_path / "server").mkdir()
    (tmp_path / "server" / "schema.py").write_text((ROOT / "server" / "schema.py").read_text())
    spec = tmp_path / "doc" / "spec"
    (spec / "6-runtime").mkdir(parents=True)
    mod = (ROOT / "doc" / "spec" / "6-runtime" / "the-record.md").read_text()
    (spec / "6-runtime" / "the-record.md").write_text(mod.replace("| `view` |", "| `vista` |"))
    monkeypatch.setattr(records, "ROOT", tmp_path)
    monkeypatch.setattr(records, "SPEC", spec)
    monkeypatch.setattr(records, "requirement_ids", lambda: {n: ["x"] for n in range(1, 1000)})
    assert any("not server/schema.py's" in b for b in records.schema_problems())
