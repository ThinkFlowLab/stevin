"""The client's certificate check (`KernelClient.certify`): a check that was cut is no verdict and is asked once more with the
checker's kernels one at a time (R-272). No network, no Lean."""

import pytest

from agents.kernel_client import KernelClient

CUT = {"accepted": False, "steps": [{"name": "build_solution", "ok": False, "detail": "timeout after 525 s"}], "seconds": {"comparator": 525.0},
       "failure": {"kind": "runtime", "site": None, "message": "timeout after 525 s"}, "memory_gib": 7.0}
OK = {"accepted": True, "steps": [], "seconds": {"comparator": 60.0}, "failure": None, "memory_gib": 7.0}
REFUSED = {"accepted": False, "steps": [{"name": "statement_match", "ok": False, "detail": "differs"}], "seconds": {}, "failure": None}


def client(*answers):
    k = KernelClient("http://kernel.invalid", headers={})
    k.asked = []
    left = list(answers)

    async def post(path, body):
        k.asked.append(body)
        return left.pop(0)
    k._post = post
    return k


@pytest.mark.parametrize("second,verdict", [(OK, True), (REFUSED, False)])
async def test_a_check_that_was_cut_is_asked_again_one_kernel_at_a_time_and_that_answer_counts(second, verdict):
    k = client((200, CUT), (200, second))
    d = await k.certify("C", "theorem t : True := trivial", ["t"], timeout_s=300, background=True)
    assert d["accepted"] is verdict and "noVerdict" not in d and [t["message"] for t in d["tries"]] == ["timeout after 525 s"]
    first, again = k.asked
    assert "one_at_a_time" not in first and again == {**first, "one_at_a_time": True}, "the same check, queued in the background again"


async def test_a_check_cut_twice_has_no_verdict_and_a_refusal_is_not_asked_twice():
    k = client((200, CUT), (200, CUT))
    d = await k.certify("C", "x", ["t"])
    assert d["noVerdict"] and not d["accepted"] and len(d["tries"]) == 2 and d["memory_gib"] == 7.0 and len(k.asked) == 2
    k = client((200, REFUSED))
    d = await k.certify("C", "x", ["t"])
    assert "noVerdict" not in d and "tries" not in d and len(k.asked) == 1


async def test_a_kernel_service_that_answers_no_check_gives_no_verdict():
    d = await client((500, {"error": "boom"})).certify("C", "x", ["t"])
    assert d["noVerdict"] and d["failure"]["kind"] == "service" and not d["accepted"]
