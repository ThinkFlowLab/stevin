"""The installation's three models chosen at setup (server/model_picker.py, server/catalogue.py, server/install.py,
R-94, R-96): the catalogue as rows, the request and what it sends, the picker's filter, sort and paging apart from any
terminal, its screen at any size, the line-by-line choice, and what is written: the agents' tables, a `model` alone for
the prover laid over the Formaliser's table, the gear's shortlist."""

import io
import json
import re
import tomllib
from pathlib import Path

import pytest

from server import catalogue, install, model_picker
from server.config import load_config, model_defaults, quick_models, role_config
from server.model_picker import Picker, matches

ROOT = Path(__file__).resolve().parent.parent

RAW = {"data": [
    {"id": "anthropic/claude-opus-5.5", "name": "Anthropic: Claude Opus 5.5", "context_length": 1000000,
     "pricing": {"prompt": "0.000005", "completion": "0.000025"}, "supported_parameters": ["reasoning", "tools"],
     "architecture": {"input_modalities": ["text", "image"]}},
    {"id": "anthropic/claude-haiku-5.5", "name": "Anthropic: Claude Haiku 5.5", "context_length": 200000,
     "pricing": {"prompt": "0.000001", "completion": "0.000005"}, "supported_parameters": ["reasoning"],
     "architecture": {"input_modalities": ["text", "image"]}},
    {"id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek: V4.1 Flash", "context_length": 131072,
     "pricing": {"prompt": "0.0000001", "completion": "0.0000004"}, "supported_parameters": ["reasoning"],
     "architecture": {"input_modalities": ["text"]}},
    {"id": "qwen/qwen3.8-27b", "name": "Qwen: Qwen3.8 27B", "context_length": 262144,
     "pricing": {"prompt": "0.0000002", "completion": "0.0000008"}, "supported_parameters": []},
    {"id": "deepseek/deepseek-v4.1-flash:batch", "name": "batch"},
    {"id": "not an id", "name": "refused by the record"},
] + [{"id": f"maker{i:02d}/model-{i:02d}", "name": f"Filler {i}", "context_length": 8192 * (i + 1),
      "pricing": {"prompt": "0", "completion": str(i / 1e7)}} for i in range(40)]}
ROWS = catalogue.trim(RAW)


# ---- the catalogue ----

def test_the_rows_say_what_the_catalogue_says_and_nothing_guessed():
    by = {r["id"]: r for r in ROWS}
    assert "deepseek/deepseek-v4.1-flash:batch" not in by and "not an id" not in by and len(ROWS) == 44
    opus = by["anthropic/claude-opus-5.5"]
    assert (opus["in"], opus["out"], opus["context"], opus["reasoning"], opus["vision"], opus["maker"]) == \
        (5.0, 25.0, 1000000, True, True, "anthropic")
    assert by["deepseek/deepseek-v4.1-flash"]["vision"] is False
    q = by["qwen/qwen3.8-27b"]
    assert q["vision"] is None and q["reasoning"] is False      # no modalities listed: unknown, never guessed
    assert catalogue.trim({"data": [{"id": "local:Qwen/Qwen3-32B"}]})[0]["maker"] == "Qwen"


@pytest.mark.parametrize("kind,key,header,sent", [
    ("openrouter", "sk-or", None, False),                     # its list is public: the key stays home
    ("openai", "sk-oa", ("Authorization", "Bearer sk-oa"), True),
    ("anthropic", "sk-an", ("x-api-key", "sk-an"), True),
])
def test_the_list_s_request_sends_the_key_only_where_the_service_asks_for_it(kind, key, header, sent):
    url, headers = catalogue.request("https://example.test/v1/", kind, key)
    assert url == "https://example.test/v1/models" and catalogue.sends_key(kind) is sent
    assert (key in json.dumps(headers)) is sent
    if header:
        assert headers[header[0]] == header[1]
    if kind == "anthropic":
        assert headers["anthropic-version"] == catalogue.ANTHROPIC_VERSION


def test_fetch_reads_the_reply_as_json():
    seen = {}

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        seen.update(url=req.full_url, timeout=timeout)
        return Reply(json.dumps(RAW).encode())
    assert catalogue.fetch("https://openrouter.ai/api/v1", "openrouter", None, opener=opener) == RAW
    assert seen == {"url": "https://openrouter.ai/api/v1/models", "timeout": catalogue.TIMEOUT_S}


