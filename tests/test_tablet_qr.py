"""The two codes `tablet.sh up` draws for the tablet: the WIFI: payload and the half-block drawing."""
import re

from scripts.tablet import qr

ANSI = re.compile(r"\x1b\[38;5;(\d+);48;5;(\d+)m▀")


def test_wifi_payload_plain():
    assert qr.wifi_payload("LAPTOP 1234", "s3cret") == "WIFI:T:WPA;S:LAPTOP 1234;P:s3cret;;"


def test_wifi_payload_escapes_the_five_specials():
    assert qr.wifi_payload('a;b,c:d\\e"f', "p;w,") == r'WIFI:T:WPA;S:a\;b\,c\:d\\e\"f;P:p\;w\,;;'


def test_half_blocks_carry_every_module():
    m = qr.matrix("http://192.168.137.1:8765/?board=sum-free&page=p3")
    lines = qr.half_blocks(m)
    assert len(lines) == (len(m) + 1) // 2
    back = []
    for line in lines:
        cells = ANSI.findall(line)
        assert len(cells) == len(m[0])
        back.append([c[0] == str(qr.DARK) for c in cells])
        back.append([c[1] == str(qr.DARK) for c in cells])
    assert back[:len(m)] == m
    assert not any(x for row in back[len(m):] for x in row)   # the padding row is light


def test_quiet_zone_is_light():
    m = qr.matrix("x")
    assert not any(m[0]) and not any(m[-1]) and not any(r[0] or r[-1] for r in m)


def test_two_codes_side_by_side_in_80_columns_and_24_rows():
    codes = [("1 join the WiFi", qr.wifi_payload("DESKTOP-ABCDEFG 1234", "a1b2c3d4e5f6")),
             ("2 open the page", "http://192.168.137.1:8765/?board=sum-free&page=p12")]
    lines = qr.render(codes, 80).split("\n")
    assert len(lines) <= 22                      # leaves the prompt on a 24-row screen
    widths = {len(ANSI.sub("#", l).replace("\x1b[0m", "")) for l in lines[1:]}
    assert max(widths) <= 80
    assert lines[0].startswith("1 join the WiFi") and "2 open the page" in lines[0]


def test_codes_at_the_left_and_right_edges():
    codes = [("1", qr.wifi_payload("DESKTOP-ABCDEFG 1234", "a1b2c3d4e5f6")), ("2", "http://h/")]
    for columns in (80, 120, 200):
        line = qr.render(codes, columns).split("\n")[1]
        assert line.startswith("\x1b[")              # the first code starts at column 0
        assert len(ANSI.sub("#", line).replace("\x1b[0m", "")) == columns - 1   # the second ends at the edge


def test_stacked_when_too_narrow():
    codes = [("1", "WIFI:T:WPA;S:x;P:y;;"), ("2", "http://h/")]
    lines = qr.render(codes, 40).split("\n")
    assert lines[0] == "1" and "2" in lines
