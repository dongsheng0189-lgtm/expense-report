#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_icons.py — 以 Pillow 程式化繪製「iOS 計算機風」PWA App 圖示。

用途：
  本 App 對外偽裝成「計算機」，圖示必須維持偽裝、看起來就是 iOS 計算機，
  因此絕不可放公司 / 報表 logo。環境無 SVG 工具（僅 Pillow 12.x），
  故用 Pillow 直接畫圓形按鍵格 + 顯示區數字，輸出 PNG。

輸出檔（存到 app/static/icons/）：
  icon-192.png          (192x192)  manifest purpose="any"，滿版、四周留約 8~10% 邊
  icon-512.png          (512x512)  manifest purpose="any"，符號盡量畫清楚
  icon-192-maskable.png (192x192)  manifest purpose="maskable"，內容縮進內側 ~80% 安全區
  icon-512-maskable.png (512x512)  manifest purpose="maskable"，同上
  icon-180.png          (180x180)  iOS apple-touch-icon

視覺規格：
  - 背景純黑 #000（與 manifest theme/background 一致）
  - 上方顯示區：右對齊白色數字
  - 下方 4 欄 x 5 列圓形按鍵，對齊 iOS 佈局：
      [AC ± % ÷] [7 8 9 x] [4 5 6 -] [1 2 3 +] [0 . =]
    顏色：功能鍵(AC ± %)淺灰 #a5a5a5(黑字)；右欄運算子(÷ x - + =)橘 #ff9500(白)；
          數字鍵深灰 #333(白字)。最下列 0 為橫向膠囊（跨兩欄、左對齊）。
  - 小尺寸符號改用簡單幾何線條繪製，避免硬塞看不清的字。

