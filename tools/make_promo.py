"""Generate GitHub promotional banners and real-UI showcase images (preserves original character art and real PetWindow rendering)."""
import math
from pathlib import Path
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pet.config import load_config
from pet.image_prep import ensure_all_sprites
from pet.monitor import StatusMonitor
from pet.window import PetWindow
from pet.text_clean import main_display_text

FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"

NAVY_TOP = (19, 25, 54)
NAVY_BOT = (43, 49, 98)
LAV = (199, 182, 255)
LAV_SOFT = (214, 200, 255)
WHITE = (244, 241, 255)
MUTED = (172, 182, 226)
BLUE = (110, 198, 255)
GREEN = (126, 232, 182)
RED = (255, 107, 120)
GOLD = (255, 226, 158)


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def gradient_bg(w, h, top=NAVY_TOP, bot=NAVY_BOT, seed=7):
    yy = np.linspace(0, 1, h)[:, None]
    xx = np.linspace(0, 1, w)[None, :]
    t = np.clip(yy * 0.75 + xx * 0.25, 0, 1)[..., None]
    arr = (np.array(top) * (1 - t) + np.array(bot) * t).astype(np.uint8)
    im = Image.fromarray(arr, mode="RGB").convert("RGBA")

    # soft radial glow on right
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([int(w * 0.50), int(-h * 0.15), int(w * 1.08), int(h * 1.25)], fill=(126, 102, 220, 58))
    glow = glow.filter(ImageFilter.GaussianBlur(110))
    im.alpha_composite(glow)

    rng = random.Random(seed)
    d = ImageDraw.Draw(im)
    for _ in range(70):
        x, y = rng.randint(20, w - 20), rng.randint(20, h - 20)
        r = rng.choice([1, 1, 2, 2, 3])
        c = (*LAV_SOFT, rng.randint(45, 120))
        d.ellipse([x - r, y - r, x + r, y + r], fill=c)
    return im


def sparkle(draw, cx, cy, r, color=GOLD):
    pts = [(cx, cy - r), (cx + r * 0.24, cy - r * 0.24), (cx + r, cy), (cx + r * 0.24, cy + r * 0.24),
           (cx, cy + r), (cx - r * 0.24, cy + r * 0.24), (cx - r, cy), (cx - r * 0.24, cy - r * 0.24)]
    draw.polygon(pts, fill=color)


def crescent(draw, cx, cy, r):
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 236, 178, 230))
    draw.ellipse([cx - r * 0.35, cy - r * 1.05, cx + r * 1.1, cy + r * 0.75], fill=(24, 31, 68, 255))


def round_card(base, box, fill=(28, 37, 76, 235), outline=(178, 162, 240, 170), radius=24, shadow=True):
    x0, y0, x1, y1 = box
    if shadow:
        sh = Image.new("RGBA", base.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle([x0 + 4, y0 + 10, x1 + 4, y1 + 10], radius=radius, fill=(0, 0, 0, 110))
        sh = sh.filter(ImageFilter.GaussianBlur(14))
        base.alpha_composite(sh)
    d = ImageDraw.Draw(base)
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=2)


def pill(draw, x, y, text, fnt, fg=(225, 218, 255), bg=(92, 82, 156, 130), border=None, pad_x=18, h=40):
    w = draw.textlength(text, font=fnt)
    w = w + pad_x * 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg, outline=border)
    bbox = draw.textbbox((0, 0), text, font=fnt)
    th = bbox[3] - bbox[1]
    ty = y + (h - th) / 2 - bbox[1]
    draw.text((x + pad_x, ty), text, font=fnt, fill=fg)
    return x + w


def wrap_px(draw, text, fnt, max_w):
    import re
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9.%/\\+_\-–]*|\s+|.", text)
    lines, cur = [], ""
    for tok in tokens:
        if tok == "\n":
            lines.append(cur.rstrip())
            cur = ""
            continue
        cand = cur + tok
        if draw.textlength(cand.strip() if not cur else cand, font=fnt) > max_w and cur.strip():
            lines.append(cur.rstrip())
            cur = "" if tok.isspace() else tok
        else:
            cur = cand
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def paste_fit(base, img_rgba, box, align="center"):
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    im = img_rgba.copy()
    im.thumbnail((int(bw), int(bh)), Image.Resampling.LANCZOS)
    if align == "bottom":
        px = int(x0 + (bw - im.width) / 2)
        py = int(y1 - im.height)
    elif align == "center":
        px = int(x0 + (bw - im.width) / 2)
        py = int(y0 + (bh - im.height) / 2)
    else:
        px, py = int(x0), int(y0)
    base.alpha_composite(im, (px, py))
    return (px, py, im.width, im.height)


