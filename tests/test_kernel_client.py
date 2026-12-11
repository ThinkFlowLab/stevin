"""agents/kernel_client.KernelClient against the fake kernel service: a kernel that has never seen a challenge (the
workspace's own, standing in for a server) is given it from the signed statement and asked again."""

from aiohttp.test_utils import TestServer

from agents.kernel_client import KernelClient, held_by_other, own_name, sha16
from tests.fake_agents import fake_kernel_app

CH = "import Mathlib\n\ntheorem claim_t (x : ℕ) : x = x := by\n  sorry\n"
SOL = "import Mathlib\n\ntheorem claim_t (x : ℕ) : x = x := by\n  rfl\n"


async def test_certify_freezes_a_missing_challenge_from_the_signed_text_and_asks_again():
    async with TestServer(fake_kernel_app()) as srv:
        k = KernelClient(str(srv.make_url("")))
        refused = await k.certify("CT", SOL, ["claim_t"])
        assert refused["accepted"] is False and "404" in refused["log"], "without the signed text a missing challenge stays a refusal"
        ok = await k.certify("CT", SOL, ["claim_t"], challenge=CH)
        assert ok["accepted"] is True
        again = await k.certify("CT", SOL, ["claim_t"], challenge=CH)
        assert again["accepted"] is True, "a challenge already frozen is used as it is"


async def test_a_name_held_by_another_text_is_certified_under_a_name_of_the_statement_s_own():
    """A statement named by one kernel and certified by another that holds the name with another text (a page
    replayed, restored or imported; a kernel two installations share): before, every proof of it was refused
    against the other text, with no end. Now its text is frozen under a name made from it, and graded there."""
    async with TestServer(fake_kernel_app()) as srv:
        k = KernelClient(str(srv.make_url("")))
        other = CH.replace("x = x", "x + 0 = x")
        status, _ = await k.add_challenge("CT", other)
        assert status == 200
        ok = await k.certify("CT", SOL, ["claim_t"], challenge=CH)
        assert ok["accepted"] is True, ok
        assert ok["env"]["challengeSha"] == sha16(CH.rstrip() + "\n"), "graded against the signed text, not the other"
        name, status, d = await k.frozen_as("CT", CH)
        assert name == own_name("CT", CH) and name != "CT" and status == 409, "found again under the same name"
        assert (await k.frozen_as("CT", other))[0] == "CT", "the text the name holds keeps it"
        assert own_name("CT", other) != own_name("CT", CH)


def test_a_409_that_says_no_text_counts_as_the_same_text():
    """An older kernel's 409 says nothing of the text: taken as before, and `other_challenge` still refuses a
    certificate of another text."""
    assert held_by_other(409, {"error": "frozen"}, CH) is False
    assert held_by_other(409, {"challengeSha": sha16(CH.rstrip() + "\n")}, CH) is False
    assert held_by_other(409, {"challengeSha": "0" * 16}, CH) is True
    assert held_by_other(200, {"challengeSha": "0" * 16}, CH) is False


async def test_the_signature_freezes_a_statement_whose_name_holds_another_text_under_its_own(monkeypatch):
    """The server's freeze at the signature (R-14) sees the other text at once, freezes the signed one under the name
    the certificate check will look for, and says so in the row's `ready`."""
    from server import app as srv
    async with TestServer(fake_kernel_app()) as kern:
        url = str(kern.make_url("")).rstrip("/")
        k = KernelClient(url)
        await k.add_challenge("CT", CH.replace("x = x", "x + 0 = x"))

        async def kernel(app):
            return url

        async def quiet(*a, **kw):
            return None
        monkeypatch.setattr(srv, "current_kernel", kernel)
        monkeypatch.setattr(srv, "push_margin", quiet)
        monkeypatch.setattr(srv, "broadcast", quiet)

        class Store:
            events = [{"type": "statement", "id": "st-1", "name": "CT", "lean": CH, "theorem": "claim_t"}]
            def append(self, ev):
                self.events.append(ev)
                return len(self.events)
        store = Store()
        await srv.on_signature({"kernel_cfg": {}, "pages": {}}, store,
                               {"board": "b", "page": "1", "claimId": "c1", "statementId": "st-1"})
        ready = store.events[-1]
        assert ready["status"] == "ready" and "a name of its own" in ready["note"], ready
        assert (await k.frozen_as("CT", CH)) [:2] == (own_name("CT", CH), 409), "frozen where the certificate looks"
        assert (await k.certify("CT", SOL, ["claim_t"], challenge=CH))["accepted"] is True