# ---- the picker, apart from any terminal ----

def test_every_word_filters_in_id_or_name_and_the_sorts():
    assert [r["id"] for r in matches(ROWS, "claude 5.5")] == ["anthropic/claude-haiku-5.5", "anthropic/claude-opus-5.5"]
    assert [r["id"] for r in matches(ROWS, "DEEPSEEK flash")] == ["deepseek/deepseek-v4.1-flash"]
    assert matches(ROWS, "anthropic qwen") == []
    by_price = [r["id"] for r in matches(ROWS, "", "price")]
    assert by_price[0] == "maker00/model-00" and by_price.index("anthropic/claude-haiku-5.5") < by_price.index("anthropic/claude-opus-5.5")
    assert matches(ROWS, "", "context")[0]["id"] == "anthropic/claude-opus-5.5"


def test_typing_narrows_the_list_and_enter_chooses_the_highlighted():
    p = Picker(ROWS, "Agents", "x", current="qwen/qwen3.8-27b")
    assert p.highlighted() == "qwen/qwen3.8-27b"                 # opens on the configured model
    for ch in "opus":
        assert p.key(ch) is None
    assert [r["id"] for r in p.shown] == ["anthropic/claude-opus-5.5"]
    assert p.key("enter") == "chosen" and p.highlighted() == "anthropic/claude-opus-5.5"


def test_esc_goes_back_where_there_is_a_previous_model_and_enter_on_nothing_does_not_choose():
    p = Picker(ROWS, "Critic", "x", current="qwen/qwen3.8-27b", can_go_back=True)
    for ch in "zzz":
        p.key(ch)
    assert p.shown == [] and p.key("enter") is None
    p.key("backspace")
    p.key("clear")
    assert len(p.shown) == len(ROWS) and p.key("esc") == "back"
    assert "Esc goes back to the previous model" in p.view(120, 30)[0][1]
    first = Picker(ROWS, "Agents", "x", current="qwen/qwen3.8-27b")          # the first model: Esc does nothing
    assert first.key("esc") is None and "Esc" not in first.view(120, 30)[0][1]


def test_paging_keeps_the_highlight_on_the_screen_past_either_end():
    p = Picker(ROWS, "Prover", "x")
    lines, at = p.view(100, 15)                  # 5 lines of heading and columns, 10 rows
    assert p.page == 10 and at == 5 and len(lines) == 15
    p.key("pgdn")
    p.key("pgdn")
    lines, at = p.view(100, 15)
    assert p.cursor == 20 and p.offset <= 20 < p.offset + p.page and lines[at].strip().startswith(p.highlighted())
    p.key("end")
    p.key("pgdn")
    assert p.cursor == len(ROWS) - 1
    lines, at = p.view(100, 15)
    assert lines[at].strip().startswith(ROWS[-1]["id"]) and len(lines) <= 15
    p.key("home")
    p.key("up")
    assert p.cursor == 0 and p.offset == 0


def test_tab_sorts_again_keeping_the_highlighted_model():
    p = Picker(ROWS, "Agents", "x", current="anthropic/claude-opus-5.5")
    p.key("tab")
    assert p.sort == "price" and p.highlighted() == "anthropic/claude-opus-5.5"
    p.key("tab")
    p.key("tab")
    assert p.sort == "name"


@pytest.mark.parametrize("width", [30, 40, 60, 120])
def test_the_screen_fits_any_width_dropping_columns_and_marks_the_current(width):
    p = Picker(ROWS, "Agents", "every agent", current="anthropic/claude-opus-5.5")
    lines, at = p.view(width, 12)
    assert all(len(x) <= width for x in lines)
    assert lines[at].startswith("● anthropic/claude-opus")                    # a long id is cut with …
    assert ("$5.00/25.00" in lines[at]) is (width >= 40)         # the price goes last, only when there is no room
    assert ("1M" in lines[at]) is (width >= 60)


def test_line_by_line_a_filter_then_a_number_and_empty_keeps():
    said = []
    answers = iter(["haiku", "1"])
    p = Picker(ROWS, "Critic", "x", current="qwen/qwen3.8-27b")
    assert model_picker.pick_lines(p, ask=lambda _q: next(answers), say=said.append) == "anthropic/claude-haiku-5.5"
    assert any("$1.00/5.00" in s for s in said)
    assert model_picker.pick_lines(Picker(ROWS, "Critic", "x"), ask=lambda _q: "", say=said.append) is None


