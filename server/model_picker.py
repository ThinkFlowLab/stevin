"""The installation's three models, chosen from the model service's catalogue: Agents, Prover and Critic, the three a
page offers (doc/spec/6-runtime/models.md, R-94), written into config/endpoints.local.toml as the configuration every
page without a choice of its own runs on, and put at the head of the gear's shortlist.

    uv run python -m server.model_picker                       a picker per model, in the terminal
    uv run python -m server.model_picker --agents ID --prover ID --critic ID     no picker, nothing fetched
    ./stevinctl models [...]                                   the same; ./stevinctl setup asks it after the key

The list is fetched from the model service itself, before the proxy runs: the request and what it sends are shown and
asked first (R-96; OpenRouter's list is public and is asked without the key). A catalogue of hundreds of models is
filtered as one types, paged, and sorted by name, price or context. Without a terminal, or where curses cannot draw,
the same choice is made line by line. Esc goes back to the previous model's choice; the three are then shown with their
prices and confirmed. OpenAI's and Anthropic's lists carry no prices and their replies report no cost, so the chosen
models' prices are read from the service's own price page (server/catalogue.PRICE_PAGES), or asked, and written for the
metering proxy, which refuses a call it cannot count (R-50).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# What each choice asks for, said to someone who has not used Stevin yet: the role's need, then what it runs.
ROLES = (("agents", "Agents", "pick a model with good mathematical insight; it runs every agent but the Prover and the Critic"),
         ("prover", "Prover", "pick a model that writes good Lean and Python without reasoning; it runs the proof search's "
                              "compile turns and the Experimenter's programs"),
         ("critic", "Critic", "pick a model of another family than the Agents' model, for a critical reading; it writes "
                              "the Critic's breakdowns and checks the Genius"))
SORTS = ("name", "price", "context")
BACK = "<back>"                   # a picker's answer for Esc: to the previous model's choice
LIST_MAX = 20                     # the line-by-line choice shows at most this many matches at once


# ---- what is shown ---------------------------------------------------------------------------------------------------

def price(r: dict) -> str:
    if r.get("in") is None and r.get("out") is None:
        return "—"
    f = lambda v: "?" if v is None else (f"{v:.2f}" if v < 100 else f"{v:.0f}")      # noqa: E731
    return f"${f(r.get('in'))}/{f(r.get('out'))}"


def context(r: dict) -> str:
    c = r.get("context")
    if not isinstance(c, int) or c <= 0:
        return "—"
    return (f"{c / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M") if c >= 1_000_000 else f"{round(c / 1000)}k"


def flags(r: dict) -> str:
    return ("R" if r.get("reasoning") else " ") + ("I" if r.get("vision") else " ")


def matches(rows: list[dict], text: str, sort: str = "name") -> list[dict]:
    """The rows every word of `text` occurs in (id or name, any case), in the order `sort` says: by id; by the price
    of the output, cheapest first, unknown last; by context, longest first."""
    words = text.lower().split()
    got = [r for r in rows if all(w in (r["id"] + " " + r.get("name", "")).lower() for w in words)]
    if sort == "price":
        return sorted(got, key=lambda r: (r.get("out") is None, r.get("out") or 0, r.get("in") or 0, r["id"]))
    if sort == "context":
        return sorted(got, key=lambda r: (-(r.get("context") or 0), r["id"]))
    return sorted(got, key=lambda r: r["id"])


# ---- the picker's state, apart from any terminal ---------------------------------------------------------------------

@dataclass
class Picker:
    """One model's choice: `key(name)` moves it, `view(width, height)` is what the screen shows. Keys by name: a
    printable character, "backspace", "clear" (Ctrl-U), "up", "down", "pgup", "pgdn", "home", "end", "tab" (the next
    sort), "enter" (choose the highlighted model), "esc" (back to the previous model's choice, where there is one)."""
    rows: list[dict]
    title: str
    what: str
    current: str | None = None
    can_go_back: bool = False
    text: str = ""
    sort: str = "name"
    cursor: int = 0
    offset: int = 0
    page: int = 10                        # rows on one screen, set by view()
    shown: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.refresh(keep=self.current)

    def refresh(self, keep: str | None = None) -> None:
        self.shown = matches(self.rows, self.text, self.sort)
        ids = [r["id"] for r in self.shown]
        self.cursor = ids.index(keep) if keep in ids else 0
        self.offset = max(0, self.cursor - self.page // 2) if keep in ids else 0

    def highlighted(self) -> str | None:
        return self.shown[self.cursor]["id"] if self.shown else None

    def key(self, k: str) -> str | None:
        """None while the choice goes on; "chosen" or "back" when it ends."""
        n = len(self.shown)
        if k == "enter":
            return "chosen" if n else None
        if k == "esc":
            return "back" if self.can_go_back else None
        if k == "tab":
            self.sort = SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)]
            self.refresh(keep=self.highlighted())
        elif k == "backspace":
            self.text = self.text[:-1]
            self.refresh(keep=self.highlighted())
        elif k == "clear":
            self.text = ""
            self.refresh(keep=self.highlighted())
        elif k in ("up", "down", "pgup", "pgdn", "home", "end"):
            step = {"up": -1, "down": 1, "pgup": -self.page, "pgdn": self.page, "home": -n, "end": n}[k]
            self.cursor = max(0, min(n - 1, self.cursor + step)) if n else 0
        elif len(k) == 1 and k.isprintable():
            self.text += k
            self.refresh()
        self.offset = min(self.offset, self.cursor)
        self.offset = max(self.offset, self.cursor - self.page + 1, 0)
        return None

    def view(self, width: int, height: int) -> tuple[list[str], int | None]:
        """The screen's lines, each at most `width` long, and which of them is highlighted (None with no match). Columns
        go, the flags first and the price last, when the screen is too narrow for them."""
        width = max(width, 20)
        head = [f"{self.title}: {self.what}",
                f"Current model: {self.current or 'none'} (marked ●). Enter selects"
                + (", Esc goes back to the previous model." if self.can_go_back else "."),
                f"Showing {len(self.shown)} of {len(self.rows)} models, sorted by {self.sort} (Tab changes the order).",
                f"Search: {self.text}_"]
        self.page = max(1, height - len(head) - 1)
        cols = [("price", 15, price), ("context", 8, context), ("flags", 3, flags)]
        while cols and width - 2 - sum(w + 1 for _, w, _f in cols) < 20:
            cols.pop()
        idw = width - 2 - sum(w + 1 for _, w, _f in cols)

        def line(mark: str, ident: str, cells: list[str]) -> str:
            ident = ident if len(ident) <= idw else ident[: idw - 1] + "…"
            return (mark + ident.ljust(idw) + "".join(" " + c.rjust(w) for c, (_n, w, _f) in zip(cells, cols)))[:width]
        legend = {"price": "$ in/out per M", "context": "context", "flags": "R I"}
        out = [h[:width] for h in head] + [line("  ", "model", [legend[n] for n, _w, _f in cols])]
        at = None
        for i, r in enumerate(self.shown[self.offset: self.offset + self.page]):
            j = self.offset + i
            mark = "● " if r["id"] == self.current else "  "
            out.append(line(mark, r["id"], [f(r) for _n, _w, f in cols]))
            if j == self.cursor:
                at = len(out) - 1
        if not self.shown:
            out.append("  No model matches. Press Backspace, or Ctrl-U to clear the search."[:width])
        return out, at


