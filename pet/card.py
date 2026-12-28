import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)

from .text_clean import wrap_elide_lines

FONT_FAMILY = "Microsoft YaHei UI"

STATUS_META = {
    "idle": {"label": "休息中", "dot": "#B7C2FF", "text": "#D6DEFF", "pill": (92, 104, 172, 95)},
    "running": {"label": "工作中", "dot": "#5EC4FF", "text": "#C8EBFF", "pill": (38, 110, 192, 120)},
    "success": {"label": "已完成", "dot": "#8FE8BA", "text": "#B6F4D2", "pill": (58, 122, 102, 110)},
    "error": {"label": "出错", "dot": "#E55363", "text": "#FFC2C8", "pill": (150, 34, 48, 200)},
    "permission": {"label": "需要授权", "dot": "#FF6B78", "text": "#FFD6DA", "pill": (185, 38, 54, 210)},
}


def accept_context_target(prev_target: float | None, raw_target: float | None, min_delta: float = 0.0015) -> float | None:
    if raw_target is None:
        return prev_target
    if prev_target is None:
        return raw_target
    return raw_target if abs(raw_target - prev_target) >= min_delta else prev_target


def smooth_ring_ratio(current: float | None, target: float | None, dt: float, speed: float = 12.0) -> float | None:
    if target is None:
        return current
    if current is None:
        return target
    nxt = current + (target - current) * min(1.0, max(0.0, dt) * speed)
    return target if abs(target - nxt) < 0.0001 else nxt


def _baseline(mr: QRectF, fm: QFontMetricsF) -> float:
    return mr.center().y() + (fm.ascent() - fm.descent()) / 2.0


def _font(px: int, bold: bool = False) -> QFont:
    f = QFont(FONT_FAMILY)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def compute_card_layout(rect: QRectF, data: dict) -> dict:
    state = data.get("state", "idle")
    if state not in STATUS_META:
        state = "idle"
    meta = STATUS_META[state]

    fm_label = QFontMetricsF(_font(13, True))
    pill_w = fm_label.horizontalAdvance(meta["label"]) + 36
    pill_rect = QRectF(rect.left() + 13, rect.top() + 10, pill_w, 24)

    fm_small = QFontMetricsF(_font(11))
    time_text = f"更新 {data.get('updated_str', '--:--:--')}"
    time_w = fm_small.horizontalAdvance(time_text)
    time_rect = QRectF(rect.right() - 14 - time_w - 4, rect.top() + 12, time_w + 4, 20)
    cursor = time_rect.left()

    ring_rect = None
    if data.get("context_ratio") is not None:
        ring_rect = QRectF(cursor - 32.0 - 7.0, rect.top() + 6.0, 32.0, 32.0)
        cursor = ring_rect.left()

    demo_rect = None
    if data.get("demo"):
        demo_rect = QRectF(cursor - 40.0 - 8.0, rect.top() + 12.0, 40.0, 20.0)
        cursor = demo_rect.left()

    model_rect = None
    model_label = data.get("model_label") or ""
    if model_label:
        avail = cursor - (pill_rect.right() + 8.0) - 6.0
        if avail >= 50.0:
            fm_tag = QFontMetricsF(_font(12, True))
            w = min(avail, fm_tag.horizontalAdvance(model_label) + 18.0)
            model_rect = QRectF(pill_rect.right() + 8.0, rect.top() + 12.0, w, 20.0)

    return {"pill": pill_rect, "time": time_rect, "ring": ring_rect, "demo": demo_rect, "model": model_rect}


