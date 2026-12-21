"""agents/llm.py Recording and Replaying: a run's model calls kept, then served again without a host, each to the
request it answered; and agents/kernel_client.WithRepl, the job named on every compile."""
import asyncio

from agents.kernel_client import WithRepl, given_back
from agents.llm import FakeLLM, Ledger, Recording, Replaying


def msgs(system: str, user: str, *more: str) -> list[dict]:
    return [{"role": "system", "content": system}, {"role": "user", "content": user},
            *({"role": "assistant" if i % 2 == 0 else "user", "content": m} for i, m in enumerate(more))]


def test_a_replay_serves_each_request_the_reply_it_had_even_where_a_prompt_names_another_id(tmp_path):
    path = tmp_path / "calls.jsonl"
    fake = FakeLLM([{"match": "row", "reply": "the row's file"}, {"match": "negation", "reply": "the negation's file"}], Ledger())
    rec = Recording(fake, path, "prover")

    async def record():
        # the proof search's and the negation's turns interleave as the clock had it
        await rec.chat(msgs("rules", "search 17: the row"), tag="prover")
        await rec.chat(msgs("rules", "search 18: the negation"), tag="prover")
    asyncio.run(record())
    import json
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rep = Replaying(fake, rows, "prover", Ledger(), latency_s=0, tok_s=1e9)

    async def replay():
        # another order, and the searches' ids are new: each still gets its own reply
        a = await rep.chat(msgs("rules", "search 41: the negation"), tag="prover")
        b = await rep.chat(msgs("rules", "search 42: the row"), tag="prover")
        c = await rep.chat(msgs("rules", "search 43: the row"), tag="prover")
        return a, b, c
    a, b, c = asyncio.run(replay())
    assert (a["content"], b["content"]) == ("the negation's file", "the row's file")
    assert a["provider"] == "replay" and c.get("error") and rep.missing == 1, "a call with no reply left fails as a host's would"


class Kernel:
    takes_session = True

    def __init__(self):
        self.kw = []

    async def compile(self, source, names=None, **kw):
        self.kw.append(kw)
        return {"ok": True}

    async def add_challenge(self, name, source, **kw):
        self.kw.append({"freeze": name, **kw})
        return 200, {"built": True}


class OldKernel(Kernel):
    takes_session = False


def test_every_compile_of_a_job_names_the_job_but_one_with_stub_modules():
    k, old = Kernel(), OldKernel()

    async def go():
        await WithRepl(k, "j1").compile("import Mathlib", [])
        await WithRepl(k, "j1").compile("import Mathlib", [], modules={"Parts.A.B": "x"}, key="k")
        await WithRepl(old, "j1").compile("import Mathlib", [])
    asyncio.run(go())
    assert [kw.get("session") for kw in k.kw] == ["j1", None]
    assert old.kw == [{}], "a kernel that takes no session is asked as before"


def test_a_jobs_wait_for_a_repl_is_said_once_and_its_end_gives_the_repl_back():
    said, released = [], []

    class Busy(Kernel):
        async def compile(self, source, names=None, *, session=None, waiting=None, **kw):
            for why in ("another job is using it", "another job is using it", None):
                await waiting(why)
            return {"ok": True}

        async def certify(self, *args, session=None, **kw):
            return {"session": session}

        async def repls(self, **body):
            released.append(body)

    async def go():
        async def say(why):
            said.append(why)
        job = WithRepl(Busy(), "j1", say)
        step = WithRepl(job, "j1", job._waiting)            # a plan's step, inside its row's job
        await step.compile("import Mathlib", [])
        assert (await step.certify("C", "s", ["t"])) == {"session": "j1"}
        job.done()
        idle = WithRepl(Busy(), "j2", say)
        idle.done()
        await given_back()
    asyncio.run(go())
    assert said == ["another job is using it", None]
    assert released == [{"release": "j1"}], "a job that compiled nothing has none to give back"



def test_a_jobs_freeze_names_the_job_too():
    k, old = Kernel(), OldKernel()
    job = WithRepl(k, "j1")
    asyncio.run(job.add_challenge("CFooV1", "import Mathlib"))
    asyncio.run(WithRepl(old, "j1").add_challenge("CFooV1", "import Mathlib"))
    assert [(kw["freeze"], kw["session"], callable(kw["waiting"])) for kw in k.kw] == [("CFooV1", "j1", True)]
    assert job.used, "a job that froze has a REPL to give back"
    assert old.kw == [{"freeze": "CFooV1"}], "a kernel that takes no session is asked as before"
