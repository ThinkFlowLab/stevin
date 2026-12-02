"""scripts/anonymise.py: a mapping applied to recorded material, compressed or not, the same bytes every run, and a check
that refuses what the denylist names."""
import gzip
import importlib.util
import lzma
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("anonymise", ROOT / "scripts" / "anonymise.py")
anonymise = importlib.util.module_from_spec(spec)
spec.loader.exec_module(anonymise)

MAP = '''
[[replace]]
from = "ada lovelace"
to = "author1"

[[replace]]
from = "ada"
to = "author1"

[[replace]]
from = "kai"
to = "user2"

[[replace]]
from = "big-box-01"
to = "the-worker"
'''
PAGE = ('{"type":"stroke","author":"ada lovelace","board":"Calculus","ts":1}\n'
        '{"type":"say","author":"ada","text":"kai and the kaiser on big-box-01, /home/ada/x, ada-wt1"}\n')


def _write(tmp_path):
    (tmp_path / "map.toml").write_text(MAP)
    (tmp_path / "deny.txt").write_text("# names\n(?i)\\bada\\b\n(?i)\\bkai\\b\nlovelace\n")
    (tmp_path / "data").mkdir()
    gz, xz, plain = tmp_path / "data" / "p.jsonl.gz", tmp_path / "data" / "t.json.xz", tmp_path / "data" / "a.json"
    gz.write_bytes(gzip.compress(PAGE.encode()))
    xz.write_bytes(lzma.compress(PAGE.encode()))
    plain.write_text(PAGE)
    return gz, xz, plain


def test_apply_rewrites_compressed_and_plain_files_at_word_boundaries(tmp_path):
    gz, xz, plain = _write(tmp_path)
    pairs = anonymise.mapping(tmp_path / "map.toml")
    changed = anonymise.apply(pairs, [str(tmp_path / "data")])
    assert sorted(changed) == sorted([gz, xz, plain])
    for text in (gzip.decompress(gz.read_bytes()).decode(), lzma.decompress(xz.read_bytes()).decode(), plain.read_text()):
        assert '"author":"author1"' in text and "lovelace" not in text
        assert "user2 and the kaiser on the-worker" in text          # kai replaced, kaiser not
        assert "/home/author1/x" in text and "author1-wt1" in text
        assert '"board":"Calculus"' in text                           # what the mapping does not name stays


def test_a_second_apply_changes_nothing_and_gzip_is_the_same_bytes_every_run(tmp_path):
    gz, _, _ = _write(tmp_path)
    pairs = anonymise.mapping(tmp_path / "map.toml")
    anonymise.apply(pairs, [str(tmp_path / "data")])
    once = gz.read_bytes()
    assert anonymise.apply(pairs, [str(tmp_path / "data")]) == []
    gz.write_bytes(gzip.compress(PAGE.encode()))
    anonymise.apply(pairs, [str(gz)])
    assert gz.read_bytes() == once


def test_check_names_what_the_denylist_matches_until_apply_has_run(tmp_path, capsys):
    _write(tmp_path)
    (tmp_path / "data" / "photo.jpg").write_bytes(b"\xff\xd8\x00Artist\x00ada lovelace\x00")
    deny = str(tmp_path / "deny.txt")
    data = str(tmp_path / "data")
    assert anonymise.main(["check", "--denylist", deny, data]) == 1
    assert "photo.jpg" in capsys.readouterr().out                  # a binary file's metadata is searched too
    anonymise.main(["apply", "--map", str(tmp_path / "map.toml"), data])
    (tmp_path / "data" / "photo.jpg").unlink()
    assert anonymise.main(["check", "--denylist", deny, data]) == 0


def test_a_replacement_that_changes_nothing_is_refused(tmp_path):
    (tmp_path / "m.toml").write_text('[[replace]]\nfrom = "x"\nto = "x"\n')
    try:
        anonymise.mapping(tmp_path / "m.toml")
    except ValueError:
        return
    raise AssertionError("an identity replacement was accepted")
