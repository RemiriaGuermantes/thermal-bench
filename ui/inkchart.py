"""抗锯齿墨线图。

Tk 8.6 的 Canvas 直线没有抗锯齿，斜线会有明显阶梯。这里用 Pillow 在
放大画布上描绘，再用 LANCZOS 缩回；曲线外还有一层很淡的墨晕，接近
手稿上用墨水画线后洇开的边缘，但不过分做旧。

数据点本身不做插值或平滑，视觉上光滑来自抗锯齿和圆角连接。
原始时序仍由 AcquisitionRunner 忠实写入 raw CSV。
"""
from __future__ import annotations

import numpy as np

try:                                    # 缺 Pillow 时退回到原来的 Canvas 线
    from PIL import Image, ImageColor, ImageDraw, ImageFilter
except Exception:                       # pragma: no cover - 部署包总会带 Pillow
    Image = ImageColor = ImageDraw = ImageFilter = None


def _lttb(x, y, threshold):
    """Largest-Triangle-Three-Buckets 降采样，保留尖峰与起止点。"""
    n = len(x)
    if threshold >= n or threshold < 3:
        return x, y
    indices = [0]
    bucket = (n - 2) / (threshold - 2)
    a = 0
    for i in range(threshold - 2):
        start = int(i * bucket) + 1
        end = min(int((i + 1) * bucket) + 1, n)
        next_start = int((i + 1) * bucket) + 1
        next_end = min(int((i + 2) * bucket) + 1, n)
        if end <= start:
            end = min(start + 1, n)
        if next_end <= next_start:
            average_x, average_y = x[-1], y[-1]
        else:
            average_x = float(np.mean(x[next_start:next_end]))
            average_y = float(np.mean(y[next_start:next_end]))
        xs = x[start:end]
        ys = y[start:end]
        area = np.abs((x[a] - average_x) * (ys - y[a])
                      - (x[a] - xs) * (average_y - y[a]))
        index = int(np.argmax(area)) + start
        indices.append(index)
        a = index
    indices.append(n - 1)
    return x[indices], y[indices]


def render_ink_lines(width, height, series, plot_rect, x_range, y_range,
                     *, scale=2, max_points=1000):
    """把若干条时序线画成透明 RGBA 图像。

    series: [{"x": array, "y": array, "color": "#A54439"}, ...]
    返回 PIL.Image 或 None（没有 Pillow）。超长序列只做显示用 LTTB
    降采样，原始数组与 raw CSV 不受影响。
    """
    if Image is None:
        return None
    width = max(1, int(round(width)))
    height = max(1, int(round(height)))
    left, top, right, bottom = [float(v) for v in plot_rect]
    x0, x1 = [float(v) for v in x_range]
    y0, y1 = [float(v) for v in y_range]
    if right <= left or bottom <= top or x1 <= x0 or y1 <= y0:
        return Image.new("RGBA", (width, height), (0, 0, 0, 0))

    size = (width * scale, height * scale)

    def rgba(colour, alpha=255):
        if isinstance(colour, str):
            r, g, b = ImageColor.getrgb(colour)[:3]
        else:
            r, g, b = tuple(colour)[:3]
        return (int(r), int(g), int(b), int(alpha))

    def pixel_points(x, y):
        xx = (np.asarray(x, dtype=float) - x0) / (x1 - x0) * (right - left) + left
        yy = bottom - (np.asarray(y, dtype=float) - y0) / (y1 - y0) * (bottom - top)
        xx = np.clip(xx, left, right) * scale
        yy = np.clip(yy, top, bottom) * scale
        return list(zip(xx.tolist(), yy.tolist()))

    prepared = []
    for item in series:
        x = np.asarray(item.get("x", []), dtype=float)
        y = np.asarray(item.get("y", []), dtype=float)
        if x.size == 0 or y.size == 0:
            continue
        n = min(x.size, y.size)
        x, y = x[:n], y[:n]
        finite = np.isfinite(x) & np.isfinite(y)
        if not finite.any():
            continue
        # 断点分段；每段孤立点也保留，稍后画成墨点。
        segments = []
        start = None
        for i, ok in enumerate(finite):
            if ok and start is None:
                start = i
            if start is not None and (not ok or i == n - 1):
                end = i if not ok else i + 1
                if end - start >= 1:
                    segments.append((x[start:end], y[start:end]))
                start = None
        for sx, sy in segments:
            if sx.size == 0:
                continue
            if sx.size > max_points:
                sx, sy = _lttb(sx, sy, max_points)
            prepared.append((pixel_points(sx, sy), item.get("color", "#303238"),
                             bool(item.get("dot", True))))

    if not prepared:
        return Image.new("RGBA", (width, height), (0, 0, 0, 0))

    # 先画墨晕层：稍宽、低透明度、轻微模糊。所有曲线共用一层，避免后画的
    # 墨晕压住先画的主线。
    halo = Image.new("RGBA", size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    for points, color, _dot in prepared:
        if len(points) >= 2:
            hd.line(points, fill=rgba(color, 34),
                    width=max(2, int(round(scale * 5.0))), joint="curve")
        elif points:
            x, y = points[0]
            r = scale * 3.4
            hd.ellipse((x - r, y - r, x + r, y + r), fill=rgba(color, 34))
    halo = halo.filter(ImageFilter.GaussianBlur(max(0.8, scale * 1.15)))
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    image.alpha_composite(halo)

    draw = ImageDraw.Draw(image)
    for points, color, show_dot in prepared:
        if len(points) >= 2:
            draw.line(points, fill=rgba(color, 238),
                      width=max(2, int(round(scale * 2.25))), joint="curve")
        if show_dot and points:
            x, y = points[-1]
            r = scale * 2.35
            draw.ellipse((x - r, y - r, x + r, y + r), fill=rgba(color, 255))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def make_photo(image, master):
    """把渲染结果转成 Tk 图像；调用方必须持有 photo 引用。"""
    if image is None:
        return None
    try:
        from PIL import ImageTk
    except Exception:                   # pragma: no cover
        return None
    return ImageTk.PhotoImage(image, master=master)


def draw_legend_entry(canvas, x0, x1, y, color, label, value, fonts):
    """一行图例：短墨痕 + 名称 + 右对齐的最新读数。"""
    canvas.create_line(x0, y, x0 + 11, y, fill=color, width=3,
                       capstyle="round")
    canvas.create_text(x0 + 18, y, text=label, anchor="w", fill=color,
                       font=fonts["cjk_small"])
    canvas.create_text(x1, y, text=value, anchor="e", fill=color,
                       font=fonts["lat"])



