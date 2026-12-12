"""Tkinter による GUI 版。

起動: python -m pdfutil.gui  または  pdfutil-gui
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import core

try:  # ドラッグ＆ドロップ用: pip install tkinterdnd2
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:  # 無ければ D&D なしで動く
    DND_FILES = None
    TkinterDnD = None

# create_root() で tkdnd の読み込みに成功したときだけ True になる
_dnd_ready = False

PDF_TYPES = [("PDF ファイル", "*.pdf"), ("すべてのファイル", "*.*")]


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


class MergeTab(ttk.Frame):
    """結合タブ: ファイルを並べて順番を入れ替え、1 つの PDF にする。"""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, padding=10)

        cols = ("pages", "range")
        self.tree = ttk.Treeview(self, columns=cols, show="tree headings", height=12)
        self.tree.heading("#0", text="ファイル")
        self.tree.heading("pages", text="ページ数")
        self.tree.heading("range", text="使うページ（空=全部）")
        self.tree.column("#0", width=380)
        self.tree.column("pages", width=70, anchor="center")
        self.tree.column("range", width=160)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", self._edit_range)

        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        btns = ttk.Frame(self)
        btns.grid(row=0, column=2, sticky="n", padx=(8, 0))
        for text, cmd in [
            ("追加...", self.add_files),
            ("削除", self.remove_selected),
            ("↑ 上へ", lambda: self.move(-1)),
            ("↓ 下へ", lambda: self.move(1)),
            ("範囲指定...", self._edit_range),
            ("全クリア", self.clear),
        ]:
            ttk.Button(btns, text=text, command=cmd, width=12).pack(pady=2, fill="x")

        hint = "ヒント: 行をダブルクリックすると使うページを指定できます（例: 1-3,5）"
        if enable_drop(self.tree, self.add_paths):
            hint = "PDF やフォルダをここにドラッグ＆ドロップで追加できます。\n" + hint
        ttk.Label(
            self,
            text=hint,
            foreground="gray",
            justify="left",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))

        ttk.Button(self, text="結合して保存...", command=self.run).grid(
            row=2, column=0, columnspan=3, sticky="e", pady=(10, 0)
        )

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

    def add_files(self) -> None:
        self.add_paths(filedialog.askopenfilenames(filetypes=PDF_TYPES))

    def add_paths(self, paths) -> None:
        pdfs = core.collect_pdfs(paths)
        if paths and not pdfs:
            messagebox.showwarning("追加", "PDF ファイルが見つかりませんでした")
            return
        for path in map(str, pdfs):
            try:
                n = core.page_count(path)
            except Exception as exc:  # 壊れた PDF など
                messagebox.showerror("読み込みエラー", f"{path}\n{exc}")
                continue
            self.tree.insert("", "end", text=path, values=(n, ""))

    def remove_selected(self) -> None:
        for item in self.tree.selection():
            self.tree.delete(item)

    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())

    def move(self, delta: int) -> None:
        sel = self.tree.selection()
        items = sel if delta < 0 else reversed(sel)
        for item in items:
            idx = self.tree.index(item)
            self.tree.move(item, "", max(0, idx + delta))

    def _edit_range(self, _event: object = None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        item = sel[0]
        pages, current = self.tree.item(item, "values")
        dlg = RangeDialog(self, Path(self.tree.item(item, "text")).name, int(pages), current)
        if dlg.result is not None:
            self.tree.set(item, "range", dlg.result)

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
        inputs = [self.tree.item(i, "text") for i in items]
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


class SplitTab(ttk.Frame):
    """分割タブ: 1 つの PDF を複数に分ける、または一部を抜き出す。"""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master, padding=10)
        self.input_var = tk.StringVar()
        self.outdir_var = tk.StringVar()
        self.mode = tk.StringVar(value="every")
        self.every_var = tk.IntVar(value=1)
        self.ranges_var = tk.StringVar()
        self.extract_var = tk.StringVar()
        self.info_var = tk.StringVar(value="")
        self.total = 0

        ttk.Label(self, text="入力 PDF:").grid(row=0, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.input_var, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=4
        )
        ttk.Button(self, text="選択...", command=self.choose_input).grid(row=0, column=2)
        ttk.Label(self, textvariable=self.info_var, foreground="gray").grid(
            row=1, column=1, sticky="w", padx=4
        )

        box = ttk.LabelFrame(self, text="分割方法", padding=8)
        box.grid(row=2, column=0, columnspan=3, sticky="ew", pady=10)
        box.columnconfigure(1, weight=1)

        ttk.Radiobutton(box, text="ページ数ごとに分割", value="every", variable=self.mode).grid(
            row=0, column=0, sticky="w"
        )
        f = ttk.Frame(box)
        f.grid(row=0, column=1, sticky="w")
        ttk.Spinbox(f, from_=1, to=9999, textvariable=self.every_var, width=6).pack(side="left")
        ttk.Label(f, text="ページずつ（1 なら 1 ページ 1 ファイル）").pack(side="left", padx=4)

        ttk.Radiobutton(box, text="範囲ごとに分割", value="ranges", variable=self.mode).grid(
            row=1, column=0, sticky="w", pady=4
        )
        ttk.Entry(box, textvariable=self.ranges_var).grid(row=1, column=1, sticky="ew")
        ttk.Label(box, text="例: 1-3,4-10,11-  → 3 ファイル", foreground="gray").grid(
            row=2, column=1, sticky="w"
        )

        ttk.Radiobutton(box, text="指定ページを抜き出す", value="extract", variable=self.mode).grid(
            row=3, column=0, sticky="w", pady=4
        )
        ttk.Entry(box, textvariable=self.extract_var).grid(row=3, column=1, sticky="ew")
        ttk.Label(box, text="例: 1,3,5-7  → 1 ファイル", foreground="gray").grid(
            row=4, column=1, sticky="w"
        )

        ttk.Label(self, text="出力フォルダ:").grid(row=3, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.outdir_var).grid(row=3, column=1, sticky="ew", padx=4)
        ttk.Button(self, text="選択...", command=self.choose_outdir).grid(row=3, column=2)

        ttk.Button(self, text="実行", command=self.run).grid(
            row=4, column=0, columnspan=3, sticky="e", pady=(12, 0)
        )
        self.columnconfigure(1, weight=1)

        if enable_drop(self, self._on_drop, recursive=True):
            self.info_var.set("PDF をこの画面にドラッグ＆ドロップしても選べます")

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

    def choose_outdir(self) -> None:
        path = filedialog.askdirectory()
        if path:
            self.outdir_var.set(path)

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
        except (tk.TclError, ValueError, OSError) as exc:
            messagebox.showerror("エラー", str(exc))
            return
        messagebox.showinfo("完了", f"{msg}\n出力先: {outdir}")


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


def main() -> None:
    root = create_root()
    root.title("PDF Util - 結合・分割")
    root.geometry("760x460")
    nb = ttk.Notebook(root)
    nb.add(MergeTab(nb), text="  結合  ")
    nb.add(SplitTab(nb), text="  分割・抽出  ")
    nb.pack(fill="both", expand=True, padx=6, pady=6)
    root.mainloop()


if __name__ == "__main__":
    main()
