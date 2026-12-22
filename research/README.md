# The research loop

The loop of the research task (R-277 in `doc/spec/5-agents/librarian.md`): LangChain's
[Deep Agents](https://github.com/langchain-ai/deepagents), with the prompts and the sub-agent of its `deep_research`
example (`prompts.py`, MIT, `prompts.LICENSE`) and a section of Stevin's own.

It is an optional, experimental part of Stevin, in a uv project of its own so that Deep Agents and LangChain never enter
the workspace's environment: `./stevinctl setup research` makes `research/.venv` from `uv.lock` here (a download of about 30 MB, about 150 MB on disk),
and `./stevinctl setup` (which `./stevinctl update` runs) keeps it in step where it exists. The basic install, the WSL
image and the hosted accounts do not install it.

The driver (`agents/research.py`) runs `loop.py` with `unshare -rn`, in a network namespace with no interface, with a
minimal environment and no key. Its one way out is a Unix socket the driver serves: its model calls go to the driver's
relay, counted on the row under the daily limit and the hold, and its tools are the driver's MCP endpoint (search
through the search adapter, pages through the research fetch route, the Librarian's shelf, the Genius, the Formaliser's
comparison, the sandbox). It writes its report as one JSON line on stdout.

Tests: `tests/test_research_loop_slow.py` (the real loop, confined, against a scripted model), and
`tests/test_research_task.py` with a stand-in.
