# pdfutil

PDF の結合・分割を行う自作ツールです。GUI 版とコマンドライン版があります。
中身は Python + [pypdf](https://pypi.org/project/pypdf/) だけで、ファイルは外部に送信されません。

## インストール

```bash
pip install -e .
```

（開発用にテストも動かす場合は `pip install -e ".[dev]"`）

## GUI 版

```bash
pdfutil-gui
```

- **結合タブ**: 「追加...」で PDF を選ぶか、PDF やフォルダを一覧にドラッグ＆ドロップ
  （フォルダは中の PDF をファイル名順に追加）。↑↓ で順番を入れ替えて「結合して保存...」。
  行をダブルクリックすると、そのファイルから使うページ（例: `1-3,5`）を指定できます。
- **分割・抽出タブ**: 入力 PDF を選ぶ（画面にドラッグ＆ドロップでも可）。次のどれかを選んで「実行」。
  - ページ数ごとに分割（1 なら 1 ページ 1 ファイル）
  - 範囲ごとに分割（`1-3,4-10,11-` → 3 ファイル）
  - 指定ページを抜き出す（`1,3,5-7` → 1 ファイル）

> Linux で `No module named 'tkinter'` と出る場合は `sudo apt install python3-tk` などで Tk を入れてください。
> Windows / macOS の公式 Python には最初から入っています。
>
> ドラッグ＆ドロップには [tkinterdnd2](https://pypi.org/project/tkinterdnd2/) を使います（`pip install -e .` で一緒に入ります）。
> 入っていない・使えない環境では、D&D なしで今までどおり動きます。

## コマンドライン版

```bash
# 結合（ファイル名:ページ範囲 で一部だけ使うことも可）
pdfutil merge a.pdf b.pdf:2-4 c.pdf -o merged.pdf

# 1 ページずつ分割 → out/in_01.pdf, out/in_02.pdf, ...
pdfutil split in.pdf --every 1 -d out

# 範囲ごとに分割
pdfutil split in.pdf --ranges "1-3,4-10,11-" -d out

# 指定ページだけ抜き出し
pdfutil extract in.pdf "1,3,5-7" -o picked.pdf

# ページ数を表示
pdfutil info in.pdf
```

### ページ範囲の書き方

ページ番号は 1 から数えます。

| 書き方 | 意味 |
|---|---|
| `5` | 5 ページ目 |
| `1-3` | 1〜3 ページ |
| `8-` | 8 ページ目から最後まで |
| `-3` | 最初から 3 ページ目まで |
| `5-1` | 5〜1 ページ（逆順） |
| `1-3,5` | カンマ区切りで複数（分割時はそれぞれ別ファイル） |

## 構成

```
pdfutil/
  core.py   結合・分割の本体（CLI と GUI が共通で使う）
  cli.py    コマンドライン版
  gui.py    GUI 版（Tkinter）
tests/      pytest によるテスト
```

## テスト

```bash
pytest
```