def make_base_sprite():
    im = Image.open(ROOT / "assets" / "pet.png").convert("RGBA")
    return im


def render_real_states(out_dir):
    app = QApplication(sys.argv[:1])
    cfg, cfg_path = load_config(str(ROOT / "config.json"))
    mon = StatusMonitor(cfg["source"], cfg_path.parent)
    mon.demo_forced = True
    sprites = ensure_all_sprites(cfg.get("image", {}), ROOT)

    win = PetWindow(cfg, cfg_path, sprites=sprites, monitor=mon,
                    state_path=out_dir / "_promo_ws.json",
                    icon_path=ROOT / "assets" / "app.ico")
    win.set_always_on_top(False)
    win.move(20, 20)
    win.show()

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def feed(st, action, ctx_u):
        m, tip = main_display_text(st, action, "")
        d = {
            "state": st, "main_text": m, "tooltip": tip,
            "updated_str": "20:30:00", "demo": False, "is_stale": False,
            "action_changed": True, "model_name_text": "K3.2 Flash",
            "model_effort_text": "High", "model_label": "K3.2 Flash · High",
            "context_ratio": ctx_u / 1048576.0, "context_pct": int(ctx_u / 1048576.0 * 100),
            "context_text": f"~{round(ctx_u/1000)}k / 1M（{ctx_u/1048576.0*100:.1f}%）",
            "context_tooltip": f"上下文占用: ~{round(ctx_u/1000)}k / 1M（{ctx_u/1048576.0*100:.1f}%）\n精确 token: {ctx_u:,} / 1,048,576",
        }
        win.on_status(d)

    pump(250)
    results = {}
    specs = [
        ("idle", "idle", "休息中", 120000),
        ("running", "running", "正在修改 pet/window.py", 390000),
        ("success", "success", "已完成修改 window.py", 410000),
        ("permission", "permission", "Run command: python scripts/deploy.py --force", 460000),
    ]
    random.seed(8)
    for key, st, act, ctx in specs:
        win.bubble_until = 0.0
        win.jump_t0 = None
        win.shake_t0 = None
        feed(st, act, ctx)
        pump(1300 if st == "running" else (450 if st in ("success", "permission") else 300))
        tmp_png = out_dir / f"state_{key}.png"
        win.grab().save(str(tmp_png))
        im = Image.open(tmp_png).convert("RGBA")
        im.save(out_dir / f"state_{key}.png")
        alpha_min, alpha_max = im.getchannel("A").getextrema()
        print(f"rendered {key}: size={im.size} alpha=({alpha_min},{alpha_max})")
        results[key] = im

    win.quit_app()
    return results


def gen_social_preview(imgs, out):
    w, h = 1280, 640
    base = gradient_bg(w, h, seed=11)
    d = ImageDraw.Draw(base)
    crescent(d, 92, 62, 22)
    sparkle(d, 138, 36, 10, GOLD)

    x = 150
    pill(d, x, 50, "PySide6 · Windows 桌面宠物", font(20, True), fg=(226, 216, 255), bg=(96, 82, 170, 150), pad_x=18, h=38)
    d.text((x - 4, 112), "K 酱桌面宠物", font=font(80, True), fill=WHITE)
    d.text((x, 220), "把 Kimi 的真实工作状态，放在桌面上", font=font(32, True), fill=LAV)

    bullets = [
        "真实事件联动：休息 / 工作 / 完成 / 需要授权",
        "模型与思考强度实时跟随 + 上下文圆环",
        "透明区域鼠标穿透 · 单实例 · 免安装单文件",
    ]
    by = 302
    for b in bullets:
        d.ellipse([x + 2, by + 11, x + 12, by + 21], fill=LAV)
        d.text((x + 24, by), b, font=font(23), fill=(224, 228, 252))
        by += 48

    bx = x
    for t in ("无假进度", "本地运行", "支持 JSON / 日志源"):
        bx = pill(d, bx, 486, t, font(19, True), fg=(200, 236, 218), bg=(46, 96, 86, 150), pad_x=16, h=38) + 14

    # right glow + main character
    glow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([820, 70, 1230, 560], fill=(150, 126, 255, 80))
    glow = glow.filter(ImageFilter.GaussianBlur(50))
    base.alpha_composite(glow)
    pet = Image.open(ROOT / "assets" / "pet.png").convert("RGBA")
    paste_fit(base, pet, (830, 35, 1235, 615), align="bottom")

    # small floating accent chips next to character
    d = ImageDraw.Draw(base)
    pill(d, 806, 92, "工作中", font(20, True), fg=(202, 235, 255), bg=(38, 110, 192, 225), pad_x=18, h=42)
    pill(d, 1080, 520, "完成啦！", font(20, True), fg=(182, 244, 210), bg=(58, 122, 102, 235), pad_x=18, h=42)

    sparkle(d, 800, 230, 14, GOLD)
    sparkle(d, 1210, 170, 11, LAV)
    base.convert("RGB").save(out / "github_social_preview.png", quality=95)


