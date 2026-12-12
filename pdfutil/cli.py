"""コマンドライン版のエントリポイント。

例:
    pdfutil merge a.pdf b.pdf -o merged.pdf
    pdfutil split in.pdf --every 1 -d out/
    pdfutil split in.pdf --ranges "1-3,4-" -d out/
    pdfutil extract in.pdf "2,5-7" -o picked.pdf
    pdfutil info in.pdf
"""

from __future__ import annotations

import argparse
import sys

from . import __version__, core


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pdfutil", description="PDF の結合・分割ツール")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    m = sub.add_parser("merge", help="複数の PDF を結合する")
    m.add_argument(
        "inputs",
        nargs="+",
        help='入力 PDF。"file.pdf:1-3" のようにページ範囲も指定可',
    )
    m.add_argument("-o", "--output", required=True, help="出力 PDF")

    s = sub.add_parser("split", help="PDF を分割する")
    s.add_argument("input", help="入力 PDF")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--every", type=int, metavar="N", help="N ページごとに分割")
    g.add_argument("--ranges", metavar="SPEC", help='範囲ごとに分割 (例: "1-3,4-6,7-")')
    s.add_argument("-d", "--outdir", default=".", help="出力フォルダ（既定: カレント）")
    s.add_argument("--prefix", help="出力ファイル名の接頭辞（既定: 入力ファイル名）")

    e = sub.add_parser("extract", help="指定ページを抜き出して 1 つの PDF にする")
    e.add_argument("input", help="入力 PDF")
    e.add_argument("pages", help='ページ範囲 (例: "1,3-5")')
    e.add_argument("-o", "--output", required=True, help="出力 PDF")

    i = sub.add_parser("info", help="ページ数を表示する")
    i.add_argument("inputs", nargs="+", help="入力 PDF")

    return p


def _split_input_spec(arg: str) -> tuple[str, str | None]:
    """"file.pdf:1-3" を ("file.pdf", "1-3") に分ける。

    Windows のドライブ文字 (C:\\...) と区別するため、
    末尾の ":" 以降がページ範囲として妥当な文字だけのときに限り分割する。
    """
    head, sep, tail = arg.rpartition(":")
    if sep and head and tail and all(c in "0123456789-, " for c in tail):
        return head, tail
    return arg, None


def _safe_console() -> None:
    """出力先の文字コードで表せない文字があっても落ちないようにする。

    Windows で出力をリダイレクトすると cp1252 / cp932 などになり、
    日本語やファイル名の一部が書けず UnicodeEncodeError になるため。
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def main(argv: list[str] | None = None) -> int:
    _safe_console()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "merge":
            pairs = [_split_input_spec(a) for a in args.inputs]
            n = core.merge([p for p, _ in pairs], args.output, [s for _, s in pairs])
            print(f"{len(pairs)} 個のファイルを結合しました → {args.output}（{n} ページ）")

        elif args.command == "split":
            if args.every is not None:
                outs = core.split_every(args.input, args.every, args.outdir, args.prefix)
            else:
                outs = core.split_by_ranges(args.input, args.ranges, args.outdir, args.prefix)
            for o in outs:
                print(o)
            print(f"{len(outs)} 個のファイルに分割しました")

        elif args.command == "extract":
            n = core.extract(args.input, args.pages, args.output)
            print(f"{n} ページを抜き出しました → {args.output}")

        elif args.command == "info":
            for path in args.inputs:
                print(f"{path}: {core.page_count(path)} ページ")

    except (OSError, ValueError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
