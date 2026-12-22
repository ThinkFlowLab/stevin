"""The page's record, declared: every event type, what it means, who may write it, and the fields it must carry.

The record of a page is an append-only log of events (R-34, `doc/spec/6-runtime/the-record.md`), and this is the one
place its event types are declared (R-238). `store.validate` reads it: an unknown type is refused, and an event
lacking a declared field, or carrying it with the wrong kind of value, is refused after the type's own rules. The
WebSocket handler reads `writers`: a socket writes only the types declared for it (R-239); what the server writes
itself is never sent from a socket. A program that is a client of the workspace (`server/external.py`) is a writer
class of its own, `external`: it writes only the types declared for it, over its own routes, and each of its events
says so (`via: "external"` and the program's name in `client`). `scripts/records.py schema` writes the table of `the-record.md` from this file,
and `scripts/records.py check` refuses a table out of step with it.

Standard library only, and no import from the rest of the workspace, so that the records script can read it by path.

Every event carries `id` (a non-empty string) and `type`; the server adds `seq` and `ts` when it logs it. `author`,
`board`, `page` and the writer's clock `t0` are carried by convention and not checked here. The rules beyond presence
and kind (an enumeration, a cap, one field depending on another) are the type's own, in `store.validate` and the
modules it calls.
"""
from __future__ import annotations

from dataclasses import dataclass

BROWSER, AGENTS, SERVER, EXTERNAL = "browser", "agents", "server", "external"
KINDS = {"str": str, "int": int, "num": (int, float), "bool": bool, "list": list, "dict": dict}


@dataclass(frozen=True)
class EventType:
    name: str
    meaning: str                          # one sentence: what the event records
    writers: tuple[str, ...]              # browser: the mathematician's page; agents: the driver's socket; server: itself;
                                          # external: a program that is a client, over its routes
    fields: tuple[str, ...] = ()          # "name:kind", each required; kinds are KINDS' keys
    rules: tuple[int, ...] = ()           # the requirements that govern it
    row: bool = False                     # it belongs to a row: it carries the row's `claimId`

    def required(self) -> list[tuple[str, str]]:
        return [tuple(f.split(":", 1)) for f in self.fields]


def _e(name, meaning, writers, fields="", rules=(), row=False) -> EventType:
    return EventType(name, meaning, tuple(writers), tuple(fields.split()), tuple(rules), row)


B, A, S, X = (BROWSER,), (AGENTS,), (SERVER,), (EXTERNAL,)