def draw_card(p: QPainter, rect: QRectF, data: dict, t: float) -> None:
    p.save()
    state = data.get("state", "idle")
    if state not in STATUS_META:
        state = "idle"
    meta = STATUS_META[state]
    is_error = state in ("error", "permission")

    radius = 16.0
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    if state == "permission":
        grad.setColorAt(0.0, QColor("#202A52"))
        grad.setColorAt(1.0, QColor("#342A56"))
        border = QColor("#E05262")
    elif is_error:
        grad.setColorAt(0.0, QColor("#2B1B38"))
        grad.setColorAt(1.0, QColor("#431C2C"))
        border = QColor("#C04050")
    else:
        grad.setColorAt(0.0, QColor("#1A2142"))
        grad.setColorAt(1.0, QColor("#272F5A"))
        border = QColor(178, 162, 240, 185)

    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    p.fillPath(path, QBrush(grad))
    p.setPen(QPen(border, 1.6))
    p.drawPath(path)

    layout = compute_card_layout(rect, data)
    font_label = _font(13, True)
    pill_rect = layout["pill"]
    label = meta["label"]
    pr = QPainterPath()
    pr.addRoundedRect(pill_rect, 12, 12)
    p.fillPath(pr, QColor(*meta["pill"]))

    dot_color = QColor(meta["dot"])
    dot_c = QPointF(pill_rect.left() + 13, pill_rect.center().y())
    ring_alpha = 0.32 + 0.22 * ((1 + math.sin(t * 4.5)) / 2.0) if state == "running" else 0.22
    ring = QColor(dot_color)
    ring.setAlphaF(ring_alpha)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(ring)
    p.drawEllipse(dot_c, 7.5, 7.5)
    p.setBrush(dot_color)
    p.drawEllipse(dot_c, 4.6, 4.6)

    p.setPen(QColor(meta["text"]))
    p.setFont(font_label)
    p.drawText(pill_rect.adjusted(23, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

    time_rect = layout["time"]
    p.setFont(_font(11))
    p.setPen(QColor("#9EA8D8"))
    time_text = f"更新 {data.get('updated_str', '--:--:--')}"
    p.drawText(time_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, time_text)

    if layout["demo"] is not None:
        badge_rect = layout["demo"]
        bp = QPainterPath()
        bp.addRoundedRect(badge_rect, 10, 10)
        p.fillPath(bp, QColor("#C7B6FF"))
        p.setPen(QColor("#1D2347"))
        p.setFont(_font(11, True))
        p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, "演示")

    if layout["model"] is not None and data.get("model_label"):
        mr = layout["model"]
        mp = QPainterPath()
        mp.addRoundedRect(mr, 10, 10)
        p.fillPath(mp, QColor(185, 166, 245, 30))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(185, 166, 245, 75), 1))
        p.drawPath(mp)
        f_tag = _font(12, True)
        fm_tag = QFontMetricsF(f_tag)
        p.setFont(f_tag)
        full_label = data["model_label"]
        m_txt = data.get("model_name_text") or full_label
        e_txt = data.get("model_effort_text") or ""
        sep = " · "
        inner_w = mr.width() - 12.0
        x = mr.left() + 6.0
        w_m = fm_tag.horizontalAdvance(m_txt) if m_txt else 0.0
        w_s = fm_tag.horizontalAdvance(sep)
        w_e = fm_tag.horizontalAdvance(e_txt) if e_txt else 0.0
        if not e_txt:
            elided = fm_tag.elidedText(full_label, Qt.TextElideMode.ElideRight, inner_w)
            p.setPen(QColor("#E6E0FF"))
            p.drawText(QPointF(x, _baseline(mr, fm_tag)), elided)
        elif w_m + w_s + w_e <= inner_w:
            p.setPen(QColor("#E6E0FF"))
            p.drawText(QPointF(x, _baseline(mr, fm_tag)), m_txt)
            p.setPen(QColor("#B9B0E8"))
            p.drawText(QPointF(x + w_m, _baseline(mr, fm_tag)), sep)
            p.setPen(QColor("#FF5F6D"))
            p.drawText(QPointF(x + w_m + w_s, _baseline(mr, fm_tag)), e_txt)
        elif w_s + w_e <= inner_w - 14.0:
            avail_m = inner_w - (w_s + w_e)
            em = fm_tag.elidedText(m_txt, Qt.TextElideMode.ElideRight, avail_m)
            em_w = fm_tag.horizontalAdvance(em)
            p.setPen(QColor("#E6E0FF"))
            p.drawText(QPointF(x, _baseline(mr, fm_tag)), em)
            p.setPen(QColor("#B9B0E8"))
            p.drawText(QPointF(x + em_w, _baseline(mr, fm_tag)), sep)
            p.setPen(QColor("#FF5F6D"))
            p.drawText(QPointF(x + em_w + w_s, _baseline(mr, fm_tag)), e_txt)
        else:
            elided = fm_tag.elidedText(full_label, Qt.TextElideMode.ElideRight, inner_w)
            p.setPen(QColor("#FF5F6D"))
            p.drawText(QPointF(x, _baseline(mr, fm_tag)), elided)

    if layout["ring"] is not None:
        rr = layout["ring"]
        ratio_val = data.get("context_ratio_display")
        if ratio_val is None:
            ratio_val = data.get("context_ratio") or 0.0
        ratio = max(0.0, min(1.0, float(ratio_val)))
        from .runtime_info import context_level
        lv = context_level(ratio)
        arc_color = QColor("#5CD69B" if lv == "green" else ("#F0C85C" if lv == "yellow" else "#EC5A68"))
        pen_w = 4.4
        r = (rr.width() - pen_w) / 2.0 - 1.0
        c = rr.center()
        box = QRectF(c.x() - r, c.y() - r, r * 2.0, r * 2.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(165, 155, 225, 50), pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(box, 0, 360 * 16)
        if ratio > 0:
            p.setPen(QPen(arc_color, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(box, 90 * 16, -int(round(ratio * 360 * 16)))

    p.setPen(QPen(QColor(185, 170, 245, 42), 1))
    p.drawLine(QPointF(rect.left() + 15, rect.top() + 41), QPointF(rect.right() - 15, rect.top() + 41))

    font_main = _font(16, False)
    fm_main = QFontMetricsF(font_main)
    max_w = rect.width() - 34
    lines = wrap_elide_lines(data.get("main_text", ""), lambda s: fm_main.horizontalAdvance(s), max_w, max_lines=2)
    p.setFont(font_main)
    if is_error:
        p.setPen(QColor("#FFD4D9"))
    else:
        p.setPen(QColor("#F2EFFF"))

    line_h = 25.0
    y = rect.top() + 49 + fm_main.ascent()
    for ln in lines:
        p.drawText(QPointF(rect.left() + 17, y), ln)
        y += line_h

    p.restore()


def draw_bubble(p: QPainter, text: str, is_error: bool, alpha: float = 1.0) -> None:
    p.save()
    p.setOpacity(max(0.0, min(1.0, alpha)))
    rect = QRectF(206, 6, 184, 40)
    path = QPainterPath()
    path.addRoundedRect(rect, 13, 13)
    tail = QPainterPath()
    tail.moveTo(rect.left() + 26, rect.bottom() - 1)
    tail.lineTo(rect.left() + 18, rect.bottom() + 10)
    tail.lineTo(rect.left() + 44, rect.bottom() - 1)
    tail.closeSubpath()

    bg = QColor("#FFF0F3") if is_error else QColor("#F3EEFF")
    bd = QColor("#D96473") if is_error else QColor("#9F8AE6")
    fg = QColor("#8E2433") if is_error else QColor("#272B56")
    p.fillPath(tail, bg)
    p.fillPath(path, bg)
    p.setPen(QPen(bd, 1.5))
    p.drawPath(path)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bg)
    p.drawRect(QRectF(rect.left() + 28, rect.bottom() - 4, 14, 5))

    f = _font(15, True)
    p.setFont(f)
    p.setPen(fg)
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
