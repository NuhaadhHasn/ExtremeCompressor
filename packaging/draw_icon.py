r"""Draw the flat 512 px master assets/app-icon-512.png (a plain tile, a pinched document, two arrows, one bolt).

    .venv\Scripts\python.exe packaging\draw_icon.py [--out PATH]

Then run packaging\make_icon.py to rebuild assets/app.ico from it. Needs only PySide6. Flat on purpose (2026-12-01): the earlier
glossy 3D master looked like a stock icon next to real programs. Four solid colours, no gradients, no shadows, so it holds up
at 16 px. The shapes are the idea of the product: a document squeezed from both sides, with a bolt for "extreme".
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "assets" / "app-icon-512.png"

TILE = QColor("#1E5BFF")      # one solid blue
PAPER = QColor("#FFFFFF")
ARROW = QColor("#A9C7FF")     # a lighter tint of the tile, so the arrows sit behind the paper
BOLT = QColor("#FFB020")      # the single accent


def _paper() -> QPainterPath:
    """A document, pinched in at the middle, with a folded top-right corner."""
    left, right, top, bottom, mid = 150.0, 362.0, 84.0, 428.0, 256.0
    pinch = 26.0
    p = QPainterPath(QPointF(left, top + 16))
    p.quadTo(left, top, left + 16, top)
    p.lineTo(right - 62, top)
    p.lineTo(right, top + 62)                       # the folded corner
    p.lineTo(right, mid - 78)
    p.cubicTo(right, mid - 34, right - pinch, mid - 22, right - pinch, mid)
    p.cubicTo(right - pinch, mid + 22, right, mid + 34, right, mid + 78)
    p.lineTo(right, bottom - 16)
    p.quadTo(right, bottom, right - 16, bottom)
    p.lineTo(left + 16, bottom)
    p.quadTo(left, bottom, left, bottom - 16)
    p.lineTo(left, mid + 78)
    p.cubicTo(left, mid + 34, left + pinch, mid + 22, left + pinch, mid)
    p.cubicTo(left + pinch, mid - 22, left, mid - 34, left, mid - 78)
    p.closeSubpath()
    return p


def _fold() -> QPainterPath:
    """The folded corner, as a triangle in the arrow tint."""
    right, top = 362.0, 84.0
    p = QPainterPath(QPointF(right - 62, top))
    p.lineTo(right - 62, top + 46)
    p.quadTo(right - 62, top + 62, right - 46, top + 62)
    p.lineTo(right, top + 62)
    p.closeSubpath()
    return p


def _arrow(tip_x: float, direction: int) -> QPainterPath:
    """A chunky chevron pointing at the middle (direction +1 points right, -1 points left)."""
    d, h, w = direction, 74.0, 46.0
    cy = 256.0
    p = QPainterPath(QPointF(tip_x - d * 62, cy - h))
    p.lineTo(tip_x - d * (62 - w), cy - h)
    p.lineTo(tip_x, cy)
    p.lineTo(tip_x - d * (62 - w), cy + h)
    p.lineTo(tip_x - d * 62, cy + h)
    p.lineTo(tip_x - d * 62 + d * w, cy)
    p.closeSubpath()
    return p


def _bolt() -> QPainterPath:
    p = QPainterPath(QPointF(278, 176))
    for x, y in ((226, 268), (256, 268), (236, 336), (292, 240), (262, 240), (290, 176)):
        p.lineTo(x, y)
    p.closeSubpath()
    return p


def draw(size: int = 512) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 512, size / 512)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(TILE)
    p.drawRoundedRect(QRectF(16, 16, 480, 480), 112, 112)
    p.setBrush(ARROW)
    p.drawPath(_arrow(150 - 12, +1))
    p.drawPath(_arrow(362 + 12, -1))
    p.setBrush(PAPER)
    p.drawPath(_paper())
    p.setBrush(ARROW)
    p.drawPath(_fold())
    p.setBrush(BOLT)
    p.translate(258, 256)
    p.scale(1.22, 1.22)                      # a bigger bolt survives the 16 px size
    p.translate(-258, -256)
    p.drawPath(_bolt())
    p.end()
    return img


def main() -> None:
    _app = QGuiApplication.instance() or QGuiApplication(["draw_icon", "-platform", "offscreen"])
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else OUT
    draw().save(str(out))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
