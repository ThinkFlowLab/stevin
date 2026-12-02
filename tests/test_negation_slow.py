"""The negation as `¬ (type_of% @T)` against the real kernel (server/negation.py): frozen as a challenge, a proof of it
certified by the certificate check; a proof that leans on the signed theorem's `sorry`, and a solution that restates
the signed theorem to make its negation easy, refused. The statement has a universe list on its name, which a
derivation cut from the text cannot read."""
import uuid

import pytest

from server.negation import negation
from tests.test_kernel_page import _ready, client  # noqa: F401  (the fixture)

pytestmark = pytest.mark.slow

if not _ready():
    pytest.skip("Lean project or comparator not built; run kernel/tools/setup.sh", allow_module_level=True)

STMT = ("import Mathlib\n\nnamespace Page\n\n-- the statement\n"
        "theorem claim_f.{u} (A : Type u) (a b : A) : a = b := by sorry\n\nend Page\n")
PROOF = ("intro h\n  have := congrArg ULift.down (h (ULift Bool) ⟨true⟩ ⟨false⟩)\n  exact Bool.noConfusion this")


async def certify(client, name, solution):  # noqa: F811
    r = await client.post("/certify", json={"name": name, "solution_source": solution, "theorem_names": ["claim_f_neg"]})
    return await r.json()


async def test_the_negation_of_a_universe_polymorphic_statement_is_certified_and_cannot_be_cheated(client):  # noqa: F811
    neg = negation(STMT, "claim_f")
    assert "theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  sorry" in neg and neg.rstrip().endswith("end Page")
    name = f"CNegT{uuid.uuid4().hex[:8].upper()}"
    r = await client.post("/challenges", json={"name": name, "source": neg})
    assert (await r.json())["built"]
    good = await certify(client, name, neg.replace("theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  sorry",
                                                  "theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  " + PROOF))
    assert good["accepted"], good["steps"]
    leaning = await certify(client, name, neg.replace(
        "theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  sorry",
        "theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  intro _\n  exact absurd (claim_f.{0} Bool true false) (by decide)"))
    assert not leaning["accepted"], "a proof resting on the signed theorem's sorry"
    restated = await certify(client, name, neg.replace("(A : Type u) (a b : A) : a = b := by sorry", ": False := by sorry")
                             .replace("theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  sorry",
                                      "theorem claim_f_neg : ¬ (type_of% @claim_f) := by\n  exact fun h => h"))
    assert not restated["accepted"], "a solution that restates the signed theorem states another negation"