# ---- the terminal ----------------------------------------------------------------------------------------------------

def _curses_name(ch) -> str | None:
    import curses
    names = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_PPAGE: "pgup", curses.KEY_NPAGE: "pgdn",
             curses.KEY_HOME: "home", curses.KEY_END: "end", curses.KEY_BACKSPACE: "backspace", curses.KEY_ENTER: "enter"}
    if isinstance(ch, str):
        return {"\n": "enter", "\r": "enter", "\x1b": "esc", "\t": "tab", "\x7f": "backspace", "\b": "backspace",
                "\x15": "clear"}.get(ch, ch if ch.isprintable() else None)
    return names.get(ch)


def pick_curses(p: Picker) -> str | None:
    """The choice on a full screen; the model chosen, or BACK."""
    import curses

    def run(scr) -> str | None:
        try:
            curses.curs_set(0)                 # a terminal that cannot hide its cursor still gets the picker
        except curses.error:
            pass
        scr.keypad(True)
        scr.idlok(False)                       # whole lines redrawn, never scrolled: plain on any terminal
        os.environ.setdefault("ESCDELAY", "25")
        while True:
            h, w = scr.getmaxyx()
            lines, at = p.view(w - 1, h)
            scr.erase()
            for i, text in enumerate(lines[:h]):
                attr = curses.A_REVERSE if i == at else (curses.A_BOLD if i < 1 else curses.A_NORMAL)
                scr.addnstr(i, 0, text, w - 1, attr)
            scr.refresh()
            try:
                ch = scr.get_wch()
            except curses.error:
                continue
            if ch == curses.KEY_RESIZE:
                continue
            name = _curses_name(ch)
            got = p.key(name) if name else None
            if got == "chosen":
                return p.highlighted()
            if got == "back":
                return BACK
    os.environ.setdefault("ESCDELAY", "25")          # Esc answers at once, not after curses' second
    return curses.wrapper(run)


