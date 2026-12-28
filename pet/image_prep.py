import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .config import app_dir, bundle_dir, writable_dir, runtime_data_dir, _in_meipass

log = logging.getLogger(__name__)

SENTINEL = (255, 0, 255)


def _existing_alpha_ok(img: Image.Image) -> bool:
    a = np.asarray(img.getchannel("A"))
    return bool((a < 250).mean() > 0.05)


def _floodfill_cutout(rgb: np.ndarray, bg_threshold: int) -> np.ndarray:
    h, w, _ = rgb.shape
    work = Image.fromarray(rgb, mode="RGB")
    minc = rgb.min(axis=2)
    maxc = rgb.max(axis=2)
    seedable = (minc >= 235) & ((maxc - minc) <= 25)

    step = max(4, min(h, w) // 160)
    coords = []
    for x in range(0, w, step):
        coords.extend([(x, 0), (x, h - 1)])
    for y in range(0, h, step):
        coords.extend([(0, y), (w - 1, y)])
    for pt in coords:
        if seedable[pt[1], pt[0]]:
            ImageDraw.floodfill(work, pt, SENTINEL, thresh=bg_threshold)

    work_arr = np.asarray(work)
    bg = np.all(work_arr == np.array(SENTINEL, dtype=np.uint8), axis=2)

    b_minus_r = rgb[..., 2].astype(np.int16) - rgb[..., 0].astype(np.int16)
    yy = np.arange(h)[:, None]
    sh = (minc >= 200) & ((maxc - minc) <= 26) & (b_minus_r >= -1) & (yy >= int(h * 0.86))
    sh_img = Image.fromarray(sh.astype(np.uint8) * 255, mode="L").copy()
    sh_w, sh_h = sh_img.size
    for x in range(0, sh_w, step):
        for y in (sh_h - 1, sh_h - 2, sh_h - 3, sh_h - 8):
            if sh[y, x]:
                ImageDraw.floodfill(sh_img, (x, y), 128, thresh=0)
    sh_arr = np.asarray(sh_img)
    bg |= (sh_arr == 128) & sh

    fg_mask = _drop_small_components(~bg, min_area=800)
    fg_img = Image.fromarray(fg_mask.astype(np.uint8) * 255, mode="L").copy()
    fg_img = fg_img.filter(ImageFilter.MedianFilter(3))
    alpha_img = fg_img.filter(ImageFilter.GaussianBlur(0.7))
    alpha = np.asarray(alpha_img).astype(np.float32)

    a_f = (alpha / 255.0)[..., None]
    safe_a = np.clip(a_f, 0.05, 1.0)
    unmixed = np.clip((rgb.astype(np.float32) - (1.0 - a_f) * 255.0) / safe_a, 0, 255)
    out_rgb = rgb.astype(np.float32).copy()
    semi = (a_f[..., 0] > 0.02) & (a_f[..., 0] < 0.99)
    out_rgb[semi] = unmixed[semi]
    out_alpha = alpha.copy()
    out_alpha[out_alpha < 10] = 0
    out_alpha[out_alpha > 245] = 255
    rgba = np.dstack([out_rgb.astype(np.uint8), out_alpha.astype(np.uint8)])
    return rgba


def _drop_small_components(fg: np.ndarray, min_area: int = 800) -> np.ndarray:
    h, w = fg.shape
    runs = []
    prev_row_runs = []
    parent = []
    sizes = []

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for y in range(h):
        row = fg[y].astype(np.int8)
        diff = np.diff(np.concatenate(([0], row, [0])))
        starts = np.where(diff == 1)[0]
        ends = np.where(diff == -1)[0]
        cur = []
        for s, e in zip(starts, ends):
            idx = len(runs)
            runs.append((y, int(s), int(e)))
            parent.append(idx)
            sizes.append(int(e - s))
            cur.append(idx)
            for pidx in prev_row_runs:
                _, ps, pe = runs[pidx]
                if pe > s and ps < e:
                    ra, rb = find(idx), find(pidx)
                    if ra != rb:
                        parent[rb] = ra
                        sizes[ra] += sizes[rb]
        prev_row_runs = cur

    root_areas = {}
    for i in range(len(runs)):
        r = find(i)
        root_areas[r] = root_areas.get(r, 0) + runs[i][2] - runs[i][1]
    keep_roots = {r for r, area in root_areas.items() if area >= min_area}
    if not keep_roots:
        return fg
    out = np.zeros_like(fg)
    for i, (y, s, e) in enumerate(runs):
        if find(i) in keep_roots:
            out[y, s:e] = True
    return out


def _rembg_cutout(src_path: Path) -> Image.Image:
    from rembg import remove
    with open(src_path, "rb") as f:
        return Image.open(remove(f.read())).convert("RGBA")


def prepare_image(src_path: str | Path, dst_path: str | Path, method: str = "auto",
                  padding: int = 8, bg_threshold: int = 32, strip_corner_mark: bool = False) -> dict:
    src_path = Path(src_path)
    dst_path = Path(dst_path)
    if not src_path.exists():
        raise FileNotFoundError(f"角色原图不存在: {src_path}")

    pre_img = Image.open(src_path).convert("RGBA")
    if method != "rembg" and _existing_alpha_ok(pre_img):
        arr = np.asarray(pre_img).copy()
        arr[arr[..., 3] < 10, 3] = 0
        if strip_corner_mark:
            hh, ww = arr.shape[:2]
            arr[int(hh * 0.93):, :int(ww * 0.14), 3] = 0
        out = Image.fromarray(arr, mode="RGBA")
        method_used = "existing_alpha"
    else:
        method_used = "floodfill"
        if method in ("auto", "rembg"):
            try:
                out = _rembg_cutout(src_path)
                method_used = "rembg"
            except ImportError as e:
                if method == "rembg":
                    raise RuntimeError("未安装 rembg，请运行 pip install -r requirements-rembg.txt，或使用 --method floodfill") from e
                method_used = "floodfill"
        if method_used == "floodfill":
            rgba = _floodfill_cutout(np.asarray(pre_img.convert("RGB")), bg_threshold)
            out = Image.fromarray(rgba, mode="RGBA")

    alpha = out.getchannel("A")
    solid = alpha.point(lambda v: 255 if v > 10 else 0)
    bbox = solid.getbbox()
    if bbox is None:
        raise RuntimeError("抠图结果为空，请检查原图或调整 bg_threshold / 使用 rembg")
    l, t, r, b = bbox
    pad = int(padding)
    l = max(0, l - pad)
    t = max(0, t - pad)
    r = min(out.width, r + pad)
    b = min(out.height, b + pad)
    cropped = out.crop((l, t, r, b))

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    cropped.save(dst_path, format="PNG")
    info = {
        "source": str(src_path),
        "output": str(dst_path),
        "method": method_used,
        "size": [cropped.width, cropped.height],
    }
    log.info("图片预处理完成: %s", info)
    return info


def ensure_icon(cutout_path: Path, icon_path: Path) -> Path | None:
    try:
        img = Image.open(cutout_path).convert("RGBA")
        canvas = Image.new("RGBA", (img.width, img.height), (0, 0, 0, 0))
        canvas.paste(img, (0, 0), img)
        canvas.save(icon_path, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        return icon_path
    except Exception as e:
        log.warning("生成图标失败: %s", e)
        return None


def resolve_character_paths(image_cfg: dict, base_dir: Path) -> tuple[Path, Path]:
    image_cfg = image_cfg or {}
    explicit = (image_cfg.get("source_path") or "").strip()
    candidates = []
    if explicit:
        p = Path(explicit).expanduser()
        candidates.append(p if p.is_absolute() else base_dir / p)
    candidates.extend([
        base_dir / "assets" / "source_character.jpg",
        base_dir / "assets" / "source_character.png",
        app_dir() / "assets" / "source_character.jpg",
        bundle_dir() / "assets" / "source_character.jpg",
        bundle_dir() / "assets" / "source_character.png",
    ])
    src = next((p for p in candidates if p and p.exists()), candidates[0])

    out_dir = runtime_data_dir() / "assets"
    if _in_meipass(out_dir):
        out_dir = writable_dir() / "assets"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        probe = out_dir / ".write_probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError:
        out_dir = writable_dir() / "assets"
    return src, out_dir / "pet.png"


def ensure_prepared_character(image_cfg: dict, base_dir: Path, force: bool = False) -> Path:
    src, dst = resolve_character_paths(image_cfg, base_dir)
    need = force or not dst.exists()
    if not need and src.exists():
        try:
            if src.stat().st_mtime > dst.stat().st_mtime:
                need = True
        except OSError:
            pass
    if need or not dst.exists():
        info = prepare_image(
            src, dst,
            method=image_cfg.get("method", "auto"),
            padding=int(image_cfg.get("padding", 8)),
            bg_threshold=int(image_cfg.get("bg_threshold", 32)),
        )
        ensure_icon(dst, dst.parent / "app.ico")
        return Path(info["output"])
    return dst


def ensure_all_sprites(image_cfg: dict, base_dir: Path, force: bool = False) -> dict[str, Path]:
    base = ensure_prepared_character(image_cfg, base_dir, force)
    out_dir = base.parent
    variants = [
        ("running", "work_source_path", "work_source.png", "pet_work.png", True),
        ("idle", "rest_source_path", "rest_source.png", "pet_rest.png", True),
        ("permission", "permission_source_path", "permission_source.png", "pet_permission.png", False),
    ]
    result = {"success": base, "error": base, "running": base, "idle": base, "permission": base}
    for key, cfg_key, src_name, out_name, strip_mark in variants:
        explicit = ((image_cfg or {}).get(cfg_key) or "").strip()
        cands = []
        if explicit:
            p = Path(explicit).expanduser()
            cands.append(p if p.is_absolute() else base_dir / p)
        cands.extend([
            base_dir / "assets" / src_name,
            app_dir() / "assets" / src_name,
            bundle_dir() / "assets" / src_name,
            bundle_dir() / "assets" / out_name,
        ])
        src = next((p for p in cands if p and p.exists()), None)
        dst = out_dir / out_name
        if src is None and dst.exists():
            result[key] = dst
            continue
        if src is None:
            continue
        need = force or not dst.exists()
        if not need:
            try:
                need = src.stat().st_mtime > dst.stat().st_mtime
            except OSError:
                pass
        try:
            if need:
                prepare_image(src, dst, method="floodfill", padding=10, strip_corner_mark=strip_mark)
            result[key] = dst
        except Exception as e:
            log.warning("变体立绘处理失败，回退默认立绘: %s", e)
    return result
