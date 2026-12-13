"""Tkinter による GUI 版。

起動: python -m pdfutil.gui  または  pdfutil-gui
"""

from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from PIL import ImageTk

from . import core
from .preview import PdfRenderer, PreviewError, dimmed

try:  # ドラッグ＆ドロップ用: pip install tkinterdnd2
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:  # 無ければ D&D なしで動く
    DND_FILES = None
    TkinterDnD = None

# create_root() で tkdnd の読み込みに成功したときだけ True になる
_dnd_ready = False

PDF_TYPES = [("PDF ファイル", "*.pdf"), ("すべてのファイル", "*.*")]

# 分割後のファイルごとに付ける色（隣り合うファイルが見分けやすい順）
GROUP_COLORS = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf"]
SELECT_COLOR = "#1f77b4"

# アプリ全体で 1 つの描画エンジンを共有する（開いた PDF をキャッシュする）
renderer = PdfRenderer()


def enable_drop(widget: tk.Misc, callback, recursive: bool = False) -> bool:
    """widget にファイルのドロップを受け付けさせる。

    callback にはドロップされたパスのリストが渡る。
    recursive=True なら子ウィジェットの上に落としても受け付ける。
    tkinterdnd2 が使えないときは何もせず False を返す。
    """
    if not _dnd_ready:
        return False

    def on_drop(event):
        # 空白を含むパスは {C:/My Docs/a.pdf} のように括られて来るので splitlist で分解
        callback(list(widget.tk.splitlist(event.data)))
        return event.action

    def register(w: tk.Misc) -> None:
        w.drop_target_register(DND_FILES)
        w.dnd_bind("<<Drop>>", on_drop)
        if recursive:
            for child in w.winfo_children():
                register(child)

    register(widget)
    return True


# --------------------------------------------------------------- プレビュー


