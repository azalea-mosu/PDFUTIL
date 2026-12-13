"""PDF の結合・分割を行うコア処理。

CLI と GUI の両方からこのモジュールを呼び出す。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

from pypdf import PdfReader, PdfWriter


class PageRangeError(ValueError):
    """ページ範囲の指定が不正なときに送出する。"""


def parse_page_ranges(spec: str, total_pages: int) -> list[list[int]]:
    """ページ範囲の文字列を解析し、0 始まりのページ番号リストのリストを返す。

    書式（ページ番号は 1 始まり）:
        "1-3,5,7-"  -> [[0,1,2], [4], [6, ..., total-1]]
        "-3"        -> [[0,1,2]]
        "5"         -> [[4]]
        "3-1"       -> [[2,1,0]]  （逆順も可）

    カンマ区切りの各要素が 1 つのグループ（分割時は 1 ファイル）になる。
    """
    if total_pages <= 0:
        raise PageRangeError("PDF にページがありません")

    groups: list[list[int]] = []
    for raw in spec.split(","):
        part = raw.strip()
        if not part:
            continue
        if "-" in part:
            start_s, end_s = (s.strip() for s in part.split("-", 1))
            start = _to_page(start_s, total_pages) if start_s else 1
            end = _to_page(end_s, total_pages) if end_s else total_pages
            step = 1 if start <= end else -1
            groups.append([p - 1 for p in range(start, end + step, step)])
        else:
            groups.append([_to_page(part, total_pages) - 1])

    if not groups:
        raise PageRangeError("ページ範囲が空です")
    return groups


def format_page_ranges(indices: Iterable[int]) -> str:
    """0 始まりのページ番号の集まりを "1-3,5" のような文字列にする（重複は除き昇順）。"""
    pages = sorted({i + 1 for i in indices})
    parts: list[str] = []
    i = 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        parts.append(str(pages[i]) if i == j else f"{pages[i]}-{pages[j]}")
        i = j + 1
    return ",".join(parts)


def groups_every(total_pages: int, n: int) -> list[list[int]]:
    """n ページごとのグループ（0 始まり）を返す。"""
    if n < 1:
        raise ValueError("分割ページ数は 1 以上を指定してください")
    return [list(range(i, min(i + n, total_pages))) for i in range(0, total_pages, n)]


def _to_page(text: str, total_pages: int) -> int:
    try:
        page = int(text)
    except ValueError:
        raise PageRangeError(f"ページ番号が数値ではありません: {text!r}") from None
    if not 1 <= page <= total_pages:
        raise PageRangeError(
            f"ページ番号 {page} は範囲外です（1〜{total_pages}）"
        )
    return page


def collect_pdfs(paths: Iterable[str | Path]) -> list[Path]:
    """ドロップされたパスから PDF ファイルを集める。

    フォルダは直下の PDF をファイル名順に展開し、PDF 以外は無視する。
    元の並び順は保つ。
    """
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found.extend(
                sorted(
                    (c for c in p.iterdir() if c.is_file() and c.suffix.lower() == ".pdf"),
                    key=lambda c: c.name.lower(),
                )
            )
        elif p.is_file() and p.suffix.lower() == ".pdf":
            found.append(p)
    return found


def page_count(path: str | Path) -> int:
    """PDF のページ数を返す。"""
    return len(_open(path).pages)


def merge(
    inputs: Sequence[str | Path],
    output: str | Path,
    page_specs: Sequence[str | None] | None = None,
) -> int:
    """複数の PDF を順番に結合して output に書き出す。

    page_specs を与えると、各入力ファイルから使うページを指定できる
    （None や空文字なら全ページ）。書き出したページ数を返す。
    """
    if not inputs:
        raise ValueError("結合する PDF が指定されていません")
    if page_specs is not None and len(page_specs) != len(inputs):
        raise ValueError("page_specs の数が入力ファイル数と一致しません")

    writer = PdfWriter()
    for i, path in enumerate(inputs):
        reader = _open(path)
        spec = page_specs[i] if page_specs else None
        if spec:
            for group in parse_page_ranges(spec, len(reader.pages)):
                for idx in group:
                    writer.add_page(reader.pages[idx])
        else:
            for page in reader.pages:
                writer.add_page(page)

    return _write(writer, output)


def split_by_ranges(
    input_path: str | Path,
    spec: str,
    output_dir: str | Path,
    prefix: str | None = None,
) -> list[Path]:
    """範囲指定（例: "1-3,4-6,7-"）ごとに 1 ファイルずつ書き出す。"""
    reader = _open(input_path)
    groups = parse_page_ranges(spec, len(reader.pages))
    return _write_groups(reader, groups, input_path, output_dir, prefix)


def split_every(
    input_path: str | Path,
    n: int,
    output_dir: str | Path,
    prefix: str | None = None,
) -> list[Path]:
    """n ページごとに分割する（n=1 なら 1 ページずつ）。"""
    reader = _open(input_path)
    groups = groups_every(len(reader.pages), n)
    return _write_groups(reader, groups, input_path, output_dir, prefix)


def extract(input_path: str | Path, spec: str, output: str | Path) -> int:
    """指定ページだけを抜き出して 1 つの PDF にする。"""
    return merge([input_path], output, [spec])


# ---------------------------------------------------------------- 内部処理


def _open(path: str | Path) -> PdfReader:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"ファイルが見つかりません: {path}")
    reader = PdfReader(path)
    if reader.is_encrypted:
        # パスワードなしで開ける（所有者パスワードのみの）PDF に対応
        if not reader.decrypt(""):
            raise ValueError(f"パスワード付き PDF は扱えません: {path}")
    return reader


def _write(writer: PdfWriter, output: str | Path) -> int:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as f:
        writer.write(f)
    return len(writer.pages)


def _write_groups(
    reader: PdfReader,
    groups: Iterable[list[int]],
    input_path: str | Path,
    output_dir: str | Path,
    prefix: str | None,
) -> list[Path]:
    groups = list(groups)
    prefix = prefix or Path(input_path).stem
    width = max(2, len(str(len(groups))))
    outputs: list[Path] = []
    for no, group in enumerate(groups, start=1):
        writer = PdfWriter()
        for idx in group:
            writer.add_page(reader.pages[idx])
        out = Path(output_dir) / f"{prefix}_{no:0{width}d}.pdf"
        _write(writer, out)
        outputs.append(out)
    return outputs
