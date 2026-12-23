"""What the Critic's breakdown call is given for a proof put together from parts (doc/spec/5-agents/critic-and-attack.md,
the Calls table): the accepted file once and the steps as the page states them, never each part's own text, so a plan
whose toolkit was extended many times is not a prompt many times its proof; and a provider's refusal says why."""
import asyncio
import json

from agents import critic, leanfile, llm
from agents.leanfile import Decl, Part


class Bus:
    def __init__(self, events, fail=False):
        self._events, self.fail, self.appended = events, fail, []

    async def events(self):
        if self.fail:
            raise ConnectionError("the page's log was not read")
        return self._events

    async def append(self, ev):
        self.appended.append(ev)
        return ev


class Model:
    def __init__(self):
        self.messages = None

    async def chat(self, messages, **kw):
        self.messages = messages
        return {"content": "The proof adds.", "model": "m", "seconds": 1.0}


def _cert(n_copies):
    """A plan's toolkit recorded at each of its `n_copies` extensions, each copy holding the one before, then one step
    and the row; the file holds each declaration once."""
    tk, parts = [], []
    for k in range(n_copies):
        tk = tk + [Decl(f"c_tk_{k}", "declaration", f"theorem c_tk_{k} : ({k} : ℕ) + 0 = {k} := rfl -- " + "x" * 200)]
        parts.append(Part("", list(tk)))
    parts += [Part("c_s1", [Decl("c_s1", "declaration", "theorem c_s1 : (1 : ℕ) + 1 = 2 := rfl")]),
              Part("c", [Decl("c", "declaration", "theorem c : (1 : ℕ) + 1 = 2 := c_s1")])]
    solution = "import Mathlib\nnamespace Page\n" + "\n".join(d.text for d in tk) + "\ntheorem c_s1 : (1 : ℕ) + 1 = 2 := rfl\ntheorem c : (1 : ℕ) + 1 = 2 := c_s1\nend Page\n"
    return {"id": "ce-1", "claimId": "c1", "solution": solution, "parts": [p.as_dict() for p in parts], "axioms": {}}


STEPS = [{"type": "subgoal", "claimId": "c1", "node": "n1", "item": "s1", "title": "One and one", "theorem": "c_s1",
          "state": "closed", "readback": "$1+1=2$."}]
CLAIM, STATEMENT = {"id": "c1", "prose": "One and one make two."}, {"theorem": "c"}


def test_a_toolkit_extended_fifty_times_is_given_once_with_the_file_and_the_steps():
    cert = _cert(50)
    parts_text = sum(len(leanfile.render_part(Part.from_dict(p))) for p in cert["parts"])
    bus, model = Bus(STEPS), Model()
    got = asyncio.run(critic.breakdown(bus, model, CLAIM, STATEMENT, cert, log=lambda *_: None))
    user = model.messages[1]["content"]
    assert got and bus.appended[0]["text"] == "The proof adds."
    assert user.count(cert["solution"].strip()) == 1 and user.count("theorem c_tk_0 ") == 1
    assert "- s1 One and one (`c_s1`): $1+1=2$." in user
    assert len(user) < 2 * len(cert["solution"]) < parts_text / 10, (len(user), len(cert["solution"]), parts_text)
    helpers = bus.appended[0]["helpers"]
    assert sorted(helpers) == sorted(f"c_tk_{k}" for k in range(50)), "each toolkit lemma once"


def test_a_page_whose_steps_cannot_be_read_still_has_its_breakdown_from_the_file():
    said = []
    bus, model = Bus([], fail=True), Model()
    assert asyncio.run(critic.breakdown(bus, model, CLAIM, STATEMENT, _cert(2), log=said.append))
    assert "Its steps" not in model.messages[1]["content"] and "the page's steps not read" in said[0]


def test_a_provider_s_refusal_says_the_provider_s_own_reason():
    body = json.dumps({"error": {"message": "Provider returned error", "code": 400, "metadata": {
        "provider_name": "Anthropic",
        "raw": json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                      "message": "prompt is too long: 1012345 tokens > 1000000 maximum"}})}}})
    assert llm.upstream_message(body) == ("Provider returned error (Anthropic: prompt is too long: 1012345 tokens > "
                                          "1000000 maximum)")
    raw_text = json.dumps({"error": {"message": "Provider returned error", "metadata": {"raw": "upstream timed out"}}})
    assert llm.upstream_message(raw_text) == "Provider returned error (the provider: upstream timed out)"
    assert llm.upstream_message(json.dumps({"error": {"message": "No endpoints found"}})) == "No endpoints found"
    assert llm.upstream_message("<html>bad gateway</html>") == "<html>bad gateway</html>"


def test_a_proof_by_computation_is_explained_in_two_sentences_without_sections():
    """A trivial claim's proof (R-293) or a decided statement's (R-70) is a computation: the Critic is asked for two
    sentences, not the shape, helpers, Mathlib and axioms of an argument there is none of; a searched proof still is."""
    asked = {}
    for name, extra in [("trivial", {"trivial": True}), ("decided", {"decided": "decide +kernel"}), ("searched", {})]:
        model = Model()
        cert = {"id": "ce-1", "claimId": "c1", "solution": "theorem c : (1 : ℕ) + 1 = 2 := by\n  rfl\n", "axioms": {}, **extra}
        asyncio.run(critic.breakdown(Bus([]), model, CLAIM, STATEMENT, cert, log=lambda *_: None))
        asked[name] = model.messages
    for name in ("trivial", "decided"):
        assert "at most two sentences" in asked[name][0]["content"] and "helper lemmas" not in asked[name][0]["content"], name
        assert "This proof was not searched for" in asked[name][1]["content"], name
    assert "stated as trivial" in asked["trivial"][1]["content"] and "`decide +kernel`" in asked["decided"][1]["content"]
    assert "helper lemmas" in asked["searched"][0]["content"] and "not searched" not in asked["searched"][1]["content"]
