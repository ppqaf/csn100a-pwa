"""Generate crisp opaque PNG PWA icons (180x180, 192x192, 512x512) for iOS & Android."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def draw_icon(size: int) -> Image.Image:
    # Opaque deep slate navy background (#0F172A) — never transparent on iOS!
    img = Image.new("RGB", (size, size), (15, 23, 42))
    draw = ImageDraw.Draw(img)

    # Subtle radial-like frame gradient via layered rounded rects
    pad = int(size * 0.08)
    r = int(size * 0.22)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=r,
        fill=(22, 33, 56),
        outline=(56, 189, 248),
        width=max(2, size // 64),
    )

    # Six-network constellation lines (6 nodes in a hexagon + center core)
    cx, cy = size * 0.5, size * 0.44
    rad = size * 0.23
    import math

    nodes = []
    for k in range(6):
        ang = math.radians(-90 + k * 60)
        nodes.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))

    # Connect hexagon perimeter & spokes
    line_w = max(2, size // 55)
    for k in range(6):
        p1 = nodes[k]
        p2 = nodes[(k + 1) % 6]
        draw.line([p1, p2], fill=(56, 189, 248), width=line_w)
        draw.line([(cx, cy), p1], fill=(30, 64, 115), width=max(1, line_w - 1))

    # Upward bullish candlestick/trend polyline across the network (A-share red #EF4444 & gold #F59E0B)
    trend = [
        (size * 0.22, size * 0.74),
        (size * 0.36, size * 0.66),
        (size * 0.48, size * 0.70),
        (size * 0.65, size * 0.52),
        (size * 0.78, size * 0.42),
    ]
    draw.line(trend, fill=(239, 68, 68), width=max(3, size // 32))

    # Draw node dots
    dot_r = max(3, size // 28)
    node_colors = [
        (56, 189, 248),   # S1 Grid
        (251, 146, 60),   # S2 Pipe
        (250, 204, 21),   # S3 Infra
        (52, 211, 153),   # S4 Logistics
        (96, 165, 250),   # S5 Water
        (248, 113, 113),  # S6/S7 Comm+Compute
    ]
    for (nx, ny), col in zip(nodes, node_colors):
        draw.ellipse([nx - dot_r, ny - dot_r, nx + dot_r, ny + dot_r], fill=col)

    # Golden center core (61.8% anchor)
    core_r = max(4, size // 22)
    draw.ellipse([cx - core_r, cy - core_r, cx + core_r, cy + core_r], fill=(245, 158, 11))

    # Bottom accent bar (three clean indicator ticks)
    bar_y = int(size * 0.82)
    bar_h = max(4, size // 36)
    draw.rounded_rectangle([int(size * 0.24), bar_y, int(size * 0.46), bar_y + bar_h], radius=bar_h // 2, fill=(239, 68, 68))
    draw.rounded_rectangle([int(size * 0.50), bar_y, int(size * 0.64), bar_y + bar_h], radius=bar_h // 2, fill=(245, 158, 11))
    draw.rounded_rectangle([int(size * 0.68), bar_y, int(size * 0.76), bar_y + bar_h], radius=bar_h // 2, fill=(16, 185, 129))

    return img


def main() -> None:
    out_dir = Path(__file__).resolve().parent.parent / "web" / "public" / "icons"
    out_dir.mkdir(parents=True, exist_ok=True)
    for fname, sz in [
        ("apple-touch-icon-180.png", 180),
        ("icon-192.png", 192),
        ("icon-512.png", 512),
    ]:
        img = draw_icon(sz)
        img.save(out_dir / fname, format="PNG", optimize=True)
        print(f"Generated {out_dir / fname} ({sz}x{sz} RGB opaque)")


if __name__ == "__main__":
    main()
