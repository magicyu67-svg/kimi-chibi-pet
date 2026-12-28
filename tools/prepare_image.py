import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pet.image_prep import ensure_icon, prepare_image


def main() -> int:
    parser = argparse.ArgumentParser(description="角色立绘抠图与透明裁剪预处理脚本（默认完全离线、不上传任何文件）")
    parser.add_argument("--src", default=str(ROOT / "assets" / "source_character.jpg"), help="原始图片路径（jpg/png/webp）")
    parser.add_argument("--dst", default=str(ROOT / "assets" / "pet.png"), help="输出的透明背景 PNG 路径")
    parser.add_argument("--method", choices=["auto", "floodfill", "rembg"], default="auto",
                        help="auto: 优先 rembg（若已安装），否则内置白底泛洪；floodfill: 纯本地边缘连通泛洪；rembg: 强制使用 rembg")
    parser.add_argument("--padding", type=int, default=8, help="裁剪后四周保留的透明像素边距")
    parser.add_argument("--bg-threshold", type=int, default=32, help="白底泛洪容差（越大去灰影越强，过大可能侵蚀浅灰描边）")
    parser.add_argument("--icon", default="", help="可选：同时生成多尺寸 .ico 图标路径")
    parser.add_argument("--strip-corner-mark", action="store_true", help="清除左下角小角标（用于已带透明通道的立绘）")
    args = parser.parse_args()

    info = prepare_image(args.src, args.dst, method=args.method, padding=args.padding, bg_threshold=args.bg_threshold,
                         strip_corner_mark=args.strip_corner_mark)
    print("抠图完成:", info)
    if args.icon:
        p = ensure_icon(Path(args.dst), Path(args.icon))
        print("图标已生成:", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
