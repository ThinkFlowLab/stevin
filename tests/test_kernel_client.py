"""agents/kernel_client.KernelClient against the fake kernel service: a kernel that has never seen a challenge (the
workspace's own, standing in for a server) is given it from the signed statement and asked again."""

from aiohttp.test_utils import TestServer

from agents.kernel_client import KernelClient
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
