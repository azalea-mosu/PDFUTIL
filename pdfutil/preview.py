"""ページのサムネイル画像を作る（GUI のプレビュー用）。

tkinter には依存しないので単体でテストできる。
描画には pypdfium2 を使う。
"""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image


class PreviewError(Exception):
    """プレビューを作れないときに送出する（壊れた PDF など）。"""


class PdfRenderer:
    """PDF を開いたままキャッシュし、ページを画像にする。

    ファイルは丸ごとメモリに読み込んでから開く。Windows でファイルを
    掴みっぱなしにしないため（プレビュー中でも上書き・削除できるように）。
    ファイルが更新されたら自動で開き直す。
    """

    def __init__(self) -> None:
        self._docs: dict[str, tuple[tuple[float, int], pdfium.PdfDocument]] = {}

    def _doc(self, path: str | Path) -> pdfium.PdfDocument:
        p = Path(path)
        key = str(p.resolve())
        try:
            st = p.stat()
        except OSError as exc:
            raise PreviewError(f"ファイルを開けません: {p}") from exc
        stamp = (st.st_mtime, st.st_size)
        cached = self._docs.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        if cached:
            cached[1].close()
        try:
            doc = pdfium.PdfDocument(p.read_bytes())
        except (OSError, pdfium.PdfiumError) as exc:
            raise PreviewError(f"PDF を表示できません: {p.name}（{exc}）") from exc
        self._docs[key] = (stamp, doc)
        return doc

    def page_count(self, path: str | Path) -> int:
        return len(self._doc(path))

    def render(self, path: str | Path, index: int, max_size: int) -> Image.Image:
        """index ページ目（0 始まり）を、長辺が max_size ピクセルになるよう描画する。"""
        doc = self._doc(path)
        page = doc[index]
        try:
            w, h = page.get_size()
            # ページの回転 (/Rotate) を考慮した見た目の縦横で縮尺を決める
            if page.get_rotation() in (90, 270):
                w, h = h, w
            scale = max_size / max(w, h, 1)
            bitmap = page.render(scale=scale, may_draw_forms=True)
            image = bitmap.to_pil().convert("RGB")
            bitmap.close()
        except pdfium.PdfiumError as exc:
            raise PreviewError(f"{index + 1} ページ目を描画できません（{exc}）") from exc
        finally:
            page.close()
        return image

    def close(self) -> None:
        for _, doc in self._docs.values():
            doc.close()
        self._docs.clear()


def dimmed(image: Image.Image, amount: float = 0.7) -> Image.Image:
    """「使わないページ」用に白っぽく薄くした画像を返す。"""
    white = Image.new("RGB", image.size, "white")
    return Image.blend(image, white, amount)
