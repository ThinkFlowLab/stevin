"""One page of a paper read by the real vision model through the proxy: the fixture's photograph of a page
set by matplotlib, whose formula pypdf cannot give. Costs a cent or so. Skipped unless the proxy answers."""

import asyncio
import socket
from pathlib import Path

import pytest

from server.config import load_config

from agents import reader
from agents.ledger import Ledger
from agents.llm import LLM, app_token

pytestmark = pytest.mark.net
ROOT = Path(__file__).resolve().parent.parent
# this installation's configuration, its local file and a worktree slot's port offset included, so that the test
# reaches this checkout's own proxy (server/config.load_config)
CFG = load_config(ROOT)


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


if not (_port_open(CFG["proxy"]["port"]) and app_token(CFG["proxy"])):
    pytest.skip("proxy not running or no app token (./stevinctl proxy start)", allow_module_level=True)


def test_a_photographed_page_is_transcribed_with_its_formula():
    llm = LLM(CFG["agents"]["reader"], CFG["proxy"], Ledger(), name="reader")
    image = (ROOT / "tests" / "fixtures" / "papers" / "photo.jpg").read_bytes()
    text, why = asyncio.run(reader.read_page(llm, 1, image, total=2))
    assert why is None, why
    flat = " ".join(text.split())
    assert "Lemma 2.1" in flat and "\\sum" in flat and "\\frac" in flat, text
    assert "Proof" in flat
