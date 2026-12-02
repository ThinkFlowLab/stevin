"""The storage budget and its hold (server/storage.py, R-112), on a fake tree. Fast."""

from server import storage
from server.storage import GB, Storage, decide


def settings(**kw):
    return {"budget_gb": 1.0, "hold": True, "hold_percent": 10.0, **kw}


def test_the_rule_holds_at_the_share_since_the_checkpoint_and_at_the_budget():
    assert decide(int(0.5 * GB), int(0.45 * GB), settings()) is None
    assert decide(int(0.56 * GB), int(0.45 * GB), settings()) == "share"
    assert decide(int(0.56 * GB), int(0.45 * GB), settings(hold=False)) is None          # the hold off never holds at the share
    assert decide(GB, GB, settings(hold=False)) == "budget"                                  # but the budget always holds


def write(p, n):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("wb") as f:
        f.write(b"x" * n)


def test_a_storage_holds_releases_and_ignores_a_checkpoint_while_held(tmp_path):
    cfg = tmp_path / "storage.toml"
    storage.save({"budget_gb": 0.01, "hold_percent": 10}, path=cfg)                 # 10 MiB budget, held after 1 MiB more
    st = Storage(tmp_path / "pages", path=cfg, root=tmp_path)
    write(tmp_path / "pages" / "b" / "1.jsonl", 100_000)
    assert st.tick() is None and st.at_checkpoint == st.used > 0
    write(tmp_path / ".run" / "sandbox" / "x" / "big", 2 * 2**20)                     # a run writes 2 MiB
    held = st.tick()
    assert held and held["reason"] == "share" and st.report()["held"]["reason"] == "share"
    st.checkpoint()                                                                   # a stroke while held: nothing changes
    assert st.held and st.at_checkpoint < st.used
    assert st.tick() is None                                                          # held once, not again
    st.release()
    assert st.held is None and st.at_checkpoint == st.used and st.tick() is None
    r = st.report()
    assert r["by"]["runs"] >= 2 * 2**20 and 0 < r["percent"] < 100 and r["budget_gb"] == 0.01


def test_settings_are_checked_and_logged(tmp_path):
    cfg = tmp_path / "storage.toml"
    assert storage.load(cfg) == {"budget_gb": 10.0, "hold": True, "hold_percent": 10.0}
    assert storage.valid_change({"budget_gb": 0}) and storage.valid_change({"hold_percent": 200}) and storage.valid_change({"x": 1})
    assert storage.valid_change({"budget_gb": 20, "hold": False}) is None
    assert storage.save({"budget_gb": 20, "hold": False}, path=cfg)["budget_gb"] == 20.0
    assert storage.load(cfg)["hold"] is False and "budget_gb" in (tmp_path / "storage.jsonl").read_text()