def pick_lines(p: Picker, ask=input, say=print) -> str | None:
    """The same choice line by line, where no screen can be drawn: a filter, then a number from at most LIST_MAX
    matches; an empty answer keeps the current model, and `<` goes back to the previous model's choice."""
    say(f"{p.title}: {p.what}")
    while True:
        got = ask(f"Search {len(p.rows)} models (press Enter to keep {p.current or 'the current model'}"
                  + (", or type < to go back" if p.can_go_back else "") + "): ").strip()
        if not got:
            return None
        if got == "<" and p.can_go_back:
            return BACK
        hits = matches(p.rows, got, p.sort)
        if not hits:
            say("  No model matches.")
            continue
        for i, r in enumerate(hits[:LIST_MAX], 1):
            say(f"  {i:2d}. {r['id']}  {price(r)}  {context(r)}  {flags(r)}")
        if len(hits) > LIST_MAX:
            say(f"  … and {len(hits) - LIST_MAX} more. Type more words to narrow the search.")
        n = ask("Enter a number, or press Enter to search again: ").strip()
        if n.isdigit() and 1 <= int(n) <= min(len(hits), LIST_MAX):
            return hits[int(n) - 1]["id"]


def pick(p: Picker) -> str | None:
    if sys.stdout.isatty() and os.environ.get("TERM", "dumb") != "dumb":
        try:
            return pick_curses(p)
        except Exception as e:  # noqa: BLE001  (a terminal curses cannot draw on: the lines instead)
            print(f"The full-screen list cannot be shown in this terminal ({e}). The models are listed line by line instead.")
    return pick_lines(p)


# ---- the choice, written ---------------------------------------------------------------------------------------------

def same_maker(a: str, b: str, rows: list[dict]) -> str | None:
    """The maker both models share, for R-57's warning (a warning, never a refusal), or None."""
    by = {r["id"]: r.get("maker") for r in rows}
    m = by.get(a) or (a.split("/", 1)[0] if "/" in a else "")
    return m if m and m == (by.get(b) or (b.split("/", 1)[0] if "/" in b else "")) else None


def shortlist(chosen: list[str], quick: list[str], most: int = 10) -> list[str]:
    """The gear's shortlist with the chosen models first, each once, at most `most`."""
    out: list[str] = []
    for m in chosen + quick:
        if m not in out:
            out.append(m)
    return out[:most]


def service(cfg: dict) -> tuple[str, str, str, str | None]:
    """(name, url, kind, key) of the default model service, the key read from its file when there is one."""
    from server.config import upstream
    u = upstream(cfg)
    kf = Path(str(u["key_file"])).expanduser() if u.get("key_file") else None
    key = kf.read_text().strip() if kf and kf.is_file() else None
    return u["name"], str(u["url"]), str(u.get("kind") or "openrouter"), key


def foreign(name: str, kind: str, now: dict) -> str:
    """The sentence that says the models left in place cannot run here: OpenRouter's ids (maker/model) where the service
    is OpenAI's or Anthropic's own, whose ids have no maker in front. Empty when they may run."""
    if kind not in ("openai", "anthropic"):
        return ""
    theirs = [now[k] for k in ("model", "prover_model", "critic_model") if "/" in str(now[k])]
    if not theirs:
        return ""
    return (f" Stevin's agents cannot work yet: {', '.join(dict.fromkeys(theirs))} {'is' if len(set(theirs)) == 1 else 'are'} "
            f"OpenRouter's, which {name} does not offer. Choose {name}'s models with ./stevinctl models.")


