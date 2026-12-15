"""The values the library takes and returns. A failure is a value (`ok` false and the reason), never an exception."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"


def sniff(image: bytes) -> str | None:
    """The media type of an image the library sends: PNG or JPEG, else None."""
    if image.startswith(PNG_MAGIC):
        return "image/png"
    if image.startswith(JPEG_MAGIC):
        return "image/jpeg"
    return None


def joined(text: str | None, description: str | None) -> str:
    """A reading as the record shows it: the writing, then any drawing described on its own line. One selection may
    hold both, so nothing that shows or forwards a reading takes just one of the two."""
    return "\n".join(x for x in (text, description) if x)


@dataclass
class Reply:
    """One answer of a model, as a caller returns it. `content` is None when the call failed, and `error` says why;
    `unreachable` when nothing answered at the address (a refused or dropped connection, HTTP 502/503/504), which a
    caller may wait out; `data` is what the endpoint or the caller's own client returned, whole."""
    content: str | None
    error: str | None = None
    model: str | None = None
    seconds: float | None = 0.0
    usage: Any = None
    unreachable: bool = False
    data: Any = None


@dataclass
class Reading:
    """What a selection of ink, or an image, was read as.

    `kind`: expression, group or diagram (from the strokes' geometry, or for an image from what the reply holds).
    `text`: the writing, formulas in the notation the profile asks for; `description`: any drawing, described on its
    own lines; `latex`: the lines of the writing that hold mathematics. `image` and `mime`: what the model was sent
    (a PNG for strokes). `transform`: for strokes, page (x, y) to pixel ((x - x0) * scale, (y - y0) * scale), with the
    image's width and height. `ids`: the strokes read, in reading order; `rows`: how many lines they make.
    `exact`: the text is not a transcription but known exactly (typed with a keyboard)."""
    ok: bool = True
    error: str | None = None
    kind: str | None = None
    text: str | None = None
    description: str | None = None
    latex: str | None = None
    image: bytes | None = None
    mime: str | None = None
    transform: dict | None = None
    ids: list[str] = field(default_factory=list)
    rows: int | None = None
    exact: bool = False
    model: str | None = None
    seconds: float | None = None
    usage: Any = None
    raw: str | None = None
    unreachable: bool = False
    reply: Reply | None = None

    @property
    def png(self) -> bytes | None:
        """The image read, when it is a PNG (always, for strokes); None for a JPEG, which is sent and kept as given."""
        return self.image if self.mime == "image/png" else None

    @property
    def record(self) -> str:
        """The writing and the drawing together, as the record shows them."""
        return joined(self.text, self.description)

    @classmethod
    def of_image(cls, image: bytes, mime: str | None = None) -> "Reading":
        """An image with no transcription: the items step reads the image itself, and its reading is the record."""
        return cls(image=image, mime=mime or sniff(image))

    @classmethod
    def typed(cls, text: str) -> "Reading":
        """Text known exactly (typed with a keyboard): the items step writes the items from it and sends no image."""
        return cls(text=text, exact=True)


@dataclass(frozen=True)
class Row:
    """An item already there (on the page, in the document): its identifier, its short name and its text."""
    ref: str | None
    name: str
    text: str


@dataclass(frozen=True)
class Context:
    """What the items step is told beside the reading: the items already there, so that a new one can name them, and
    the parts of the ink known exactly (typed text inside the selection)."""
    rows: Sequence[Row] = ()
    exact: Sequence[str] = ()


@dataclass
class Item:
    """One typed item of a reading: its kind (one of the profile's), its text, a short name, and the profile's own
    fields (for mathematics: symbols, depends_on, and defines, fixes or about where the kind has them)."""
    kind: str
    text: str
    name: str | None = None
    fields: dict = field(default_factory=dict)


@dataclass
class Parsed:
    """A reply of the items step, parsed by the profile."""
    reading: str
    items: list[Item]
    agrees: bool = True
    disagreement: str | None = None


@dataclass
class Items:
    """The items of a reading. `reading` is the model's own reading of the ink (the record when there was no
    transcription); `agrees` false with `disagreement` when the model read the image differently from the
    transcription. `error`: the call failed; `unparsed`: the reply was not of the profile's shape, twice, and why.
    `ink`: from `read_items` only, the Reading of what was sent (the image, its `transform` and `ids`), with `text` the
    model's reading and `kind` settled from the items; None from `items`, and when the ink could not be made an image."""
    ok: bool
    items: list[Item] = field(default_factory=list)
    reading: str = ""
    agrees: bool = True
    disagreement: str | None = None
    error: str | None = None
    unparsed: str | None = None
    model: str | None = None
    seconds: float | None = None
    reply: Reply | None = None
    ink: Reading | None = None

    @property
    def why(self) -> str | None:
        """Why there are no items, or None."""
        if self.ok:
            return None
        return self.error or (f"the reply was not of the required shape: {self.unparsed}" if self.unparsed else "no items")


def _reading_sampling() -> dict:
    return {"temperature": 0.0}


def _items_sampling() -> dict:
    return {"temperature": 0.2}


@dataclass(frozen=True)
class Profile:
    """What a domain tells the model, and how its replies are read.

    `reading`: the prompt sent with the image to read it; `split`: its reply as {latex, text, description}.
    `items`: the system message of the step that splits a reading into items; `kinds`: the kinds of item it may return.
    `compose(reading, context, *, image, settled)`: the user message of that step, `image` whether the model reads
    images, `settled` the disagreement a person settled for the transcription. `parse(text)`: a reply of that step as
    `Parsed`, raising ValueError when it is not of the shape (the step then asks once more). Without `compose` or
    `parse`, the plain ones are used: the reading and the rows as text, and a JSON reply
    {"reading": "...", "items": [{"kind": "...", "text": "...", "name": "..."}]}.
    `items_image`: the image goes with a transcription to the items step, when the reading has one and the model reads
    images; a reading with no transcription always needs its image. `id`, `label`, `description` and `kinds` are what
    an application shows to let a person choose a profile (`facts`).
    The notation asked for (LaTeX between dollars, for mathematics) is said in the prompts."""
    id: str
    label: str
    description: str
    reading: str
    items: str
    kinds: tuple[str, ...]
    items_image: bool = True
    compose: Callable[..., str] | None = None
    parse: Callable[[str], Parsed] | None = None
    split: Callable[[str], dict] | None = None
    reading_sampling: Mapping[str, Any] = field(default_factory=_reading_sampling)
    items_sampling: Mapping[str, Any] = field(default_factory=_items_sampling)

    def facts(self) -> dict:
        """What a chooser shows: {id, label, description, kinds}."""
        return {"id": self.id, "label": self.label, "description": self.description, "kinds": list(self.kinds)}
