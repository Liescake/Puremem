"""Render a 256x256 PNG app icon with Qt and wrap it into an .ico."""
import os, struct
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import (QGuiApplication, QColor, QFont, QFontDatabase, QImage,
                            QLinearGradient, QPainter, QPainterPath, QPen)
from PySide6.QtCore import QRectF, Qt

OUT = os.path.dirname(os.path.abspath(__file__))
app = QGuiApplication([])
fid = QFontDatabase.addApplicationFont("C:/Windows/Fonts/segoeuib.ttf")
families = QFontDatabase.applicationFontFamilies(fid)
print("font families:", families)
S = 256
img = QImage(S, S, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)

path = QPainterPath()
path.addRoundedRect(QRectF(8, 8, S - 16, S - 16), 52, 52)
g = QLinearGradient(0, 8, 0, S - 8)
g.setColorAt(0.0, QColor("#232a3b"))
g.setColorAt(1.0, QColor("#12161f"))
p.fillPath(path, g)

p.setPen(QPen(QColor("#4dd4c6"), 7))
p.setBrush(Qt.BrushStyle.NoBrush)
p.drawRoundedRect(QRectF(24, 24, S - 48, S - 48), 40, 40)

f = QFont(families[0] if families else "Arial", 1)
f.setPixelSize(96)
f.setBold(True)
p.setFont(f)
p.setPen(QColor("#f4f7fb"))
p.drawText(QRectF(0, 44, S, 110), Qt.AlignmentFlag.AlignCenter, "PM")

p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor("#4dd4c6"))
p.drawRoundedRect(QRectF(96, 168, 64, 10), 5, 5)
p.end()

png = OUT + "/icon.png"
assert img.save(png, "PNG"), "PNG save failed"
data = open(png, "rb").read()
hdr = struct.pack("<HHH", 0, 1, 1)
entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(data), 22)
with open(OUT + "/icon.ico", "wb") as fh:
    fh.write(hdr + entry + data)
print("icon.ico", os.path.getsize(OUT + "/icon.ico"), "bytes | png", len(data))