SCHEMA: dict[str, EventType] = {e.name: e for e in (
    # --- the ink ---------------------------------------------------------------------------------------------------
    _e("stroke", "A stroke of the pen as drawn, with its points, colour and look; a straightened one keeps what was drawn.",
       B, "points:list", (34,)),
    _e("erase", "Strokes taken out by the eraser; the log keeps them and a restore brings them back.",
       B, "strokeIds:list", (34,)),
    _e("restore", "Erased strokes brought back.", B, "strokeIds:list", (34,)),
    _e("lasso", "A region drawn around ink, which the Conjecturer reads.", B, "strokeIds:list polygon:list", (9, 29)),
    _e("recognition", "What a region's ink was read as: its writing and any drawing described.",
       A + S, "strokeIds:list kind:str", (29, 101)),
    _e("move", "Ink moved, with the regions that lie wholly in it.", B, "lassoId:str strokeIds:list dx:num dy:num", (34,)),
    _e("recolour", "Lassoed ink given another of the palette's colours.", B, "strokeIds:list colour:str", (34,)),
    _e("text", "Typed text, laid out by the server as ink in the page's hand; an agent's (the Chair's ask) and a program's are a row with no ink.",
       B + A + S + X, "", (83, 101, 259)),
    _e("typeset", "Typed text or a copied formula on the sheet, laid out by the page as outlines and logged with its source; the mathematician's only.",
       B, "source:str x:num y:num size:num outline:dict engine:str", (99, 101)),
    _e("mask", "A stroke of the eraser over a typeset object: what it touches is taken out of the drawing; erased and restored by its id.",
       B, "target:str points:list width:num", (99,)),
    _e("figure", "A plot or a diagram an agent drew, placed by the server as ink in the mathematician's last view.",
       A, "claimId:str kind:str caption:str", (83,), row=False),
    _e("view", "Where the mathematician looks, in page pixels; a figure is placed in the last one.",
       B, "x0:num y0:num x1:num y1:num"),
    _e("timing", "The page's own clocks (the pen's latency, a lasso to its reading), kept for the record and not folded.",
       B, "kind:str", (21,)),
    # --- rows and the margin -----------------------------------------------------------------------------------------
    _e("claim", "A row: a claim, question, example, note, definition, assumption or diagram, standing on its ink.",
       B + A + S, "strokeIds:list prose:str short:str", (9,)),
    _e("forget", "A row, a region, a paper or a section set aside; the log keeps everything behind it.", B + S, rules=(281,)),
    _e("unforget", "A forgotten row or paper, or a removed section, brought back with all its records.", B + S, rules=(281,)),
    _e("order", "The margin's rows in the mathematician's order.", B, "rows:list"),
    _e("section", "A margin section the Chair wrote when asked: a title, its rows in order, its text between; or an editing note not applied, and why.",
       A, "", (279, 280, 282)),
    _e("question", "A question whose answers form a fixed set, asked as tap choices.", A, "text:str options:list", (31,), row=True),
    _e("answer", "The choice tapped on a question of tap choices.", B + A, "questionId:str choice:int", (31,)),
    _e("request", "A tap on a row's verb, or the Stop of the job it started; the server's beside a question the Chair wrote.", B + A + S + X, "verb:str", (48, 259), row=True),
    _e("progress", "An agent's note on the work of a job, with what it has cost; the last one of a job ends it.",
       A + S, "agent:str text:str", (21, 76), row=True),
    _e("cancel", "A job stopped by a second tap, naming the taps whose work it takes back.",
       A, "lane:str requestIds:list", (48, 202), row=True),
    _e("halt", "All agent work cancelled at a hold (the server's), or a row's Stop (the mathematician's).", B + S, "", (108,)),
    _e("setting", "One of the page's standing settings: the models its agents run on and their effort; a new page's copied from its origin.",
       B + S, "key:str value:str", (94,)),
    _e("told", "What one job was told and pulled, what it cost, and where its calls went.",
       A, "lane:str agent:str status:str told:dict pulled:list calls:int cost:num seconds:num prompt:str", (80,), row=True),
    _e("output", "A tool's reply, a program's output or a proof an agent read, kept whole once under its hash.",
       A, "kind:str text:str"),
    # --- statements, signatures and proofs ---------------------------------------------------------------------------
    _e("statement", "A row's Lean statement with its read-back, or a definition's or an assumption's Lean; frozen by a signature.",
       A + S, "", (10, 11, 12, 13, 14), row=True),
    _e("signature", "The mathematician signs a statement, which freezes it; a scripted run signs from the agents' socket.", B + A + S, "statementId:str signer:str",
       (13, 14), row=True),
    _e("withdraw", "The unsigned statements written on a row since its signed one, taken back by a tap.", B, "", row=True),
    _e("scope", "An assumption row set aside for one claim, or taken back.", B, "", (170,), row=True),
    _e("gap", "The Formaliser's word that Mathlib has nothing to state the claim with.", A, "text:str", (47,), row=True),
    _e("negation", "The negation of a signed statement, derived by code and searched beside it.",
       A, "negationOf:str name:str lean:str theorem:str", row=True),
    _e("agreement", "Whether a second reading of a statement agreed with it; written by no agent today, read in older logs.",
       (), "statementId:str agree:bool how:str", row=True),
    _e("search", "A proof search's state on a row or on a node of its tree.", A + S, "status:str", row=True),
    _e("lemmas", "Mathlib declarations the Lemma retriever found for a statement, and whether one closed it.",
       A, "candidates:list", row=True),
    _e("computed", "A computed proof tried on a signed statement: its steps, SymPy's values, how many code closed.", A, "statementId:str closed:bool", (271,), row=True),
    _e("work", "One change of state of a task of the Formaliser on a row (the search, the negation's, the plan): what it was doing, kept through a Stop.",
       A, "task:str state:str", (291,), row=True),
    _e("offer", "Lean a program offers as a proof of a row's signed statement, by hash and length; its text is in the certificate.",
       X, "statementId:str sha:str", (262,), row=True),
    _e("certificate", "The certificate check's verdict on a proof, part by part, with the environment that graded it.",
       A + S, "statementId:str steps:list", (5, 28, 92, 262, 272), row=True),
    _e("breakdown", "The Critic's readable account of a certified proof.", A, "certificateId:str text:str", (8,), row=True),
    _e("port", "A proved row's proof compiled on today's toolchain, when its certificate names another.",
       A, "certificateId:str toolchain:str compiles:bool", (220,), row=True),
    # --- the tree of hidden steps and plans --------------------------------------------------------------------------
    _e("subgoal", "A node of the tree of hidden steps under a row, at every change of its state.", A, "", (177, 180), row=True),
    _e("select", "One of a row's answers selected as its plan.", B, "", row=True),
    _e("toolkit", "The planner's theorems and tactic macros for a plan's prover.", A, "file:str entries:list", (197,), row=True),
    _e("forecast", "Where a Prove of a plan will most likely end, in money and time; information only.",
       A, "replyId:str verdict:str line:str", row=True),
    # --- the agents' answers -----------------------------------------------------------------------------------------
    _e("reply", "The Genius's or the Critic's answer, ideas, attack or plan on a row, its steps labelled.",
       A, "mode:str outcome:str restated:str short:str steps:list further:list objections:list rounds:int", row=True),
    _e("draft", "The Genius's answer as written, shown unchecked while the Critic's checks run; the reply it names replaces it.",
       A, "replyId:str mode:str outcome:str restated:str short:str steps:list further:list round:int", (56, 233), row=True),
    _e("adopt", "A step or an idea of a reply taken onto the page as a row the server writes.", B + X, "", (259,), row=True),
    _e("evidence", "A program's result in the sandbox: an example, a counterexample re-checked, a value or a plot.",
       A, "purpose:str status:str text:str", row=True),
    _e("lookup", "One search of the Librarian's, with what it found.", A, "service:str query:str hits:list", row=True),
    _e("literature", "What one Literature tap searched and found.",
       A, "requestId:str searched:list found:list", (7, 49), row=True),
    _e("citation", "A verbatim passage with its locator, which states or negates a row.",
       A + S, "paperId:str passage:str polarity:str verified:bool", (7,), row=True),
    _e("reference", "The publication a remembered step names, as a bibliographic service records it.",
       A, "given:dict exists:bool queries:list", (150,), row=True),
    _e("paper", "A paper attached to the page, with its file stored beside it.", S),
    _e("paperState", "How a paper's reading goes.", A + S),
    _e("source", "A URL the mathematician confirmed with a tap on the Chair's proposal, fetched as a source of the page.",
       B, "url:str kind:str", (289,)),
    _e("sourceState", "How a source's fetch goes, and the files kept from it.", S, "sourceId:str state:str", (289,)),
    _e("sourceReview", "A theorem of a Lean source the mathematician confirmed for review with a tap on the Chair's proposal.",
       B, "sourceId:str path:str theorem:str", (290,)),
    _e("reviewState", "How a source's review goes: checked on the kernel, handed off with its reason, or failed.", A,
       "reviewId:str state:str", (290,)),
    # --- the conversation and the report -----------------------------------------------------------------------------
    _e("say", "A message to the Chair, typed, spoken or the help button's question; a tutor page's first one is the server's.",
       B + S, "text:str", (102, 284)),
    _e("chair", "The Chair's reply, or the Critic's reading of one.", A, "text:str", (102, 284)),
    _e("stop", "The mathematician stops the Chair's turn on these messages.", B, "", (110, 284)),
    _e("lesson", "A lesson the Chair proposed, kept by the mathematician's tap; the lesson goes to the installation's store.",
       B, "via:str chairId:str proposal:str"),
    _e("report", "The page written up as a report: asked for, written section by section, stopped or resumed.",
       A + S, "", (139,)),
    # --- a tutor page ------------------------------------------------------------------------------------------------
    _e("page", "A tutor page's kind and its link to the page that motivated it.", S, "", (148,)),
    _e("check", "The record of Check answer on an exercise.", A, "", (148,), row=True),
    _e("hint", "The Genius's hint on an exercise.", A, "", (148,), row=True),
    _e("reveal", "One gap's missing step shown by the mathematician's tap.", B, "", (227,), row=True),
    _e("plan", "The learning plan the tutor's intake recorded, on the syllabus row; each change a new one.", A, "plan:dict", (146,), row=True),
    # --- the page's history and reviews ------------------------------------------------------------------------------
    _e("commit", "A named state of the page's history.", B + A + S, "", (156,)),
    _e("tag", "A name for a commit.", B + A, "", (156,)),
    _e("branch", "A branch of the page's history.", B + A, "", (157,)),
    _e("reset", "The page reset to an earlier commit; what it discarded stays in the log.", B + A, "", (158,)),
    _e("review", "A change of a signed definition, offered, reviewed, accepted or cancelled.", B + A + S, "action:str", (160,)),
    _e("fix", "A tutor page's Fix: the mathematician's tap that starts it, the driver's note that ends it.", B + A, "action:str", (265,)),
    _e("equivalence", "Whether a changed definition says the same as the signed one, by the kernel.", A, "", (160, 162), row=True),
)}