def gen_hero_banner(imgs, out):
    w, h = 1600, 720
    base = gradient_bg(w, h, seed=22)
    d = ImageDraw.Draw(base)
    crescent(d, 84, 78, 24)
    sparkle(d, 130, 42, 10, GOLD)

    x = 64
    d.text((x + 46, 52), "K 酱 · Kimi Code 桌面宠物", font=font(60, True), fill=WHITE)
    d.text((x, 142), "不编进度，不报假动作。她只告诉你 Kimi 真正在做什么。", font=font(27, True), fill=LAV)

    chips = [
        ("真实事件状态机", "工作中 · 休息中 · 已完成 · 需要授权"),
        ("模型 & 上下文圆环", "选择器实时跟随，占用自动变色"),
        ("干净桌面交互", "空白像素穿透 · 双击藏人 · 立绘切换淡入淡出"),
        ("完全本地 & 可定制", "离线抠图 · 支持 JSON / 正则日志源"),
    ]
    cy = 225
    for i, (t, sub) in enumerate(chips):
        col = i % 2
        row = i // 2
        bx = x + col * 345
        by = cy + row * 118
        round_card(base, (bx, by, bx + 332, by + 98), fill=(31, 40, 86, 225), outline=(160, 145, 235, 120), radius=18, shadow=False)
        d = ImageDraw.Draw(base)
        d.text((bx + 18, by + 14), t, font=font(22, True), fill=WHITE)
        d.text((bx + 18, by + 52), sub, font=font(16), fill=(190, 198, 238))

    round_card(base, (x, 488, x + 670, 566), fill=(14, 20, 44, 220), outline=(130, 145, 210, 130), radius=14, shadow=False)
    d = ImageDraw.Draw(base)
    d.text((x + 22, 510), "Python 3.11+ · PySide6 · PyInstaller 单文件 exe", font=font(23, True), fill=(196, 232, 255))

    # soft floor glow
    glow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([730, 560, 1560, 710], fill=(150, 130, 255, 75))
    glow = glow.filter(ImageFilter.GaussianBlur(36))
    base.alpha_composite(glow)

    work = Image.open(ROOT / "assets" / "pet_work.png").convert("RGBA")
    rest = Image.open(ROOT / "assets" / "pet_rest.png").convert("RGBA")
    stand = Image.open(ROOT / "assets" / "pet.png").convert("RGBA")
    paste_fit(base, work, (745, 165, 1085, 615), align="bottom")
    paste_fit(base, rest, (1240, 260, 1560, 615), align="bottom")
    paste_fit(base, stand, (1010, 45, 1325, 620), align="bottom")

    d = ImageDraw.Draw(base)
    pill(d, 835, 632, "工作中 · 电脑办公", font(18, True), fg=(202, 235, 255), bg=(38, 110, 192, 210), pad_x=16, h=38)
    pill(d, 1095, 632, "已完成 · 默认立绘", font(18, True), fg=(182, 244, 210), bg=(58, 122, 102, 215), pad_x=16, h=38)
    pill(d, 1352, 632, "休息中 · 云朵睡觉", font(18, True), fg=(226, 216, 255), bg=(92, 82, 156, 210), pad_x=16, h=38)

    sparkle(d, 760, 120, 16, GOLD)
    sparkle(d, 1525, 140, 12, LAV)
    sparkle(d, 1215, 88, 10, LAV_SOFT)
    base.convert("RGB").save(out / "hero_banner.png", quality=95)


