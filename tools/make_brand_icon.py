"""生成「数字花园」品牌图标资产。

图形：K1 像素叶 + 弧柄 + 两片小叶（在 brand-icon-demo-4.html 中定稿）
  - 像素叶 5 阶菱形，主色 #37b98a / 高光 #6fe0a3 / 小叶 #4ad39a
  - 弧柄 M63 86c1 8 4 13 9 17
  - 小叶 POS_A：左 (63.5,93.6,-75,0.82) 右 (69.6,99.2,70,0.82)

产物（web/assets/）：
  favicon.png      256×256
  favicon-64.png    64×64
  app.ico          16/24/32/48/64/128/256 多尺寸

做法：每个尺寸都用无头浏览器原生渲染（透明底），不做二次缩放，
      再手工拼 ICO 容器，避免 Pillow 的 ICO 只能从单图重采样。

用法：  .venv/Scripts/python.exe tools/make_brand_icon.py
"""

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "web" / "assets"

BG = "#141826"
G1 = "#37b98a"
G2 = "#6fe0a3"
G3 = "#4ad39a"
DOT = "#232c3f"

CORNERS = f"""<g fill="{DOT}">
  <rect x="22" y="22" width="6" height="6" rx="1.5"/>
  <rect x="100" y="22" width="6" height="6" rx="1.5"/>
  <rect x="22" y="100" width="6" height="6" rx="1.5"/>
  <rect x="100" y="100" width="6" height="6" rx="1.5"/>
</g>"""

LEAF = f"""<g fill="{G1}">
  <rect x="58" y="28" width="10" height="10" rx="2"/>
  <rect x="46" y="40" width="10" height="10" rx="2"/>
  <rect x="58" y="40" width="10" height="10" rx="2"/>
  <rect x="70" y="40" width="10" height="10" rx="2"/>
  <rect x="34" y="52" width="10" height="10" rx="2"/>
  <rect x="46" y="52" width="10" height="10" rx="2"/>
  <rect x="58" y="52" width="10" height="10" rx="2"/>
  <rect x="70" y="52" width="10" height="10" rx="2"/>
  <rect x="82" y="52" width="10" height="10" rx="2"/>
  <rect x="46" y="64" width="10" height="10" rx="2"/>
  <rect x="58" y="64" width="10" height="10" rx="2"/>
  <rect x="70" y="64" width="10" height="10" rx="2"/>
  <rect x="58" y="76" width="10" height="10" rx="2"/>
</g>
<g fill="{G2}">
  <rect x="58" y="40" width="10" height="10" rx="2"/>
  <rect x="46" y="52" width="10" height="10" rx="2"/>
  <rect x="58" y="52" width="10" height="10" rx="2"/>
  <rect x="70" y="52" width="10" height="10" rx="2"/>
  <rect x="58" y="64" width="10" height="10" rx="2"/>
</g>"""

STEM = f'<path d="M63 86c1 8 4 13 9 17" fill="none" stroke="{G1}" stroke-width="4" stroke-linecap="round"/>'

LEAFLET = '<path d="M0 0c-3.3-3.8-3.3-8.8 0-12.2 3.3 3.4 3.3 8.4 0 12.2z" fill="{c}" transform="translate({x} {y}) rotate({a}) scale({s})"/>'

SMALL = (
    LEAFLET.format(x=63.5, y=93.6, a=-75, s=0.82, c=G3)
    + LEAFLET.format(x=69.6, y=99.2, a=70, s=0.82, c=G3)
)

SVG_BODY = (
    f'<rect width="128" height="128" rx="26" fill="{BG}"/>'
    + CORNERS + LEAF + STEM + SMALL
)

ICO_SIZES = [16, 20, 24, 32, 36, 40, 48, 64, 128, 256]