# The writers of a type and the socket that may send it: the server's own are never sent.
SOCKETS = (BROWSER, AGENTS)


def socket_refusal(t: str, is_agent: bool) -> str | None:
    """Why a socket may not send an event of type `t`, or None."""
    e = SCHEMA.get(t)
    who = AGENTS if is_agent else BROWSER
    if e is None or who in e.writers:
        return None
    if not any(w in e.writers for w in SOCKETS):
        return f"a {t} is the server's own record"
    return f"a {t} is the mathematician's tap, not an agent's" if is_agent else f"a {t} is an agent's record, not the mathematician's"


def external_refusal(t: str) -> str | None:
    """Why a program that is a client may not write an event of type `t`, or None."""
    e = SCHEMA.get(t)
    return None if e is not None and EXTERNAL in e.writers else f"a {t} is not a program's to write"


# The names the record's own writers carry as `author` or `proposedBy`, lowercase: the writer classes, the mathematician,
# the eight agents and the roles their models are called in, and the server's own parts. A program never takes one as
# its name (R-259), so that no rule that reads an author takes a program's event for theirs. `tests/test_external.py`
# keeps it in step with the names the code writes.
RESERVED_AUTHORS = frozenset((
    BROWSER, AGENTS, SERVER, EXTERNAL, "mathematician", "workspace", "program", "agent",
    "conjecturer", "formaliser", "lemma-retriever", "retriever", "librarian", "experimenter", "critic", "genius", "chair",
    "prover", "planner", "verifier", "reader", "sage",
    "kernel", "driver", "review", "script", "copy"))