class ThumbnailPanel(ttk.Frame):
    """PDF のページをサムネイルで並べて表示するパネル。

    - set_marks() でページごとの表示（使う/使わない、番号バッジ、枠の色）を決める
    - クリックで on_click(index)、ダブルクリックで拡大表示
    - 描画は少しずつ（見えている所から）行うので、ページ数が多くても固まらない
    """

    THUMB = 132  # サムネイルの長辺（ピクセル）
    PAD = 10

    def __init__(self, master: tk.Misc, on_click: Callable[[int], None] | None = None) -> None:
        super().__init__(master)
        self.on_click = on_click
        self.path: str | None = None
        self.total = 0
        self.marks: dict[int, tuple[str | None, str]] | None = None
        self._images: dict[int, object] = {}  # PIL 画像
        self._photos: dict[tuple[int, bool], ImageTk.PhotoImage] = {}
        self._pending: set[int] = set()
        self._job: str | None = None
        self._click_job: str | None = None
        self._cols = 1
        self._viewer: PageViewer | None = None

        self.title_var = tk.StringVar(value="プレビュー")
        ttk.Label(self, textvariable=self.title_var, font=("", 10, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )
        self.canvas = tk.Canvas(self, background="#eceff3", highlightthickness=0, width=480)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        sb.grid(row=1, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self._on_scroll(sb))
        self.hint_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.hint_var, foreground="gray").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(4, 0)
        )
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self.canvas.bind("<Configure>", lambda _e: self._relayout())
        self.canvas.bind("<Button-1>", self._on_button)
        self.canvas.bind("<Double-Button-1>", self._on_double)
        # マウスホイール（Windows/macOS は MouseWheel、Linux は Button-4/5）
        self.canvas.bind("<Enter>", lambda _e: self._wheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._wheel(False))
        self._placeholder("PDF を選ぶとここにページが表示されます")

    # ---- 公開 API

    def show(self, path: str | None) -> None:
        """path の PDF を表示する（None なら空にする）。"""
        if path == self.path and path is not None:
            return
        self._cancel()
        self.path = path
        self.marks = None
        self._images.clear()
        self._photos.clear()
        self.canvas.delete("all")
        self.canvas.yview_moveto(0)
        if path is None:
            self.total = 0
            self.title_var.set("プレビュー")
            self._placeholder("PDF を選ぶとここにページが表示されます")
            return
        try:
            self.total = renderer.page_count(path)
        except PreviewError as exc:
            self.total = 0
            self.title_var.set("プレビュー")
            self._placeholder(str(exc))
            return
        self.title_var.set(f"{Path(path).name}（全 {self.total} ページ）")
        for i in range(self.total):
            self._create_cell(i)
        self._relayout()
        self._pending = set(range(self.total))
        self._schedule()

    def set_marks(self, marks: dict[int, tuple[str | None, str]] | None) -> None:
        """ページの見た目を設定する。

        marks=None なら全ページを普通に表示。
        dict なら、キーにあるページは (バッジ文字, 枠の色) で強調し、無いページは薄くする。
        """
        self.marks = marks
        for i in range(self.total):
            self._paint(i)

    def rendered_count(self) -> int:
        return len(self._images)

    # ---- 描画

    def _cell_size(self) -> tuple[int, int]:
        return self.THUMB + self.PAD * 2, self.THUMB + self.PAD * 2 + 18

    def _placeholder(self, text: str) -> None:
        self.canvas.delete("all")
        self.canvas.create_text(
            20, 20, text=text, anchor="nw", fill="#666", width=400, tags=("placeholder",)
        )
        self.canvas.configure(scrollregion=(0, 0, 1, 1))

    def _create_cell(self, i: int) -> None:
        t = f"p{i}"
        c = self.canvas
        c.create_rectangle(0, 0, 0, 0, outline="#c8ccd2", fill="#ffffff", width=1, tags=(t, f"{t}box"))
        c.create_text(0, 0, text="…", fill="#999", tags=(t, f"{t}load"))
        c.create_image(0, 0, anchor="center", tags=(t, f"{t}img"))
        c.create_text(0, 0, text=str(i + 1), fill="#333", tags=(t, f"{t}num"))
        c.create_rectangle(0, 0, 0, 0, outline="", fill="", tags=(t, f"{t}badgebg"))
        c.create_text(0, 0, text="", fill="white", anchor="nw", font=("", 9, "bold"), tags=(t, f"{t}badge"))

    def _relayout(self) -> None:
        if not self.total:
            return
        cw, ch = self._cell_size()
        width = max(self.canvas.winfo_width(), cw)
        cols = max(1, width // cw)
        self._cols = cols
        x0 = (width - cols * cw) // 2
        c = self.canvas
        for i in range(self.total):
            r, k = divmod(i, cols)
            x, y = x0 + k * cw, r * ch
            cx, cy = x + cw // 2, y + self.PAD + self.THUMB // 2
            t = f"p{i}"
            c.coords(f"{t}load", cx, cy)
            c.coords(f"{t}img", cx, cy)
            c.coords(f"{t}num", cx, y + self.PAD + self.THUMB + 10)
            self._fit_box(i, cx, cy)
        rows = (self.total + cols - 1) // cols
        c.configure(scrollregion=(0, 0, width, rows * ch + self.PAD))
        self._schedule()

    def _fit_box(self, i: int, cx: int, cy: int) -> None:
        """枠とバッジを、描画済みならページの実サイズに、未描画なら正方形に合わせる。"""
        img = self._images.get(i)
        w, h = img.size if img is not None else (self.THUMB * 3 // 4, self.THUMB)
        x1, y1 = cx - w // 2 - 3, cy - h // 2 - 3
        self.canvas.coords(f"p{i}box", x1, y1, cx + (w + 1) // 2 + 3, cy + (h + 1) // 2 + 3)
        self.canvas.coords(f"p{i}badge", x1 + 6, y1 + 4)
        self._fit_badge(i)

    def _fit_badge(self, i: int) -> None:
        bbox = self.canvas.bbox(f"p{i}badge")
        if bbox and self.canvas.itemcget(f"p{i}badge", "text"):
            x1, y1, x2, y2 = bbox
            self.canvas.coords(f"p{i}badgebg", x1 - 4, y1 - 1, x2 + 4, y2 + 1)
        else:
            self.canvas.coords(f"p{i}badgebg", 0, 0, 0, 0)

    def _paint(self, i: int) -> None:
        """ページ i の枠・バッジ・画像（通常/薄く）を marks に合わせて更新する。"""
        c = self.canvas
        if self.marks is None:
            active, badge, color = True, None, None
        elif i in self.marks:
            active = True
            badge, color = self.marks[i]
        else:
            active, badge, color = False, None, None

        c.itemconfigure(
            f"p{i}box",
            outline=color or "#c8ccd2",
            width=3 if color else 1,
        )
        c.itemconfigure(f"p{i}num", fill="#333" if active else "#aaa")
        c.itemconfigure(f"p{i}badge", text=badge or "")
        c.itemconfigure(f"p{i}badgebg", fill=color or "", outline="")
        self._fit_badge(i)
        if i in self._images:
            c.itemconfigure(f"p{i}img", image=self._photo(i, active))

    def _photo(self, i: int, active: bool) -> ImageTk.PhotoImage:
        key = (i, active)
        if key not in self._photos:
            img = self._images[i]
            self._photos[key] = ImageTk.PhotoImage(img if active else dimmed(img))
        return self._photos[key]

    def _schedule(self) -> None:
        if self._pending and self._job is None:
            self._job = self.after(1, self._render_some)

    def _cancel(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self._pending = set()

    def _visible_pages(self) -> range:
        cw, ch = self._cell_size()
        top = self.canvas.canvasy(0)
        bottom = top + self.canvas.winfo_height()
        first = int(top // ch) * self._cols
        last = (int(bottom // ch) + 1) * self._cols
        return range(max(0, first), min(self.total, last))

    def _render_some(self) -> None:
        """30ms 分だけ描画して、続きは次のアイドル時に回す（画面を固めないため）。"""
        self._job = None
        if not self.path:
            return
        deadline = time.monotonic() + 0.03
        visible = self._visible_pages()
        while self._pending and time.monotonic() < deadline:
            i = next((p for p in visible if p in self._pending), None)
            if i is None:
                i = min(self._pending)
            self._pending.discard(i)
            try:
                self._images[i] = renderer.render(self.path, i, self.THUMB)
            except PreviewError:
                self.canvas.itemconfigure(f"p{i}load", text="表示できません")
                continue
            self.canvas.itemconfigure(f"p{i}load", text="")
            cx, cy = self.canvas.coords(f"p{i}img")
            self._fit_box(i, int(cx), int(cy))
            self._paint(i)
        self._schedule()

    # ---- 操作

    def _on_scroll(self, sb: ttk.Scrollbar):
        def update(first, last):
            sb.set(first, last)
            self._schedule()  # スクロールしたら見えている所を優先して描く

        return update

    def _page_at(self, event) -> int | None:
        for item in self.canvas.find_overlapping(
            self.canvas.canvasx(event.x), self.canvas.canvasy(event.y),
            self.canvas.canvasx(event.x), self.canvas.canvasy(event.y),
        ):
            for tag in self.canvas.gettags(item):
                if tag[0] == "p" and tag[1:].isdigit():
                    return int(tag[1:])
        return None

    def _on_button(self, event) -> None:
        i = self._page_at(event)
        if i is None or self.on_click is None:
            return
        # ダブルクリックの 1 回目で切り替わらないよう、少し待ってから実行する
        if self._click_job:
            self.after_cancel(self._click_job)
        self._click_job = self.after(250, lambda: self._do_click(i))

    def _do_click(self, i: int) -> None:
        self._click_job = None
        if self.on_click:
            self.on_click(i)

    def _on_double(self, event) -> None:
        if self._click_job:
            self.after_cancel(self._click_job)
            self._click_job = None
        i = self._page_at(event)
        if i is not None and self.path:
            self.open_viewer(i)

    def open_viewer(self, i: int) -> None:
        if self._viewer is None or not self._viewer.winfo_exists():
            self._viewer = PageViewer(self)
        self._viewer.show(self.path, self.total, i)

    def _wheel(self, on: bool) -> None:
        if on:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
            self.canvas.bind_all("<Button-4>", lambda _e: self.canvas.yview_scroll(-3, "units"))
            self.canvas.bind_all("<Button-5>", lambda _e: self.canvas.yview_scroll(3, "units"))
        else:
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.canvas.unbind_all(seq)

    def _on_wheel(self, event) -> None:
        step = -1 if event.delta > 0 else 1
        if sys.platform == "darwin":
            step = -event.delta
        self.canvas.yview_scroll(step * 3, "units")


class PageViewer(tk.Toplevel):
    """1 ページを大きく表示するウィンドウ。←/→ でページ送り、Esc で閉じる。"""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.path: str | None = None
        self.total = 0
        self.index = 0
        self._photo = None
        self.size = max(400, min(int(self.winfo_screenheight() * 0.8) - 60, 1100))

        bar = ttk.Frame(self, padding=4)
        bar.pack(fill="x")
        ttk.Button(bar, text="◀ 前", command=lambda: self.step(-1)).pack(side="left")
        ttk.Button(bar, text="次 ▶", command=lambda: self.step(1)).pack(side="left", padx=4)
        self.label = ttk.Label(bar, text="")
        self.label.pack(side="left", padx=8)
        self.canvas = tk.Canvas(self, background="#6b7078", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)

        self.bind("<Left>", lambda _e: self.step(-1))
        self.bind("<Right>", lambda _e: self.step(1))
        self.bind("<Prior>", lambda _e: self.step(-1))
        self.bind("<Next>", lambda _e: self.step(1))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.transient(master.winfo_toplevel())

    def show(self, path: str, total: int, index: int) -> None:
        self.path, self.total = path, total
        self.index = max(0, min(index, total - 1))
        self._draw()
        self.deiconify()
        self.lift()
        self.focus_set()

    def step(self, delta: int) -> None:
        new = max(0, min(self.index + delta, self.total - 1))
        if new != self.index:
            self.index = new
            self._draw()

    def _draw(self) -> None:
        self.title(f"{Path(self.path).name} - {self.index + 1} / {self.total} ページ")
        self.label.configure(text=f"{self.index + 1} / {self.total} ページ")
        self.canvas.delete("all")
        try:
            img = renderer.render(self.path, self.index, self.size)
        except PreviewError as exc:
            self.canvas.configure(width=500, height=300)
            self.canvas.create_text(250, 150, text=str(exc), fill="white", width=460)
            return
        self._photo = ImageTk.PhotoImage(img)
        w, h = img.size
        self.canvas.configure(width=w + 20, height=h + 20)
        self.canvas.create_image(10 + w // 2, 10 + h // 2, image=self._photo)


# --------------------------------------------------------------------- 結合


class MergeTab(ttk.Frame):
    """結合タブ: ファイルを並べて順番を入れ替え、1 つの PDF にする。"""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, padding=10)
        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = ttk.Frame(paned)
        self.preview = ThumbnailPanel(paned, on_click=self._toggle_page)
        paned.add(left, weight=1)
        paned.add(self.preview, weight=2)

        # 画面にはファイル名だけ出し、フルパスは非表示の path 列に持つ
        cols = ("pages", "range", "path")
        self.tree = ttk.Treeview(
            left, columns=cols, displaycolumns=("pages", "range"), show="tree headings", height=12
        )
        self.tree.heading("#0", text="ファイル")
        self.tree.heading("pages", text="ページ数")
        self.tree.heading("range", text="使うページ")
        self.tree.column("#0", width=200)
        self.tree.column("pages", width=60, anchor="center", stretch=False)
        self.tree.column("range", width=90, stretch=False)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", self._edit_range)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_selected())

        scroll = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        btns = ttk.Frame(left)
        btns.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        for k, (text, cmd) in enumerate([
            ("追加...", self.add_files),
            ("削除", self.remove_selected),
            ("全クリア", self.clear),
            ("↑ 上へ", lambda: self.move(-1)),
            ("↓ 下へ", lambda: self.move(1)),
            ("範囲指定...", self._edit_range),
        ]):
            ttk.Button(btns, text=text, command=cmd).grid(row=k // 3, column=k % 3, sticky="ew", padx=1, pady=1)
            btns.columnconfigure(k % 3, weight=1)

        hint = "行をダブルクリックで使うページを入力（例: 1-3,5）"
        if enable_drop(self.tree, self.add_paths):
            hint = "PDF やフォルダをドラッグ＆ドロップで追加できます\n" + hint
        enable_drop(self.preview, self.add_paths, recursive=True)
        ttk.Label(left, text=hint, foreground="gray", justify="left").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )

        bottom = ttk.Frame(left)
        bottom.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.summary_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.summary_var).pack(side="left")
        ttk.Button(bottom, text="結合して保存...", command=self.run).pack(side="right")

        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        self.preview.hint_var.set("クリックでそのページを使う／使わないを切り替え・ダブルクリックで拡大")
        self._update_summary()

    # ---- ファイル一覧

    def add_files(self) -> None:
        self.add_paths(filedialog.askopenfilenames(filetypes=PDF_TYPES))

    def add_paths(self, paths) -> None:
        pdfs = core.collect_pdfs(paths)
        if paths and not pdfs:
            messagebox.showwarning("追加", "PDF ファイルが見つかりませんでした")
            return
        last = None
        for path in map(str, pdfs):
            try:
                n = core.page_count(path)
            except Exception as exc:  # 壊れた PDF など
                messagebox.showerror("読み込みエラー", f"{path}\n{exc}")
                continue
            last = self.tree.insert("", "end", text=Path(path).name, values=(n, "", path))
        if last is not None:
            self.tree.selection_set(last)
            self.tree.see(last)
        self._update_summary()

    def remove_selected(self) -> None:
        for item in self.tree.selection():
            self.tree.delete(item)
        self._show_selected()
        self._update_summary()

    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._show_selected()
        self._update_summary()

    def move(self, delta: int) -> None:
        sel = self.tree.selection()
        items = sel if delta < 0 else reversed(sel)
        for item in items:
            idx = self.tree.index(item)
            self.tree.move(item, "", max(0, idx + delta))

    def _current(self) -> str | None:
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _show_selected(self) -> None:
        item = self._current()
        self.preview.show(self.tree.set(item, "path") if item else None)
        self._apply_marks()

    # ---- ページ範囲

    def _included(self, item: str) -> set[int]:
        total = int(self.tree.set(item, "pages"))
        spec = self.tree.set(item, "range")
        if not spec:
            return set(range(total))
        return {i for g in core.parse_page_ranges(spec, total) for i in g}

    def _apply_marks(self) -> None:
        item = self._current()
        if item is None:
            return
        if not self.tree.set(item, "range"):
            self.preview.set_marks(None)
        else:
            self.preview.set_marks({i: (None, SELECT_COLOR) for i in self._included(item)})

    def _set_range(self, item: str, spec: str) -> None:
        self.tree.set(item, "range", spec)
        if item == self._current():
            self._apply_marks()
        self._update_summary()

    def _toggle_page(self, index: int) -> None:
        item = self._current()
        if item is None:
            return
        total = int(self.tree.set(item, "pages"))
        included = self._included(item)
        included ^= {index}
        if not included:
            self.bell()  # 1 ページも使わない状態にはしない
            return
        self._set_range(item, "" if len(included) == total else core.format_page_ranges(included))

    def _edit_range(self, _event: object = None) -> None:
        item = self._current()
        if item is None:
            return
        pages, current = self.tree.set(item, "pages"), self.tree.set(item, "range")
        dlg = RangeDialog(self, self.tree.item(item, "text"), int(pages), current)
        if dlg.result is not None:
            self._set_range(item, dlg.result)

    def _update_summary(self) -> None:
        items = self.tree.get_children()
        if not items:
            self.summary_var.set("")
            return
        pages = 0
        for item in items:
            total = int(self.tree.set(item, "pages"))
            spec = self.tree.set(item, "range")
            pages += sum(map(len, core.parse_page_ranges(spec, total))) if spec else total
        self.summary_var.set(f"{len(items)} ファイル → 結合後 {pages} ページ")

    def run(self) -> None:
        items = self.tree.get_children()
        if not items:
            messagebox.showwarning("結合", "PDF を追加してください")
            return
        output = filedialog.asksaveasfilename(
            defaultextension=".pdf", filetypes=PDF_TYPES, initialfile="merged.pdf"
        )
        if not output:
            return
        inputs = [self.tree.set(i, "path") for i in items]
        specs = [self.tree.set(i, "range") or None for i in items]
        try:
            n = core.merge(inputs, output, specs)
        except Exception as exc:
            messagebox.showerror("エラー", str(exc))
            return
        messagebox.showinfo("完了", f"{len(inputs)} 個のファイルを結合しました（{n} ページ）\n{output}")


class RangeDialog(tk.Toplevel):
    """ページ範囲を入力する小さなダイアログ。"""

    def __init__(self, master: tk.Misc, name: str, total: int, current: str) -> None:
        super().__init__(master)
        self.title("ページ範囲")
        self.resizable(False, False)
        self.result: str | None = None
        self.total = total

        ttk.Label(self, text=f"{name}（全 {total} ページ）").pack(padx=12, pady=(12, 4), anchor="w")
        ttk.Label(self, text="例: 1-3,5,8-  （空欄なら全ページ）").pack(padx=12, anchor="w")
        self.var = tk.StringVar(value=current)
        entry = ttk.Entry(self, textvariable=self.var, width=30)
        entry.pack(padx=12, pady=6)
        entry.focus_set()

        row = ttk.Frame(self)
        row.pack(padx=12, pady=(0, 12), anchor="e")
        ttk.Button(row, text="OK", command=self._ok).pack(side="left", padx=2)
        ttk.Button(row, text="キャンセル", command=self.destroy).pack(side="left", padx=2)
        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self.destroy())

        self.transient(master.winfo_toplevel())
        self.grab_set()
        self.wait_window()

    def _ok(self) -> None:
        text = self.var.get().strip()
        if text:
            try:
                core.parse_page_ranges(text, self.total)
            except core.PageRangeError as exc:
                messagebox.showerror("入力エラー", str(exc), parent=self)
                return
        self.result = text
        self.destroy()


# --------------------------------------------------------------- 分割・抽出


class SplitTab(ttk.Frame):
    """分割タブ: 1 つの PDF を複数に分ける、または一部を抜き出す。"""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, padding=10)
        self.input_var = tk.StringVar()
        self.outdir_var = tk.StringVar()
        self.mode = tk.StringVar(value="every")
        self.every_var = tk.StringVar(value="1")
        self.ranges_var = tk.StringVar()
        self.extract_var = tk.StringVar()
        self.info_var = tk.StringVar(value="")
        self.result_var = tk.StringVar(value="")
        self.total = 0

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = ttk.Frame(paned)
        self.preview = ThumbnailPanel(paned, on_click=self._toggle_page)
        paned.add(left, weight=1)
        paned.add(self.preview, weight=2)

        ttk.Label(left, text="入力 PDF:").grid(row=0, column=0, sticky="w")
        ttk.Entry(left, textvariable=self.input_var, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=4
        )
        ttk.Button(left, text="選択...", command=self.choose_input).grid(row=0, column=2)
        ttk.Label(left, textvariable=self.info_var, foreground="gray").grid(
            row=1, column=1, columnspan=2, sticky="w", padx=4
        )

        box = ttk.LabelFrame(left, text="分割方法", padding=8)
        box.grid(row=2, column=0, columnspan=3, sticky="ew", pady=10)
        box.columnconfigure(0, weight=1)

        ttk.Radiobutton(box, text="ページ数ごとに分割", value="every", variable=self.mode).grid(
            row=0, column=0, sticky="w"
        )
        f = ttk.Frame(box)
        f.grid(row=1, column=0, sticky="w", padx=(20, 0))
        ttk.Spinbox(f, from_=1, to=9999, textvariable=self.every_var, width=6).pack(side="left")
        ttk.Label(f, text="ページずつ").pack(side="left", padx=4)

        ttk.Radiobutton(box, text="範囲ごとに分割", value="ranges", variable=self.mode).grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )
        ttk.Entry(box, textvariable=self.ranges_var).grid(row=3, column=0, sticky="ew", padx=(20, 0))
        ttk.Label(box, text="例: 1-3,4-10,11-  → 3 ファイル", foreground="gray").grid(
            row=4, column=0, sticky="w", padx=(20, 0)
        )

        ttk.Radiobutton(box, text="指定ページを抜き出す", value="extract", variable=self.mode).grid(
            row=5, column=0, sticky="w", pady=(8, 0)
        )
        ttk.Entry(box, textvariable=self.extract_var).grid(row=6, column=0, sticky="ew", padx=(20, 0))
        ttk.Label(
            box, text="例: 1,3,5-7  → 1 ファイル\nプレビューのクリックでも選べます", foreground="gray"
        ).grid(row=7, column=0, sticky="w", padx=(20, 0))

        ttk.Label(left, text="出力フォルダ:").grid(row=3, column=0, sticky="w")
        ttk.Entry(left, textvariable=self.outdir_var).grid(row=3, column=1, sticky="ew", padx=4)
        ttk.Button(left, text="選択...", command=self.choose_outdir).grid(row=3, column=2)

        self.result_label = ttk.Label(left, textvariable=self.result_var, wraplength=300, justify="left")
        self.result_label.grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 0))
        ttk.Button(left, text="実行", command=self.run).grid(
            row=5, column=0, columnspan=3, sticky="e", pady=(8, 0)
        )
        left.columnconfigure(1, weight=1)

        for var in (self.mode, self.every_var, self.ranges_var, self.extract_var):
            var.trace_add("write", lambda *_: self._update_preview())

        if enable_drop(self, self._on_drop, recursive=True):
            self.info_var.set("PDF をこの画面にドラッグ＆ドロップしても選べます")
        self._update_preview()

    # ---- 入力

    def choose_input(self) -> None:
        path = filedialog.askopenfilename(filetypes=PDF_TYPES)
        if path:
            self.set_input(path)

    def _on_drop(self, paths) -> None:
        pdfs = core.collect_pdfs(paths)
        if not pdfs:
            messagebox.showwarning("分割", "PDF ファイルが見つかりませんでした")
            return
        if len(pdfs) > 1:
            messagebox.showinfo("分割", f"複数の PDF がドロップされたので先頭の 1 つを使います:\n{pdfs[0].name}")
        self.set_input(str(pdfs[0]))

    def set_input(self, path: str) -> None:
        try:
            self.total = core.page_count(path)
        except Exception as exc:
            messagebox.showerror("読み込みエラー", str(exc))
            return
        self.input_var.set(path)
        self.info_var.set(f"全 {self.total} ページ")
        if not self.outdir_var.get():
            self.outdir_var.set(str(Path(path).parent))
        self.preview.show(path)
        self._update_preview()

    def choose_outdir(self) -> None:
        path = filedialog.askdirectory()
        if path:
            self.outdir_var.set(path)

    # ---- プレビューへの反映

    def _groups(self) -> list[list[int]]:
        """今の設定で出力されるページのグループ。設定が不正なら ValueError。"""
        mode = self.mode.get()
        if mode == "every":
            try:
                n = int(self.every_var.get())
            except ValueError:
                raise ValueError("ページ数には数字を入れてください") from None
            return core.groups_every(self.total, n)
        spec = (self.ranges_var if mode == "ranges" else self.extract_var).get().strip()
        if not spec:
            return []
        groups = core.parse_page_ranges(spec, self.total)
        if mode == "extract":
            return [[i for g in groups for i in g]]
        return groups

    def _update_preview(self) -> None:
        mode = self.mode.get()
        self.preview.hint_var.set(
            "クリックで抜き出すページを選択・ダブルクリックで拡大"
            if mode == "extract"
            else "色と番号は出力ファイルの区切り・ダブルクリックで拡大"
        )
        if not self.total:
            self.result_var.set("")
            return
        try:
            groups = self._groups()
        except ValueError as exc:
            self.result_label.configure(foreground="#c62828")
            self.result_var.set(f"⚠ {exc}")
            self.preview.set_marks({})
            return
        self.result_label.configure(foreground="")

        marks: dict[int, tuple[str | None, str]] = {}
        if mode == "extract":
            pages = groups[0] if groups else []
            for i in pages:
                marks[i] = (None, SELECT_COLOR)
            self.result_var.set(
                f"→ {len(pages)} ページを 1 つの PDF に抜き出します" if pages else "抜き出すページを指定してください"
            )
        else:
            for no, group in enumerate(groups, start=1):
                color = GROUP_COLORS[(no - 1) % len(GROUP_COLORS)]
                for i in group:
                    prev = marks.get(i)
                    badge = f"{prev[0]},{no}" if prev else f"→ {no}"
                    marks[i] = (badge, prev[1] if prev else color)
            if groups:
                unused = self.total - len(marks)
                extra = f"（使われないページ: {unused}）" if unused else ""
                self.result_var.set(f"→ {len(groups)} 個のファイルに分割します{extra}")
            else:
                self.result_var.set("分割する範囲を指定してください")
        self.preview.set_marks(marks)

    def _toggle_page(self, index: int) -> None:
        if self.mode.get() != "extract":
            return
        try:
            pages = set(self._groups()[0]) if self.extract_var.get().strip() else set()
        except (ValueError, IndexError):
            pages = set()
        pages ^= {index}
        self.extract_var.set(core.format_page_ranges(pages))

    # ---- 実行

    def run(self) -> None:
        src = self.input_var.get()
        outdir = self.outdir_var.get() or "."
        if not src:
            messagebox.showwarning("分割", "入力 PDF を選択してください")
            return
        mode = self.mode.get()
        try:
            if mode == "every":
                outs = core.split_every(src, int(self.every_var.get()), outdir)
                msg = f"{len(outs)} 個のファイルに分割しました"
            elif mode == "ranges":
                outs = core.split_by_ranges(src, self.ranges_var.get(), outdir)
                msg = f"{len(outs)} 個のファイルに分割しました"
            else:
                out = filedialog.asksaveasfilename(
                    defaultextension=".pdf",
                    filetypes=PDF_TYPES,
                    initialdir=outdir,
                    initialfile=f"{Path(src).stem}_extract.pdf",
                )
                if not out:
                    return
                n = core.extract(src, self.extract_var.get(), out)
                msg = f"{n} ページを抜き出しました"
        except (ValueError, OSError) as exc:
            messagebox.showerror("エラー", str(exc))
            return
        messagebox.showinfo("完了", f"{msg}\n出力先: {outdir}")


# --------------------------------------------------------------------- 起動


def create_root() -> tk.Tk:
    """D&D 対応のメインウィンドウを作る。使えない環境では通常の Tk にする。"""
    global _dnd_ready
    if TkinterDnD is not None:
        try:
            root = TkinterDnD.Tk()
            _dnd_ready = True
            return root
        except (RuntimeError, tk.TclError):
            pass  # 未対応プラットフォームなど
    return tk.Tk()


class App:
    def __init__(self) -> None:
        self.root = create_root()
        self.root.title("PDF Util - 結合・分割")
        self.root.geometry("1100x680")
        self.root.minsize(800, 500)
        nb = ttk.Notebook(self.root)
        self.merge = MergeTab(nb)
        self.split = SplitTab(nb)
        nb.add(self.merge, text="  結合  ")
        nb.add(self.split, text="  分割・抽出  ")
        nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.notebook = nb


def _self_test(pdf: str) -> int:
    """配布版の動作確認用: PDF を読み込んでサムネイルが描けるか確かめて終了する。

    pdfutil-gui --self-test file.pdf   （成功で終了コード 0）
    """
    try:
        expected = core.page_count(pdf)
    except Exception:
        return 2  # ダイアログを出さずに失敗とする
    app = App()
    app.merge.add_paths([pdf])
    app.split.set_input(pdf)
    deadline = time.monotonic() + 30
    ok = False
    while time.monotonic() < deadline:
        app.root.update()
        if (
            app.merge.preview.rendered_count() == expected
            and app.split.preview.rendered_count() == expected
        ):
            ok = True
            break
        time.sleep(0.02)
    app.root.destroy()
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--self-test":
        sys.exit(_self_test(argv[1]))
    app = App()
    # 「プログラムから開く」やアイコンへのドロップで渡された PDF を読み込む
    pdfs = [str(p) for p in core.collect_pdfs(argv)]
    if len(pdfs) == 1:
        app.split.set_input(pdfs[0])
        app.merge.add_paths(pdfs)
    elif pdfs:
        app.merge.add_paths(pdfs)
    app.root.mainloop()


if __name__ == "__main__":
    main()