本腳本可重複執行、覆寫輸出。
執行：python3 scripts/gen_icons.py
"""

import os
from PIL import Image, ImageDraw, ImageFont

# ---- 色彩 ----
BLACK = (0, 0, 0, 255)
WHITE = (255, 255, 255, 255)
GRAY_FN = (165, 165, 165, 255)   # 功能鍵 #a5a5a5
GRAY_NUM = (51, 51, 51, 255)     # 數字鍵 #333
ORANGE = (255, 149, 0, 255)      # 運算子 #ff9500

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "app", "static", "icons")

# 按鍵格佈局（符號, 種類）；種類決定底色與文字色
# kind: 'fn'=淺灰黑字, 'num'=深灰白字, 'op'=橘白字, 'zero'=深灰白字膠囊
LAYOUT = [
    [("AC", "fn"), ("+/-", "fn"), ("%", "fn"), ("div", "op")],
    [("7", "num"), ("8", "num"), ("9", "num"), ("mul", "op")],
    [("4", "num"), ("5", "num"), ("6", "num"), ("sub", "op")],
    [("1", "num"), ("2", "num"), ("3", "num"), ("add", "op")],
    [("0", "zero"), (".", "num"), ("=", "op")],
]


def _font(size):
    """Pillow 12 的 load_default(size) 會回傳可縮放的 DejaVu 字型。"""
    try:
        return ImageFont.load_default(size=int(size))
    except TypeError:
        return ImageFont.load_default()


def _draw_text(draw, cx, cy, text, size, color):
    f = _font(size)
    draw.text((cx, cy), text, font=f, fill=color, anchor="mm")


def _draw_symbol(draw, cx, cy, r, kind, color):
    """以幾何線條畫運算子，於各尺寸皆清晰。r 為按鍵半徑。"""
    lw = max(2, int(r * 0.14))          # 線寬
    a = r * 0.42                          # 符號臂長
    if kind == "add":
        draw.line([(cx - a, cy), (cx + a, cy)], fill=color, width=lw)
        draw.line([(cx, cy - a), (cx, cy + a)], fill=color, width=lw)
    elif kind == "sub":
        draw.line([(cx - a, cy), (cx + a, cy)], fill=color, width=lw)
    elif kind == "mul":
        d = a * 0.78
        draw.line([(cx - d, cy - d), (cx + d, cy + d)], fill=color, width=lw)
        draw.line([(cx - d, cy + d), (cx + d, cy - d)], fill=color, width=lw)
    elif kind == "div":
        draw.line([(cx - a, cy), (cx + a, cy)], fill=color, width=lw)
        dot = max(2, int(r * 0.13))
        for dy in (-r * 0.42, r * 0.42):
            draw.ellipse([cx - dot, cy + dy - dot, cx + dot, cy + dy + dot], fill=color)
    elif kind == "eq":
        g = a * 0.42
        draw.line([(cx - a, cy - g), (cx + a, cy - g)], fill=color, width=lw)
        draw.line([(cx - a, cy + g), (cx + a, cy + g)], fill=color, width=lw)


# 符號 token 對應幾何畫法
OP_GEOM = {"div": "div", "mul": "mul", "sub": "sub", "add": "add", "=": "eq"}


def render(size, content_frac, out_path):
    """繪製單一圖示。content_frac：內容置於畫布中央的比例（安全區）。"""
    img = Image.new("RGBA", (size, size), BLACK)
    draw = ImageDraw.Draw(img)

    # 內容安全區（置中正方）
    C = size * content_frac
    ox = (size - C) / 2.0
    oy = (size - C) / 2.0

    # ---- 幾何：以按鍵直徑 d 為基準，計算器區塊置中於安全區 ----
    d = C * 0.128                 # 圓形按鍵直徑
    gap = d * 0.30                # 按鍵間距
    disp_h = d * 1.15             # 顯示區高
    gap_ad = d * 0.55             # 顯示區與格線間距

    grid_w = 4 * d + 3 * gap
    grid_h = 5 * d + 4 * gap
    block_w = grid_w
    block_h = disp_h + gap_ad + grid_h

    # 區塊置中於安全區
    bx = ox + (C - block_w) / 2.0
    by = oy + (C - block_h) / 2.0

    # ---- 顯示區：右對齊白色數字 ----
    disp_right = bx + grid_w
    disp_cy = by + disp_h / 2.0
    dtext = "1,234"
    fsize = disp_h * 0.92
    f = _font(fsize)
    # 右對齊
    draw.text((disp_right, disp_cy), dtext, font=f, fill=WHITE, anchor="rm")

    # ---- 按鍵格 ----
    grid_top = by + disp_h + gap_ad
    r = d / 2.0

    def col_cx(i):
        return bx + r + i * (d + gap)

    def row_cy(j):
        return grid_top + r + j * (d + gap)

    for j, row in enumerate(LAYOUT):
        cy = row_cy(j)
        if j < 4:
            for i, (sym, kind) in enumerate(row):
                cx = col_cx(i)
                bg = {"fn": GRAY_FN, "num": GRAY_NUM, "op": ORANGE}[kind]
                draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg)
                if kind == "op":
                    _draw_symbol(draw, cx, cy, r, OP_GEOM[sym], WHITE)
                else:
                    tcol = BLACK if kind == "fn" else WHITE
                    # AC 兩字縮小以容納
                    ts = d * (0.34 if len(sym) > 1 else 0.5)
                    _draw_text(draw, cx, cy, sym, ts, tcol)
        else:
            # 最下列：0 膠囊(跨兩欄左對齊) + . + =
            # 0 膠囊
            zx0 = col_cx(0) - r
            zx1 = col_cx(1) + r
            draw.rounded_rectangle([zx0, cy - r, zx1, cy + r], radius=r, fill=GRAY_NUM)
            # 0 文字：對齊第 0 欄中心（iOS 風格 0 靠左）
            _draw_text(draw, col_cx(0), cy, "0", d * 0.5, WHITE)
            # . （第 2 欄）
            cx_dot = col_cx(2)
            draw.ellipse([cx_dot - r, cy - r, cx_dot + r, cy + r], fill=GRAY_NUM)
            _draw_text(draw, cx_dot, cy, ".", d * 0.5, WHITE)
            # = （第 3 欄，橘）
            cx_eq = col_cx(3)
            draw.ellipse([cx_eq - r, cy - r, cx_eq + r, cy + r], fill=ORANGE)
            _draw_symbol(draw, cx_eq, cy, r, "eq", WHITE)

    img.save(out_path, "PNG")
    return out_path


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    # (檔名, 尺寸, content_frac)
    # any：留約 8~10% 邊 → content_frac 0.86
    # maskable：內容縮進內側 ~80% 安全區 → content_frac 0.80
    jobs = [
        ("icon-192.png", 192, 0.86),
        ("icon-512.png", 512, 0.86),
        ("icon-192-maskable.png", 192, 0.80),
        ("icon-512-maskable.png", 512, 0.80),
        ("icon-180.png", 180, 0.86),
    ]
    for name, size, frac in jobs:
        p = render(size, frac, os.path.join(OUT_DIR, name))
        print("wrote", p)


if __name__ == "__main__":
    main()