def reports_cost(kind: str) -> bool:
    """Whether the service's replies report their cost (OpenRouter's do); otherwise the metering proxy charges each reply at
    a price the configuration states, and refuses a model without one (proxy/broker.unpriced)."""
    from proxy.upstreams import KINDS
    return bool(KINDS.get(kind, KINDS["generic"])["cost"])


def summary(chosen: dict[str, str], rows: list[dict]) -> list[str]:
    by = {r["id"]: r for r in rows}
    return [f"  {title + ':':8s} {chosen[k]}" + (f"  {price(by[chosen[k]])} per million tokens in/out" if chosen[k] in by else "")
            for k, title, _w in ROLES]


def choose(rows: list[dict], given: dict, was: dict, picker, *, ask=input, say=print) -> dict[str, str]:
    """The three models: a picker per model not given, Esc back to the previous one, then the three shown with their
    prices and confirmed (Enter is the yes); a no goes through the three again, each starting at the model chosen."""
    chosen: dict[str, str] = {}
    start = dict(was)
    while True:
        todo = [(k, t, w) for k, t, w in ROLES if not given[k]]
        i = 0
        while i < len(todo):
            k, title, what = todo[i]
            cur = chosen.get(k) or start[k]
            if k == "prover" and was["prover"] == was["agents"] and "prover" not in chosen:
                cur = chosen.get("agents", cur)      # the prover ran on the Agents' model: it follows the new one
            got = picker(Picker(rows, title, what, current=cur, can_go_back=i > 0))
            if got == BACK:
                i -= 1
                continue
            chosen[k] = got or cur
            say(f"{title}: {chosen[k]}" + ("" if got else " (kept)"))
            i += 1
        chosen |= {k: v for k, v in given.items() if v}
        if not todo:
            return chosen
        say("The models selected:")
        for line in summary(chosen, rows):
            say(line)
        if ask("Use these models? [Y/n] ").strip().lower() in ("", "y", "yes"):
            return chosen
        start = dict(chosen)


def prices_for(chosen: dict[str, str], rows: list[dict], service_name: str, page: str | None, *, ask=input,
               say=print) -> dict[str, tuple[float, float]]:
    """The chosen models' prices for a service whose replies report no cost: from the list where it had them, else asked,
    in dollars per million tokens, input and output, until two numbers are given."""
    by = {r["id"]: r for r in rows}
    out: dict[str, tuple[float, float]] = {}
    for m in dict.fromkeys(chosen.values()):
        r = by.get(m) or {}
        if r.get("in") is not None and r.get("out") is not None:
            out[m] = (r["in"], r["out"])
            continue
        say(f"The price of {m} is not known, and {service_name} does not report the cost of a reply: without a price, "
            "Stevin cannot count its calls against the daily limit and refuses them."
            + (f" Its price is on {page.removesuffix('.md')}." if page else ""))
        while True:
            nums = re.findall(r"[0-9]+(?:\.[0-9]+)?", ask(f"Price of {m} in dollars per million tokens, input and output (for example 3 15): "))
            if len(nums) == 2:
                out[m] = (float(nums[0]), float(nums[1]))
                break
            say("Type two numbers: the input price and the output price.")
    return out