def test_the_shortlist_puts_the_chosen_first_once_and_at_most_ten():
    assert model_picker.shortlist(["a/1", "b/2", "a/1"], ["c/3", "b/2"]) == ["a/1", "b/2", "c/3"]
    assert len(model_picker.shortlist(["x/0"], [f"q/{i}" for i in range(20)])) == 10


def test_the_same_maker_is_named_for_the_warning():
    assert model_picker.same_maker("anthropic/claude-haiku-5.5", "anthropic/claude-opus-5.5", ROWS) == "anthropic"
    assert model_picker.same_maker("qwen/qwen3.8-27b", "anthropic/claude-opus-5.5", ROWS) is None


# ---- what is written ----

BASIC = install.basic_config("openrouter", Path("/m"))


def test_set_keys_changes_the_key_adds_a_missing_one_and_a_missing_table_and_keeps_the_rest():
    text = "# a comment\n[agents.formaliser]\nmodel = \"old/one\"  \nmachine = \"mine\"\n\n[kernel]\nslots = 4\n"
    out = install.set_keys(text, {"agents.formaliser": {"model": "new/one", "controlled": True},
                                  "agents.prover": {"model": "p/x"}})
    back = tomllib.loads(out)
    assert back["agents"]["formaliser"] == {"model": "new/one", "machine": "mine", "controlled": True}
    assert back["agents"]["prover"] == {"model": "p/x"} and back["kernel"] == {"slots": 4} and out.startswith("# a comment")


def test_set_keys_refuses_what_would_not_read_back():
    with pytest.raises(ValueError):
        install.set_keys('[agents.formaliser]\nmodel = "x"\n', {"agents.formaliser": {"model": 'say "hi"'}})


