"""Render app/static/jarvis.svg to the PNG and .ico the app menu, taskbar and Start menu use (app/static/icons/).
Run again after changing the SVG:  python app/make_icons.py  (needs PySide6)."""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(HERE, "static", "jarvis.svg")
OUT = os.path.join(HERE, "static", "icons")


def render(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(SVG).render(p)
    p.end()
    return img


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    app = QGuiApplication(["x", "-platform", "offscreen"])  # noqa: F841 - Qt needs an app for painting
    for size in (48, 128, 256):
        render(size).save(os.path.join(OUT, f"jarvis-{size}.png"))
    if not render(256).save(os.path.join(OUT, "jarvis.ico"), "ICO"):
        print("could not write jarvis.ico")
        return 1
    print(OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