def gen_states_showcase(imgs, out):
    w, h = 1800, 1160
    base = gradient_bg(w, h, top=(18, 24, 52), bot=(36, 42, 84), seed=33)
    d = ImageDraw.Draw(base)
    tw = d.textlength("四种状态 · 真实联动", font=font(54, True))
    d.text(((w - tw) / 2, 46), "四种状态 · 真实联动", font=font(54, True), fill=WHITE)
    sub = "以下人物与卡片全部由程序真实窗口渲染 · 深藏蓝＋淡薰衣草紫 · 不显示百分比进度条"
    sw = d.textlength(sub, font=font(25))
    d.text(((w - sw) / 2, 122), sub, font=font(25), fill=LAV_SOFT)

    panels = [
        ("idle", "休息中", "云朵睡觉立绘 + 慢速呼吸", [
            "取消任务 / 无任务时自动进入休息状态",
            "图二云朵立绘 + 固定「休息中」文案",
            "右键可切手动休息，新任务自动恢复",
        ], LAV, (178, 162, 240, 175)),
        ("running", "工作中", "电脑前办公立绘 + 蓝色胶囊", [
            "蓝色状态胶囊（与绿色已完成同规格）",
            "模型与思考强度标签实时跟随选择器",
            "上下文圆环三档变色，粒子轻微浮动",
        ], BLUE, (94, 196, 255, 190)),
        ("success", "已完成", "保留原立绘 + 完成气泡", [
            "turn.ended 真实完成事件触发",
            "原默认立绘不变，轻跳两下 +「完成啦！」",
            "主文本展示最后一步的完成信息",
        ], GREEN, (126, 232, 182, 180)),
        ("permission", "需要授权", "抱臂立绘 + 我没权限气泡", [
            "读取本地 interactions 待授权接口",
            "红色胶囊 + 抱臂立绘 +「我没权限」",
            "你批准/拒绝后自动切回工作中",
        ], RED, (232, 82, 98, 195)),
    ]

    positions = [(60, 200), (920, 200), (60, 670), (920, 670)]
    for (key, label, tagline, bullets, accent, border), (px, py) in zip(panels, positions):
        pw, ph = 820, 440
        round_card(base, (px, py, px + pw, py + ph), fill=(25, 33, 70, 235), outline=border, radius=26)
        d = ImageDraw.Draw(base)
        d.ellipse([px + 26, py + 28, px + 46, py + 48], fill=accent)
        d.text((px + 58, py + 20), label, font=font(36, True), fill=WHITE)
        d.text((px + 28, py + 80), tagline, font=font(22, True), fill=accent)

        by = py + 145
        for b in bullets:
            lines = wrap_px(d, b, font(21), 430)
            for idx, ln in enumerate(lines):
                if idx == 0:
                    d.text((px + 30, by), "· ", font=font(22, True), fill=accent)
                d.text((px + 52, by), ln, font=font(21), fill=(220, 225, 250))
                by += 34
            by += 12

        # paste real rendered widget on right
        paste_fit(base, imgs[key], (px + 490, py + 14, px + pw - 16, py + ph - 12), align="center")

    base.convert("RGB").save(out / "states_showcase.png", quality=95)