@pytest.fixture(autouse=True)
def no_keys_of_this_computer(tmp_path, monkeypatch):
    """The keys setup writes to ~/.apikeys are this computer's, not the tests': a test's model service has the key its
    configuration gives it, or none, and nothing is sent with a key of the person running the tests."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def install_root(tmp_path, local: str = BASIC) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "endpoints.toml").write_text((ROOT / "config" / "endpoints.toml").read_text())
    (tmp_path / "config" / "endpoints.local.toml").write_text(local)
    return tmp_path


def test_the_three_models_reach_every_role_and_a_page_setting_still_wins(tmp_path):
    root = install_root(tmp_path)
    install.write_models("anthropic/claude-opus-5.5", "deepseek/deepseek-v4.1-flash", "qwen/qwen3.8-27b", vision=True,
                         path=root / "config" / "endpoints.local.toml")
    agents = load_config(root)["agents"]
    got = {r: role_config(agents, r)["model"] for r in ("conjecturer", "formaliser", "sage", "librarian", "genius", "chair",
                                                         "planner", "reader", "prover", "experimenter", "critic", "verifier")}
    assert got == {**{r: "anthropic/claude-opus-5.5" for r in ("conjecturer", "formaliser", "sage", "librarian", "genius",
                                                                "chair", "planner", "reader")},
                   "prover": "deepseek/deepseek-v4.1-flash", "experimenter": "deepseek/deepseek-v4.1-flash",
                   "critic": "qwen/qwen3.8-27b", "verifier": "qwen/qwen3.8-27b"}
    # the prover's table is a `model` alone, laid over the Formaliser's: its endpoint and settings are the Formaliser's
    prover, formaliser = role_config(agents, "prover"), role_config(agents, "formaliser")
    assert {k: v for k, v in prover.items() if k != "model"} == {k: v for k, v in formaliser.items() if k != "model"}
    assert role_config(agents, "prover", {"prover_model": "openai/gpt-6"})["model"] == "openai/gpt-6"


def test_a_model_that_reads_no_images_leaves_the_reader_as_configured(tmp_path):
    root = install_root(tmp_path)
    before = role_config(load_config(root)["agents"], "reader")["model"]
    install.write_models("qwen/qwen3.8-27b", "qwen/qwen3.8-27b", "anthropic/claude-opus-5.5", vision=False,
                         path=root / "config" / "endpoints.local.toml")
    assert role_config(load_config(root)["agents"], "reader")["model"] == before


def test_an_installation_s_own_formaliser_table_is_kept_and_followed_by_a_prover_without_a_model(tmp_path):
    # a zone or a laptop with a model of its own: its endpoint stays, and the prover follows it as before
    own = BASIC + '\n[agents.formaliser]\nurl = "http://10.0.0.5:8000/v1"\nmodel = "own/model"\ncontrolled = true\n'
    agents = load_config(install_root(tmp_path, own))["agents"]
    assert role_config(agents, "prover")["url"] == "http://10.0.0.5:8000/v1"
    # and with a prover's model chosen at setup: that model, at the Formaliser's own endpoint, as consent finds it
    install.write_models("own/model", "own/small", "own/model", vision=None, path=tmp_path / "config" / "endpoints.local.toml")
    cfg = load_config(tmp_path)
    prover = role_config(cfg["agents"], "prover")
    assert (prover["model"], prover["url"], prover["controlled"]) == ("own/small", "http://10.0.0.5:8000/v1", True)
    from server import consent
    assert [e["name"] for e in consent.candidates(cfg, "models", role="prover")] == ["agents.formaliser"]


def test_main_with_the_three_given_fetches_nothing_and_writes_them(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    said = []
    got = model_picker.main(["--agents", "anthropic/claude-opus-5.5", "--prover", "deepseek/deepseek-v4.1-flash",
                             "--critic", "anthropic/claude-haiku-5.5"], root=root, ask=lambda _q: "n", say=said.append,
                            fetch=lambda *a: pytest.fail("nothing is fetched when all three are given"))
    assert got == 0
    agents = load_config(root)["agents"]
    assert role_config(agents, "genius")["model"] == "anthropic/claude-opus-5.5"
    assert quick_models(root)[:3] == ["anthropic/claude-opus-5.5", "deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5"]
    assert any(s.startswith("Warning") and "anthropic" in s for s in said)            # R-57: warned, kept
    assert model_picker.main(["--agents", "not an id"], root=root, say=said.append) == 2


def test_main_asks_before_fetching_and_a_no_keeps_the_defaults_and_says_them(tmp_path):
    root = install_root(tmp_path)
    before = (root / "config" / "endpoints.local.toml").read_text()
    said, asked = [], []
    got = model_picker.main([], root=root, ask=lambda q: asked.append(q) or "n", say=said.append,
                            fetch=lambda *a: pytest.fail("asked first"))
    assert got == 0 and (root / "config" / "endpoints.local.toml").read_text() == before
    assert said[0].startswith("The list of models is retrieved from") and "openrouter.ai/api/v1/models" in said[0]
    assert "nothing is sent" in said[0] and "key" not in said[0]                 # R-96: what goes with it, before the yes
    assert asked == ["Select the models to use for Stevin's agents? [Y/n] "]
    now = model_defaults(load_config(root)["agents"])
    assert all(now[k] in said[-1] for k in ("model", "prover_model", "critic_model"))
    assert "changed later" in said[-1] and "./stevinctl models" in said[-1]


def test_enter_is_a_yes_and_opens_the_picker_with_what_each_model_is_for(tmp_path):
    """A setup that takes every default asks nothing of the models but Enter."""
    root = install_root(tmp_path)
    seen = []
    assert model_picker.main([], root=root, ask=lambda _q: "", say=lambda *_: None, fetch=lambda *a: RAW,
                             picker=lambda p: seen.append((p.title, p.what)) or None) == 0
    assert [t for t, _w in seen] == ["Agents", "Prover", "Critic"]
    assert "mathematical insight" in seen[0][1] and "Lean and Python without reasoning" in seen[1][1]
    assert "another family" in seen[2][1]


def test_main_with_a_yes_runs_a_picker_per_model_and_the_prover_follows_the_agents(tmp_path):
    root = install_root(tmp_path)
    # an installation whose prover runs on the Agents' model
    install.write_models("openai/gpt-6.1-terra", "openai/gpt-6.1-terra", "anthropic/claude-sonnet-5.5", vision=True,
                         path=root / "config" / "endpoints.local.toml")
    chosen = iter(["anthropic/claude-opus-5.5", None, "qwen/qwen3.8-27b"])     # the Prover kept: it follows the Agents
    titles = []

    def picker(p):
        titles.append((p.title, p.current))
        return next(chosen)
    assert model_picker.main([], root=root, ask=lambda _q: "y", say=lambda *_: None, fetch=lambda *a: RAW, picker=picker) == 0
    assert [t for t, _c in titles] == ["Agents", "Prover", "Critic"] and titles[1][1] == "anthropic/claude-opus-5.5"
    agents = load_config(root)["agents"]
    assert role_config(agents, "prover")["model"] == "anthropic/claude-opus-5.5"
    assert role_config(agents, "reader")["model"] == "anthropic/claude-opus-5.5"          # it reads images


def test_a_prover_with_a_model_of_its_own_keeps_it_when_the_agents_change(tmp_path):
    root = install_root(tmp_path)                     # as shipped: the prover on a model of its own
    shipped = role_config(load_config(root)["agents"], "prover")["model"]
    assert shipped != role_config(load_config(root)["agents"], "genius")["model"]
    chosen = iter(["anthropic/claude-opus-5.5", None, None])
    titles = []

    def picker(p):
        titles.append((p.title, p.current))
        return next(chosen)
    assert model_picker.main([], root=root, ask=lambda _q: "y", say=lambda *_: None, fetch=lambda *a: RAW, picker=picker) == 0
    assert titles[1] == ("Prover", shipped)
    agents = load_config(root)["agents"]
    assert role_config(agents, "prover")["model"] == shipped and role_config(agents, "genius")["model"] == "anthropic/claude-opus-5.5"


def test_a_list_that_does_not_come_changes_nothing(tmp_path):
    root = install_root(tmp_path)
    before = (root / "config" / "endpoints.local.toml").read_text()

    def down(*a):
        raise OSError("unreachable")
    said = []
    assert model_picker.main([], root=root, ask=lambda _q: "y", say=said.append, fetch=down) == 1
    assert (root / "config" / "endpoints.local.toml").read_text() == before and "could not be retrieved" in said[-1]


def test_keeping_all_three_writes_nothing(tmp_path):
    root = install_root(tmp_path)
    before = (root / "config" / "endpoints.local.toml").read_text()
    said = []
    assert model_picker.main([], root=root, ask=lambda _q: "y", say=said.append, fetch=lambda *a: RAW, picker=lambda p: None) == 0
    assert (root / "config" / "endpoints.local.toml").read_text() == before and not (root / "config" / "models.local.toml").exists()
    assert "unchanged" in said[-1]


# ---- Esc back, the summary, and the prices of a service whose replies report no cost ----

def test_esc_goes_back_to_the_previous_model_and_the_choice_is_made_again(tmp_path):
    root = install_root(tmp_path)
    answers = iter(["anthropic/claude-opus-5.5", model_picker.BACK, "anthropic/claude-haiku-5.5", None, "qwen/qwen3.8-27b"])
    seen = []

    def picker(p):
        seen.append((p.title, p.current, p.can_go_back))
        return next(answers)
    assert model_picker.main([], root=root, ask=lambda _q: "", say=lambda *_: None, fetch=lambda *a: RAW, picker=picker) == 0
    assert [(t, b) for t, _c, b in seen] == [("Agents", False), ("Prover", True), ("Agents", False), ("Prover", True),
                                            ("Critic", True)]
    assert seen[2][1] == "anthropic/claude-opus-5.5"                   # back at the Agents, on the model chosen before
    assert role_config(load_config(root)["agents"], "genius")["model"] == "anthropic/claude-haiku-5.5"


def test_the_three_are_shown_with_their_prices_and_a_no_chooses_again_from_them(tmp_path):
    root = install_root(tmp_path)
    answers = iter(["anthropic/claude-opus-5.5", "deepseek/deepseek-v4.1-flash", "qwen/qwen3.8-27b",
                    "anthropic/claude-haiku-5.5", None, None])
    seen, said = [], []
    asked = iter(["", "n", ""])                                         # the list: yes; the three: no, then yes

    def picker(p):
        seen.append((p.title, p.current))
        return next(answers)
    assert model_picker.main([], root=root, ask=lambda _q: next(asked), say=said.append, fetch=lambda *a: RAW,
                             picker=picker) == 0
    assert seen[3:] == [("Agents", "anthropic/claude-opus-5.5"), ("Prover", "deepseek/deepseek-v4.1-flash"),
                        ("Critic", "qwen/qwen3.8-27b")]
    shown = said[said.index("The models selected:") + 1: said.index("The models selected:") + 4]
    assert shown[0].split() == ["Agents:", "anthropic/claude-opus-5.5", "$5.00/25.00", "per", "million", "tokens", "in/out"]
    agents = load_config(root)["agents"]
    assert role_config(agents, "genius")["model"] == "anthropic/claude-haiku-5.5"
    assert role_config(agents, "critic")["model"] == "qwen/qwen3.8-27b"


ANTHROPIC_LIST = {"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "type": "model"},
                           {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5", "type": "model"},
                           {"id": "claude-sonnet-9", "display_name": "Claude Sonnet 9", "type": "model"}]}
# written for these tests in the shape of the services' own pages: a heading, then tables with their columns named
ANTHROPIC_PAGE = """# Pricing

