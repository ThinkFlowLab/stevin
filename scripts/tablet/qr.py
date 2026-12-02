"""qr.py — the two codes the tablet scans: join the hotspot, then open the page.

One code cannot do both (the WIFI: payload has no field for a URL), so `tablet.sh up`
draws two: the first at the terminal's left edge, the second at its right, so that a
scanner sees one at a time; stacked when the terminal is too narrow for both. Each is
drawn with half blocks, two modules to a character row, in fixed 256-colour black on
white so that it scans whatever the terminal's theme.

    uv run python scripts/tablet/qr.py --ssid S --password P --url U
"""
from __future__ import annotations

import argparse
import shutil
import sys

import segno

BORDER = 2          # quiet zone in modules; phone scanners read 2 as well as the standard 4
GAP = 4             # the least gap between two codes side by side
DARK, LIGHT = 16, 231   # the 256-colour cube's black and white: no theme remaps them


def wifi_payload(ssid: str, password: str) -> str:
    """The WIFI: string Android and HarmonyOS scanners offer to join (WPA/WPA2)."""
    return f"WIFI:T:WPA;S:{_escape(ssid)};P:{_escape(password)};;"


def _escape(s: str) -> str:
    # The ZXing format escapes these five with a backslash; segno's helper leaves ',' out.
    return "".join("\\" + c if c in '\\;,:"' else c for c in s)


def matrix(data: str) -> list[list[bool]]:
    q = segno.make(data, error="l", micro=False)
    return [[bool(m) for m in row] for row in q.matrix_iter(scale=1, border=BORDER)]


def half_blocks(m: list[list[bool]]) -> list[str]:
    """Two module rows per line: '▀' in the top module's colour over the bottom one's."""
    rows = m + ([[False] * len(m[0])] if len(m) % 2 else [])
    lines = []
    for top, bot in zip(rows[0::2], rows[1::2]):
        cells = "".join(
            f"\x1b[38;5;{DARK if t else LIGHT};48;5;{DARK if b else LIGHT}m▀" for t, b in zip(top, bot))
        lines.append(cells + "\x1b[0m")
    return lines


def render(codes: list[tuple[str, str]], columns: int) -> str:
    """codes: (label, payload) pairs. Spread over the full `columns` if they fit, else stacked."""
    blocks = [(label, matrix(data)) for label, data in codes]
    widths = [len(m[0]) for _, m in blocks]
    out: list[str] = []
    # One column short of the edge: a line that fills the width exactly wraps in some terminals.
    spare = columns - 1 - sum(widths)
    if len(blocks) > 1 and spare >= GAP * (len(blocks) - 1):
        gap = " " * (spare // (len(blocks) - 1))
        drawn = [half_blocks(m) for _, m in blocks]
        out.append(gap.join(label[:w].ljust(w) for (label, _), w in zip(blocks, widths)).rstrip())
        for i in range(max(len(d) for d in drawn)):
            out.append(gap.join(d[i] if i < len(d) else " " * w for d, w in zip(drawn, widths)))
    else:
        for label, m in blocks:
            out.append(label)
            out.extend(half_blocks(m))
            out.append("")
    return "\n".join(out).rstrip("\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ssid", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--ca-url", help="the local authority's certificate to install once (voice needs HTTPS on the tablet)")
    a = p.parse_args(argv)
    columns = shutil.get_terminal_size((80, 24)).columns
    codes = [("1 join the WiFi", wifi_payload(a.ssid, a.password))]
    if a.ca_url:
        codes.append(("2 install the certificate (once)", a.ca_url))
    codes.append((f"{len(codes) + 1} open the page", a.url))
    print(render(codes, columns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