def reserved_author(name: str, person: str | None = None) -> bool:
    """Whether a program's name is one the record's own writers carry, or the name of the person who works here."""
    n = name.strip().lower()
    return n in RESERVED_AUTHORS or bool(person) and n == str(person).strip().lower()


def field_problem(ev: dict) -> str | None:
    """A declared field missing or of the wrong kind, or None."""
    e = SCHEMA.get(ev.get("type"))
    if e is None:
        return None
    for name, kind in e.required():
        v = ev.get(name)
        want = KINDS[kind]
        if v is None or isinstance(v, bool) and kind in ("int", "num") or not isinstance(v, want):
            return f"{e.name} needs {name} ({kind})"
    if e.row and not isinstance(ev.get("claimId"), str):
        return f"{e.name} without claimId"
    return None


TABLE_BEGIN = "<!-- the event types: generated by scripts/records.py schema from server/schema.py; do not edit -->"
TABLE_END = "<!-- end of the event types -->"


def table() -> str:
    """The specification's table of event types, as Markdown."""
    who = {BROWSER: "page", AGENTS: "agents", SERVER: "server", EXTERNAL: "program"}
    out = ["| Type | What it records | Written by | Must carry | Rules |", "|---|---|---|---|---|"]
    for e in sorted(SCHEMA.values(), key=lambda e: e.name.lower()):
        fields = ", ".join(f"`{n}`" for n, _ in e.required())
        if e.row:
            fields = ", ".join(x for x in ("`claimId`", fields) if x)
        out.append(f"| `{e.name}` | {e.meaning} | {', '.join(who[w] for w in e.writers) or 'none (older logs)'} | "
                   f"{fields or '—'} | {', '.join(f'R-{r}' for r in e.rules) or '—'} |")
    return "\n".join(out)