## Model pricing

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Claude Opus 5.5 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |
| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |
| Claude Haiku 5.5 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |

## Batch processing

| Model | Batch input | Batch output |
| ----- | ----- | ----- |
| Claude Opus 5.5 | $2 / MTok | $10 / MTok |
"""
OPENAI_PAGE = """### Standard pricing data

| Model | Short context input | Short context output | Short context cached input | Long context input | Long context output |
| --- | --- | --- | --- | --- | --- |
| gpt-5.5 (<272K context length) | $5.00 | $30.00 | $0.50 | $10.00 | $45.00 |
| gpt-5.4-pro (<272K context length) | $30.00 | $180.00 | - | $60.00 | $270.00 |

| Model | Input | Output | Cached input |
| --- | --- | --- | --- |
| gpt-5.4-mini | $0.75 | $4.50 | $0.075 |
| [gpt-5.2](https://example.org/gpt-5.2) | $1.75 | $14.00 | $0.175 |

### Batch pricing data

| Model | Input | Output |
| --- | --- | --- |
| gpt-5.4-mini | $0.375 | $2.25 |
"""


def test_a_price_page_s_standard_table_by_its_columns_names():
    a = catalogue.page_prices(ANTHROPIC_PAGE, "Model pricing")
    assert a == {"claude opus 5.5": (4.0, 20.0), "claude haiku 5.5": (0.10, 0.50)}     # the first tier; no batch prices
    o = catalogue.page_prices(OPENAI_PAGE, "Standard pricing data")
    assert o == {"gpt-5.5": (5.0, 30.0), "gpt-5.4-pro": (30.0, 180.0), "gpt-5.4-mini": (0.75, 4.5), "gpt-5.2": (1.75, 14.0)}
    assert catalogue.page_prices(OPENAI_PAGE, "No such section") == {}


def test_rows_take_the_page_s_prices_by_id_or_by_name():
    rows = catalogue.trim(ANTHROPIC_LIST)
    got = {r["id"]: (r["in"], r["out"]) for r in catalogue.with_page_prices(rows, catalogue.page_prices(ANTHROPIC_PAGE, "Model pricing"))}
    assert got == {"claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.1, 0.5), "claude-sonnet-9": (None, None)}
    rows = catalogue.trim({"data": [{"id": "gpt-5.4-mini-2026-03-05"}, {"id": "gpt-5.5"}]})
    got = {r["id"]: r["in"] for r in catalogue.with_page_prices(rows, catalogue.page_prices(OPENAI_PAGE, "Standard pricing data"))}
    assert got == {"gpt-5.4-mini-2026-03-05": 0.75, "gpt-5.5": 5.0}


def anthropic_root(tmp_path) -> Path:
    (tmp_path / "key").write_text("sk-test\n")
    local = re.sub(r'(?m)^api_key_file = .*$', f'api_key_file = "{tmp_path / "key"}"', install.basic_config("anthropic", Path("/m")))
    return install_root(tmp_path, local)


def test_anthropic_s_prices_come_from_its_page_are_shown_and_saved_for_the_meter(tmp_path):
    root = anthropic_root(tmp_path)
    said, pages = [], []
    answers = iter(["claude-opus-5-5", "claude-haiku-5-5", "claude-haiku-5-5"])
    shown = []

    def picker(p):
        shown.append({r["id"]: (r["in"], r["out"]) for r in p.rows})
        return next(answers)
    assert model_picker.main([], root=root, ask=lambda _q: "", say=said.append, fetch=lambda *a: ANTHROPIC_LIST,
                             fetch_page=lambda u: pages.append(u) or ANTHROPIC_PAGE, picker=picker) == 0
    assert pages == [catalogue.PRICE_PAGES["anthropic"][0]]
    assert any(f"Its prices are read from {pages[0]}" in s for s in said)                # said before the yes
    assert shown[0]["claude-opus-5-5"] == (4.0, 20.0)
    cfg = load_config(root)
    assert cfg["upstream"]["anthropic"]["prices"] == {"claude-opus-5-5": [4.0, 20.0], "claude-haiku-5-5": [0.1, 0.5]}
    from proxy.upstreams import Upstream
    up = Upstream("anthropic", "https://api.anthropic.com/v1", kind="anthropic", prices=cfg["upstream"]["anthropic"]["prices"])
    assert up.stated_price("claude-opus-5-5") == (4e-6, 20e-6)                           # what the meter charges


def test_a_model_without_a_price_is_asked_for_one_until_two_numbers_come(tmp_path):
    root = anthropic_root(tmp_path)
    said = []
    asked = iter(["", "", "a lot", "$3 / $15"])                          # the list; the three; then the price, twice

    def down(url):
        raise OSError("unreachable")
    answers = iter(["claude-sonnet-9"] * 3)                             # one model for all three: its price asked once
    assert model_picker.main([], root=root, ask=lambda _q: next(asked), say=said.append, fetch=lambda *a: ANTHROPIC_LIST,
                             fetch_page=down, picker=lambda p: next(answers)) == 0
    assert any("could not be read" in s for s in said) and any("Type two numbers" in s for s in said)
    prices = load_config(root)["upstream"]["anthropic"]["prices"]
    assert prices["claude-sonnet-9"] == [3.0, 15.0]


def test_a_price_page_that_has_changed_is_said_and_its_prices_are_asked_for(tmp_path):
    """The page comes, but its section has another name: setup says the page may have changed, and asks."""
    root = anthropic_root(tmp_path)
    said = []
    asked = iter(["", "", "4 20", "0.1 0.5"])
    answers = iter(["claude-opus-5-5", "claude-haiku-5-5", "claude-haiku-5-5"])
    moved = ANTHROPIC_PAGE.replace("## Model pricing", "## Prices per model")
    assert model_picker.main([], root=root, ask=lambda _q: next(asked), say=said.append, fetch=lambda *a: ANTHROPIC_LIST,
                             fetch_page=lambda u: moved, picker=lambda p: next(answers)) == 0
    assert any("No prices could be read from" in s and "the page may have changed" in s for s in said)
    assert load_config(root)["upstream"]["anthropic"]["prices"] == {"claude-opus-5-5": [4.0, 20.0],
                                                                     "claude-haiku-5-5": [0.1, 0.5]}


def test_set_keys_writes_a_list_and_a_key_that_needs_quotes():
    out = install.set_keys("[upstream.openai]\nurl = \"x\"\n", {"upstream.openai.prices": {"gpt-5.5": [5.0, 30.0]}})
    assert tomllib.loads(out)["upstream"]["openai"]["prices"] == {"gpt-5.5": [5.0, 30.0]}
    again = install.set_keys(out, {"upstream.openai.prices": {"gpt-5.5": [6.0, 31.0]}})
    assert again.count("gpt-5.5") == 1 and tomllib.loads(again)["upstream"]["openai"]["prices"]["gpt-5.5"] == [6.0, 31.0]


def test_models_checks_the_speech_model_after_saying_so_and_setup_can_leave_it_out(tmp_path):
    key = tmp_path / "key"
    key.write_text("k\n")
    root = install_root(tmp_path, install.basic_config("openai", Path("/m"), key_file=str(key)))
    said, checked = [], []
    check = lambda url, kind, k, models: checked.append(models) or ("gpt-transcribe", "")
    raw = {"data": [{"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra"}]}
    assert model_picker.main([], root=root, ask=lambda _q: "n", say=said.append, check_speech=check) == 0
    assert "second of silence" in said[0] and "/audio/transcriptions" in said[0] and checked == []   # said before the yes
    assert model_picker.main([], root=root, ask=lambda _q: "y", say=said.append, fetch=lambda *a: raw,
                             fetch_page=lambda u: "", picker=lambda p: None, check_speech=check) == 0
    assert checked == [["openai/gpt-transcribe", "gpt-transcribe"]]
    assert "speech: openai transcribes with gpt-transcribe (api.openai.com)" in said
    assert load_config(root)["speech"]["model"] == "gpt-transcribe"
    said.clear()
    assert model_picker.main(["--no-speech"], root=root, ask=lambda _q: "y", say=said.append, fetch=lambda *a: raw,
                             fetch_page=lambda u: "", picker=lambda p: None,
                             check_speech=lambda *a: pytest.fail("setup has just checked")) == 0
    assert "silence" not in said[0]
