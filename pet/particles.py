import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPolygonF


def _star_path(cx: float, cy: float, r: float) -> QPainterPath:
    path = QPainterPath()
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.44
        x = cx + math.cos(ang) * rad
        y = cy + math.sin(ang) * rad
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


class ParticleField:
    def __init__(self):
        self.items: list[dict] = []
        self._spawn_acc = 0.0

    def clear(self) -> None:
        self.items.clear()
        self._spawn_acc = 0.0

    def update(self, dt: float, active: bool) -> None:
        for p in self.items:
            p["age"] += dt
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["rot"] += p["spin"] * dt
        self.items = [p for p in self.items if p["age"] < p["life"]]

        if active:
            self._spawn_acc += dt
            if self._spawn_acc >= 0.75 and len(self.items) < 14:
                self._spawn_acc = 0.0
                self.spawn_one()
        else:
            self._spawn_acc = 0.0

    def spawn_one(self) -> None:
        side_left = random.random() < 0.5
        x = random.uniform(22, 92) if side_left else random.uniform(308, 378)
        y = random.uniform(115, 335)
        kind = "star" if random.random() < 0.58 else "note"
        self.items.append({
            "x": x,
            "y": y,
            "vx": random.uniform(-7, 7),
            "vy": random.uniform(-26, -14),
            "age": 0.0,
            "life": random.uniform(1.4, 2.3),
            "kind": kind,
            "size": random.uniform(5.0, 8.5) if kind == "star" else random.uniform(11.0, 14.0),
            "rot": random.uniform(-0.35, 0.35),
            "spin": random.uniform(-0.4, 0.4),
            "color": random.choice(["#E4D5FF", "#FFE29E", "#B9C9FF", "#D3C0FF"]),
        })

    def draw(self, p: QPainter) -> None:
        p.save()
        for it in self.items:
            k = it["age"] / it["life"]
            alpha = math.sin(min(1.0, k) * math.pi)
            c = QColor(it["color"])
            c.setAlphaF(alpha * 0.9)
            p.save()
            p.translate(it["x"], it["y"])
            p.rotate(math.degrees(it["rot"]))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            if it["kind"] == "star":
                p.drawPath(_star_path(0, 0, it["size"]))
            else:
                s = it["size"]
                head = QRectF(-s * 0.42, s * 0.18, s * 0.56, s * 0.4)
                p.drawEllipse(head)
                p.setPen(c)
                pen_w = max(1.4, s * 0.12)
                p.setPen(Qt.PenStyle.NoPen)
                from PySide6.QtCore import QRectF as RF
                p.drawRoundedRect(RF(s * 0.06, -s * 0.72, pen_w, s * 0.95), 1, 1)
                flag = QPainterPath()
                flag.moveTo(s * 0.06, -s * 0.72)
                flag.quadTo(s * 0.58, -s * 0.56, s * 0.46, -s * 0.18)
                flag.quadTo(s * 0.42, -s * 0.44, s * 0.06, -s * 0.52)
                flag.closeSubpath()
                p.drawPath(flag)
            p.restore()
        p.restore()