def gen_feature_details(imgs, out):
    w, h = 1600, 980
    base = gradient_bg(w, h, top=(18, 24, 52), bot=(38, 44, 88), seed=44)
    d = ImageDraw.Draw(base)
    d.text((60, 44), "看得见的真实：模型标签、思考强度与上下文圆环", font=font(44, True), fill=WHITE)
    d.text((62, 110), "所有信息来自 Kimi Code 本地内置回环接口与事件日志，不硬编码、不 mock。", font=font(24), fill=LAV_SOFT)

    # Left panel: card closeup + 3 detail blocks
    round_card(base, (60, 175, 775, 925), fill=(25, 33, 70, 235), outline=(178, 162, 240, 160), radius=26)
    d = ImageDraw.Draw(base)
    card_render = imgs["running"]
    cw, ch = card_render.size
    # crop bottom card region (logical y 430..566 at DPR2 => 860..1132)
    card_crop = card_render.crop((int(cw * 0.04), int(ch * 0.76), int(cw * 0.96), int(ch * 0.995)))
    card_crop.thumbnail((640, 220), Image.Resampling.LANCZOS)
    base.alpha_composite(card_crop, (int(100 + (635 - card_crop.width) / 2), 205))

    details = [
        ("1", "模型 + 思考强度标签", "12px 加粗 · 思考强度红色高亮 · 左下角选择器切换自动跟随，过长自动省略不撑宽卡片。"),
        ("2", "上下文占用圆环", "外径 32px 加粗圆环，与右侧上下文面板同源；<50% 绿 / 50–80% 黄 / >80% 红。"),
        ("3", "干净准确的文本显示", "自动去除 ANSI 色码与多余空白，路径只显文件名；悬停显示完整路径与精确 token。"),
    ]
    yy = 448
    for num, title, body in details:
        round_card(base, (92, yy, 742, yy + 140), fill=(35, 45, 94, 210), outline=(150, 136, 225, 100), radius=18, shadow=False)
        d = ImageDraw.Draw(base)
        d.ellipse([112, yy + 20, 150, yy + 58], fill=(108, 92, 196, 255))
        nw = d.textlength(num, font=font(22, True))
        d.text((131 - nw / 2, yy + 25), num, font=font(22, True), fill=WHITE)
        d.text((166, yy + 20), title, font=font(24, True), fill=WHITE)
        ly = yy + 64
        for ln in wrap_px(d, body, font(19), 550):
            d.text((112, ly), ln, font=font(19), fill=(206, 214, 248))
            ly += 30
        yy += 156

    # Right panel: real data flow & privacy
    round_card(base, (815, 175, 1540, 925), fill=(25, 33, 70, 235), outline=(178, 162, 240, 160), radius=26)
    d = ImageDraw.Draw(base)
    d.text((850, 205), "真实数据流与隐私边界", font=font(34, True), fill=WHITE)
    d.text((850, 254), "StatusProvider 接口与界面分离 · 2 秒增量轮询", font=font(21), fill=LAV_SOFT)

    sources = [
        ("Kimi 本地内置回环接口", "http://127.0.0.1（模型 / 上下文 / 待授权项）", (40, 112, 190, 150)),
        ("wire.jsonl 事件流增量读取", "tool.call 真实动作 · 处理半行/截断/轮替", (92, 82, 156, 150)),
        ("本地 JSON 文件 / 正则日志", "字段与状态映射可配置 · 支持自定义源", (58, 122, 102, 140)),
    ]
    sy = 312
    for title, sub, bg in sources:
        round_card(base, (850, sy, 1210, sy + 92), fill=bg, outline=(200, 188, 255, 110), radius=16, shadow=False)
        d = ImageDraw.Draw(base)
        d.text((868, sy + 13), title, font=font(21, True), fill=WHITE)
        d.text((868, sy + 49), sub, font=font(15), fill=(226, 228, 250))
        d.polygon([(1222, sy + 34), (1252, sy + 46), (1222, sy + 58)], fill=LAV)
        sy += 108

    # Provider hub
    round_card(base, (1270, 335, 1505, 545), fill=(74, 62, 140, 210), outline=(206, 188, 255, 170), radius=20, shadow=False)
    d = ImageDraw.Draw(base)
    for i, txt in enumerate(("StatusProvider", "2 秒轮询", "ANSI / 路径清洗", "动作去重防刷屏", "超时回休息中")):
        fnt = font(21 if i == 0 else 18, i == 0)
        tw = d.textlength(txt, font=fnt)
        d.text((1387 - tw / 2, 358 + i * 36), txt, font=fnt, fill=WHITE)

    # security shield banner at bottom right
    round_card(base, (850, 665, 1505, 892), fill=(24, 54, 54, 200), outline=(110, 220, 170, 150), radius=22, shadow=False)
    d = ImageDraw.Draw(base)
    # draw simple shield polygon
    sx, sy2 = 895, 708
    d.polygon([(sx, sy2 - 26), (sx + 24, sy2 - 16), (sx + 24, sy2 + 8), (sx, sy2 + 28), (sx - 24, sy2 + 8), (sx - 24, sy2 - 16)], fill=(110, 232, 175, 235))
    d.line([(sx - 10, sy2), (sx - 2, sy2 + 10), (sx + 12, sy2 - 8)], fill=(20, 50, 40, 255), width=4)

    d.text((940, 688), "隐私与安全承诺", font=font(24, True), fill=(176, 248, 214))
    notes = [
        "• 不读取账号凭证，不访问 Kimi 云端账号接口",
        "• 本地令牌仅发往严格校验过的 127.0.0.1",
        "• 默认抠图纯本地算法，不上传任何图片",
        "• 无需管理员权限，不装后台服务",
    ]
    ny = 738
    for n in notes:
        d.text((880, ny), n, font=font(20), fill=(222, 246, 236))
        ny += 37

    base.convert("RGB").save(out / "feature_details.png", quality=95)


def main():
    promo_dir = ROOT / "assets" / "promo"
    promo_dir.mkdir(parents=True, exist_ok=True)
    states = render_real_states(promo_dir)
    gen_social_preview(states, promo_dir)
    gen_hero_banner(states, promo_dir)
    gen_states_showcase(states, promo_dir)
    gen_feature_details(states, promo_dir)
    print("ALL_PROMO_GENERATED in", promo_dir)


if __name__ == "__main__":
    main()
