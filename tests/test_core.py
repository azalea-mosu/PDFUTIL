from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from pdfutil import cli, core


def make_pdf(path: Path, n: int, width: int = 100) -> Path:
    """幅でページを識別できるテスト用 PDF を作る（i ページ目の幅 = width + i）。"""
    w = PdfWriter()
    for i in range(n):
        w.add_blank_page(width=width + i, height=200)
    with path.open("wb") as f:
        w.write(f)
    return path


def widths(path: Path) -> list[int]:
    return [int(p.mediabox.width) for p in PdfReader(path).pages]


# ---- parse_page_ranges


@pytest.mark.parametrize(
    "spec,expected",
    [
        ("1", [[0]]),
        ("1-3", [[0, 1, 2]]),
        ("1-3,5", [[0, 1, 2], [4]]),
        ("4-", [[3, 4]]),
        ("-2", [[0, 1]]),
        ("3-1", [[2, 1, 0]]),
        (" 1 - 2 , 5 ", [[0, 1], [4]]),
    ],
)
def test_parse_ok(spec, expected):
    assert core.parse_page_ranges(spec, 5) == expected


@pytest.mark.parametrize("spec", ["0", "6", "a", "1-x", "", ",", "1-9"])
def test_parse_ng(spec):
    with pytest.raises(core.PageRangeError):
        core.parse_page_ranges(spec, 5)


# ---- merge / split / extract


def test_merge(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 2, 100)
    b = make_pdf(tmp_path / "b.pdf", 3, 200)
    out = tmp_path / "out.pdf"
    assert core.merge([a, b], out) == 5
    assert widths(out) == [100, 101, 200, 201, 202]


def test_merge_with_ranges(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3, 100)
    b = make_pdf(tmp_path / "b.pdf", 3, 200)
    out = tmp_path / "out.pdf"
    core.merge([a, b], out, ["3-1", None])
    assert widths(out) == [102, 101, 100, 200, 201, 202]


def test_split_every(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 5)
    outs = core.split_every(src, 2, tmp_path / "out")
    assert [o.name for o in outs] == ["s_01.pdf", "s_02.pdf", "s_03.pdf"]
    assert [widths(o) for o in outs] == [[100, 101], [102, 103], [104]]


def test_split_ranges(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 5)
    outs = core.split_by_ranges(src, "1,2-3,4-", tmp_path, prefix="p")
    assert [o.name for o in outs] == ["p_01.pdf", "p_02.pdf", "p_03.pdf"]
    assert [widths(o) for o in outs] == [[100], [101, 102], [103, 104]]


def test_extract(tmp_path):
    src = make_pdf(tmp_path / "s.pdf", 5)
    out = tmp_path / "e.pdf"
    assert core.extract(src, "1,3,5", out) == 3
    assert widths(out) == [100, 102, 104]


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        core.page_count(tmp_path / "nope.pdf")


# ---- CLI


def test_cli_merge_and_split(tmp_path, capsys):
    a = make_pdf(tmp_path / "a.pdf", 3, 100)
    b = make_pdf(tmp_path / "b.pdf", 2, 200)
    out = tmp_path / "m.pdf"
    assert cli.main(["merge", f"{a}:2-3", str(b), "-o", str(out)]) == 0
    assert widths(out) == [101, 102, 200, 201]

    assert cli.main(["split", str(out), "--every", "1", "-d", str(tmp_path / "x")]) == 0
    assert len(list((tmp_path / "x").glob("*.pdf"))) == 4


def test_cli_error(tmp_path, capsys):
    src = make_pdf(tmp_path / "s.pdf", 2)
    assert cli.main(["extract", str(src), "9", "-o", str(tmp_path / "o.pdf")]) == 1
    assert "範囲外" in capsys.readouterr().err


def test_split_input_spec():
    assert cli._split_input_spec("a.pdf:1-3") == ("a.pdf", "1-3")
    assert cli._split_input_spec(r"C:\docs\a.pdf") == (r"C:\docs\a.pdf", None)
    assert cli._split_input_spec(r"C:\docs\a.pdf:2,4") == (r"C:\docs\a.pdf", "2,4")


def test_collect_pdfs(tmp_path):
    d = tmp_path / "dir"
    d.mkdir()
    make_pdf(d / "B.pdf", 1)
    make_pdf(d / "a.PDF", 1)
    (d / "note.txt").write_text("x")
    single = make_pdf(tmp_path / "z.pdf", 1)
    (tmp_path / "img.png").write_bytes(b"")
    got = core.collect_pdfs([single, d, tmp_path / "img.png", tmp_path / "missing.pdf"])
    assert [p.name for p in got] == ["z.pdf", "a.PDF", "B.pdf"]


def test_cli_survives_narrow_console_encoding(tmp_path):
    """出力先が cp1252 でも日本語メッセージで落ちない（Windows でのリダイレクト時）。"""
    import subprocess
    import sys

    src = make_pdf(tmp_path / "s.pdf", 2)
    env = {**__import__("os").environ, "PYTHONIOENCODING": "cp1252"}
    r = subprocess.run(
        [sys.executable, "-m", "pdfutil", "info", str(src)],
        capture_output=True,
        env=env,
        cwd=Path(__file__).resolve().parent.parent,
    )
    assert r.returncode == 0, r.stderr
    assert b"2" in r.stdout