def main(argv: list[str] | None = None, *, root: Path = ROOT, ask=input, say=print, fetch=None, picker=pick,
         fetch_page=None, check_speech=None) -> int:
    from server import catalogue, install
    from server.config import load_config, model_defaults, quick_models, save_quick_models
    from server.store import MODEL_ID
    ap = argparse.ArgumentParser(prog="model_picker", description=__doc__.split("\n\n")[0])
    ap.add_argument("--agents")
    ap.add_argument("--prover")
    ap.add_argument("--critic")
    ap.add_argument("--yes", action="store_true", help="fetch the model list without asking")
    ap.add_argument("--no-speech", action="store_true", help="leave the speech check out (setup has just made it)")
    a = ap.parse_args(argv)
    cfg = load_config(root)
    now = model_defaults(cfg.get("agents") or {})
    given = {"agents": a.agents, "prover": a.prover, "critic": a.critic}
    bad = [f"--{k} {v}" for k, v in given.items() if v and not (len(v) <= 100 and MODEL_ID.match(v))]
    if bad:
        say("These are not valid model names: " + ", ".join(bad))
        return 2
    rows: list[dict] = []
    if not all(given.values()):
        if not (sys.stdin.isatty() or ask is not input):
            say("There is no terminal to select the models in. Give them with --agents, --prover and --critic.")
            return 2
        name, url, kind, key = service(cfg)
        defaults = ", ".join(f"{t} {now[k]}" for k, t in (("model", "Agents"), ("prover_model", "Prover"), ("critic_model", "Critic")))
        later = ("They can be changed later: on a page, with the Agents, Prover and Critic buttons on the toolbar and the "
                 "gear's Models tab; as the defaults, with ./stevinctl models.")
        if catalogue.sends_key(kind) and not key:
            say(f"There is no key for {name} yet, so its list of models cannot be retrieved. Stevin's agents use the "
                f"models as they are: {defaults}. {later}" + foreign(name, kind, now))
            return 0
        # R-96: the address, and what goes with the request, before the yes; Enter is the yes, so that a setup asks
        # nothing but the password and the key of a person who takes every default
        page = catalogue.PRICE_PAGES.get(kind)
        say(f"The list of models is retrieved from {url.rstrip('/')}/models"
            + (", with your key for this service." if catalogue.sends_key(kind) else "; nothing is sent with the request.")
            + (f" Its prices are read from {page[0]}; nothing is sent with that request." if page else "")
            + ("" if a.no_speech or not key or kind == "anthropic" or not (cfg.get("speech") or {}).get("via_proxy") else
               " A second of silence is sent to its /audio/transcriptions with your key, to check that it transcribes speech."))
        if not a.yes and ask("Select the models to use for Stevin's agents? [Y/n] ").strip().lower() not in ("", "y", "yes"):
            say(f"Stevin's agents use the default models: {defaults}. {later}")
            return 0
        try:
            rows = catalogue.trim((fetch or catalogue.fetch)(url, kind, key))
        except (OSError, ValueError) as e:
            say(f"The list could not be retrieved ({e}). The models are unchanged; run ./stevinctl models to try again."
                + foreign(name, kind, now))
            return 1
        if not rows:
            say("The service returned an empty list. The models are unchanged." + foreign(name, kind, now))
            return 1
        if not a.no_speech:
            install.speech_step(cfg, root=root, say=say, check=check_speech, announce=False)
        if page:
            try:
                prices = catalogue.page_prices((fetch_page or catalogue.fetch_page)(page[0]), page[1])
            except OSError as e:
                say(f"The prices could not be read from {page[0]} ({e}); you will be asked for the prices of the models "
                    "you select.")
            else:
                if not prices:
                    # the page came, but its section or its columns are not where they were: said, never guessed
                    say(f"No prices could be read from {page[0]}; the page may have changed. You will be asked for the "
                        "prices of the models you select.")
                rows = catalogue.with_page_prices(rows, prices)
    was = {"agents": now["model"], "prover": now["prover_model"], "critic": now["critic_model"]}
    chosen = choose(rows, given, was, picker, ask=ask, say=say)
    if chosen == was and not any(given.values()):
        say("The models are unchanged.")
        return 0
    vision = next((r.get("vision") for r in rows if r["id"] == chosen["agents"]), None)
    if vision is False:
        say(f"Note: {chosen['agents']} cannot read images, so the pages of papers are still read by the model configured for that.")
    elif vision is None:
        say(f"Note: the model service's list does not say whether {chosen['agents']} reads images; the pages of papers are "
            "read with it too.")
    m = same_maker(chosen["critic"], chosen["agents"], rows)
    if m:
        say(f"Warning: the Critic and the Agents both use a model made by {m}. A model tends to accept the same mistakes "
            "as a model of its own family, so a Critic from another maker checks better (R-57). The selection is kept.")
    path = root / "config" / "endpoints.local.toml"
    say(install.write_models(chosen["agents"], chosen["prover"], chosen["critic"], vision=vision, path=path))
    if rows and not reports_cost(kind):
        prices = prices_for(chosen, rows, name, page[0] if page else None, ask=ask, say=say)
        source = (f"read from {page[0]} on {date.today().isoformat()}" if page else "typed at setup") + "; ./stevinctl models asks again"
        say(install.write_prices(name, prices, source=source, path=path))
    save_quick_models(shortlist([chosen["agents"], chosen["prover"], chosen["critic"]], quick_models(root)), root)
    say("The default model selection has been updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