# 小尺寸直接按设备像素重画：128 单位设计里叶块 10 单位、块间留 2 单位缝，
# 缩到 32px 时块宽只有 2.5px、缝 0.5px，全落在半像素上，抗锯齿必然糊成一片
# （实测 crispEdges 更糟：行缝吸附不一致，叶子会变成一排竖条）。
# 这几档绕开 SVG，用整数像素栅格画：块宽、缝宽、柄粗全取整，边都落在像素格上。
# 值 = (块宽, 缝宽)，按 10/128 的比例就近取整，并保证 5 块总宽不超过画布 55%。
PIXEL_PLAN = {16: (1, 0), 20: (2, 0), 24: (2, 0),
              32: (3, 0), 36: (3, 0), 40: (3, 0), 48: (4, 0)}

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def find_browser() -> str:
    for p in EDGE_CANDIDATES:
        if Path(p).exists():
            return p
    raise SystemExit("[x] 找不到 Edge / Chrome，无法渲染")


def page(size: int) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;background:transparent;overflow:hidden}}
svg{{display:block}}
</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="{size}" height="{size}">
{SVG_BODY}
</svg></body></html>"""


def render(browser: str, size: int, out: Path, tmp: Path) -> Path:
    html = tmp / f"icon_{size}.html"
    html.write_text(page(size), encoding="utf-8")
    # 目录里不能有中文怪字符问题，直接用 file URI
    url = html.as_uri()
    subprocess.run(
        [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--default-background-color=00000000",
            f"--window-size={size},{size}",
            f"--screenshot={out}",
            url,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    img = Image.open(out)
    if img.size != (size, size):
        raise SystemExit(f"[x] {size}px 渲染尺寸不对：{img.size}")
    return out


def _dib_frame(img: Image.Image) -> bytes:
    """把一张 RGBA 位图编码成 ICO 里的传统 DIB 帧（BITMAPINFOHEADER + XOR + AND）。

    .NET 的 System.Drawing.Icon 与 Windows 任务栏都吃这种格式，比全 PNG 帧稳妥。
    行序自下而上、每像素 BGRA；AND 掩码按 1bpp、每行补齐到 4 字节，
    alpha 为 0 的像素置 1（全透明），其余置 0 —— 32bpp 下系统用 alpha 通道混合，
    掩码只是格式完整性要求。
    """
    img = img.convert("RGBA")
    w, h = img.size
    px = img.load()

    xor = bytearray()
    for y in range(h - 1, -1, -1):
        for x in range(w):
            r, g, b, a = px[x, y]
            xor += bytes((b, g, r, a))

    stride = ((w + 31) // 32) * 4
    mask = bytearray()
    for y in range(h - 1, -1, -1):
        line = bytearray(stride)
        for x in range(w):
            if px[x, y][3] == 0:
                line[x >> 3] |= 0x80 >> (x & 7)
        mask += line

    header = struct.pack(
        "<IiiHHIIiiII",
        40,            # biSize
        w,             # biWidth
        h * 2,         # biHeight：XOR 与 AND 各一份，故为两倍
        1,             # biPlanes
        32,            # biBitCount
        0,             # biCompression = BI_RGB
        len(xor) + len(mask),   # biSizeImage
        0, 0, 0, 0,    # 分辨率 / 调色板 / 重要色
    )
    return header + bytes(xor) + bytes(mask)


def pixel_frame(size: int, block: int, gap: int) -> Image.Image:
    """按整数像素栅格画 16/24/32/48 这四档，坐标全部落在整像素上。

    结构照 128 版原样：圆角方底 → 四角小点 → 5 阶菱形叶（中心十字高光）
    → 向右下弯的柄 → 两片小叶（只在 32 以上画，再小就是噪点）。
    """
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1],
                        radius=max(2, round(26 * size / 128)), fill=BG)

    pitch = block + gap
    span = 5 * pitch - gap                    # 叶宽 = 叶高
    left = (size - span) // 2
    stem_len = max(1, round(17 * size / 128))
    top = max(1, (size - span - stem_len) // 2)

    def cell(cx: int, cy: int, w: int, h: int, color: str) -> None:
        d.rectangle([cx, cy, cx + w - 1, cy + h - 1], fill=color)

    # 叶片：每行 1/3/5/3/1 块，行内居中
    for row, n in enumerate((1, 3, 5, 3, 1)):
        first = (5 - n) // 2
        for k in range(n):
            cell(left + (first + k) * pitch, top + row * pitch, block, block, G1)
    # 高光：正中一块 + 上下左右各一块
    for col, row in ((2, 1), (1, 2), (2, 2), (3, 2), (2, 3)):
        cell(left + col * pitch, top + row * pitch, block, block, G2)

    # 四角小点：22/128 处，1px
    if size >= 32:
        m = round(22 * size / 128)
        for cx, cy in ((m, m), (size - 1 - m, m), (m, size - 1 - m),
                       (size - 1 - m, size - 1 - m)):
            cell(cx, cy, 1, 1, DOT)

    # 柄：自叶底中心向右下弯，1~2px 宽。逐行取点并横向搭桥，
    # 否则 1px 细线在斜向处只剩角点相连，看上去是一串虚线。
    cx0 = left + 2 * pitch + block // 2
    y0 = top + span
    dx = max(1, round(9 * size / 128))
    thick = 2 if size >= 32 else 1
    prev = cx0
    for i in range(stem_len + 1):
        t = i / max(1, stem_len)
        x = cx0 + round(dx * t * t)
        lo, hi = (x, prev) if x <= prev else (prev, x)
        cell(lo, y0 + i, hi - lo + thick, 1, G1)
        prev = x
    # 两片小叶：左片上缘贴住柄（2×3，比 2×2 更像叶），右片在柄的下段（32 以上才画）
    if size >= 32:
        ls = max(2, block - 1)
        i1 = max(1, stem_len // 3)
        cell(cx0 - ls, y0 + i1, ls, ls + 1, G3)
        i2 = max(1, stem_len - 2)
        cell(cx0 + dx - 1, y0 + i2, ls, ls, G3)
    return img


def write_ico(frames: dict[int, tuple[Image.Image, bytes | None]], out: Path) -> None:
    """把各尺寸帧直接拼成多尺寸 ICO。

    不交给 Pillow 的 ICO 写入器：它只能拿一张主图重采样，16/24/32/48 全是
    256px 缩下来的，任务栏 32px 上叶块发糊、弧柄糊成一团。这里每档都是
    该尺寸自己的位图（≤48 走像素栅格，≥64 走浏览器原生渲染）。

    256 那档按惯例仍写 PNG 帧（体积小、Vista 起系统直接支持）；
    128 及以下写 DIB 帧，兼容所有读 HICON 的老路径。
    """
    entries = []
    blobs = bytearray()
    offset = 6 + 16 * len(ICO_SIZES)

    for size in ICO_SIZES:
        img, png = frames[size]
        data = png if png else _dib_frame(img)
        entries.append(
            struct.pack(
                "<BBBBHHII",
                0 if size >= 256 else size,   # 宽（256 记 0）
                0 if size >= 256 else size,   # 高（256 记 0）
                0, 0,                          # 调色板数 / 保留
                1, 32,                         # planes / bpp
                len(data), offset,
            )
        )
        offset += len(data)
        blobs += data

    header = struct.pack("<HHH", 0, 1, len(ICO_SIZES))
    out.write_bytes(header + b"".join(entries) + bytes(blobs))


def main() -> int:
    browser = find_browser()
    ASSETS.mkdir(parents=True, exist_ok=True)

    made: dict[int, tuple[Image.Image, bytes | None]] = {}
    with tempfile.TemporaryDirectory(prefix="brand_icon_") as td:
        tmp = Path(td)
        for size in ICO_SIZES:
            if size in PIXEL_PLAN:
                block, gap = PIXEL_PLAN[size]
                made[size] = (pixel_frame(size, block, gap), None)
                continue
            path = render(browser, size, tmp / f"render_{size}.png", tmp)
            png = path.read_bytes() if size >= 256 else None
            made[size] = (Image.open(path).convert("RGBA"), png)

        shutil.copyfile(tmp / "render_256.png", ASSETS / "favicon.png")
        shutil.copyfile(tmp / "render_64.png", ASSETS / "favicon-64.png")
        write_ico(made, ASSETS / "app.ico")

    for name in ("favicon.png", "favicon-64.png", "app.ico"):
        p = ASSETS / name
        print(f"  {name:16s} {p.stat().st_size:7d} B")
    print(f"[ok] {ASSETS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
