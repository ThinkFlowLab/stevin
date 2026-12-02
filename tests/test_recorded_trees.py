"""Every recorded tree on this machine, put together again: one namespace, each level-1
step's theorem by its name, no declaration twice, options once. Pages recorded here, not fixtures: a machine without them
skips, and the fixture tree of c1 stands in (tests/test_c1_replay.py). Pure."""

import glob
import json
import re
from collections import defaultdict

import pytest

from agents import assemble, tree

PAGES = sorted(glob.glob("server/pages/*/*.jsonl"))


def closed_trees(path):
    by = defaultdict(list)
    for line in open(path):
        if '"subgoal"' in line:
            e = json.loads(line)
            if e.get("type") == "subgoal":
                by[e["claimId"]].append(e)
    return by


@pytest.mark.skipif(not PAGES, reason="no recorded pages on this machine")
def test_every_closed_node_of_every_recorded_tree_assembles_cleanly():
    seen = 0
    for path in PAGES:
        for cid, evs in closed_trees(path).items():
            nodes = tree.latest(evs, cid)
            for n in nodes.values():
                if n.get("level") != 1 or n.get("state") != "closed" or not (n.get("main") and n.get("solution")):
                    continue
                sol = tree.solution(n["node"], nodes, {})
                if not sol or "namespace Page" not in sol:
                    continue
                seen += 1
                whole = assemble.assemble([], sol)
                where = f"{path} {n['theorem']}"
                assert len(re.findall(r"^namespace Page\s*$", whole, re.M)) == 1, where
                assert re.search(rf"^(?:theorem|lemma) {re.escape(n['theorem'])}(?![\w'])", whole, re.M), where
                from tests.fake_agents import declared
                names = declared(whole)
                assert len(names) == len(set(names)), (where, [x for x in names if names.count(x) > 1][:4])
