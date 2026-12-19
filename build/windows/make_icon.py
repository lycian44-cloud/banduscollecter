from __future__ import annotations

from pathlib import Path


def _make_icon(src_png: Path, out_png: Path, out_ico: Path) -> None:
    # Pillow is a build-time dependency (installed by build.ps1)
    from PIL import Image  # type: ignore

    im = Image.open(src_png).convert("RGBA")

    # Keep the provided image content as-is (no overlays), but make it *large*
    # by trimming solid background margins before fitting to a square icon canvas.
    def _corner_bg_color(img: Image.Image) -> tuple[int, int, int, int]:
        px = img.load()
        if px is None:
            return (255, 255, 255, 255)
        w, h = img.size
        samples = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
        counts: dict[tuple[int, int, int, int], int] = {}
        for c in samples:
            counts[c] = counts.get(c, 0) + 1
        return max(counts.items(), key=lambda kv: kv[1])[0]

    def _crop_bg(img: Image.Image, threshold: int = 16) -> Image.Image:
        bg = _corner_bg_color(img)
        w, h = img.size
        px = img.load()
        if px is None:
            return img

        def is_bg(c: tuple[int, int, int, int]) -> bool:
            # transparent pixels are background
            if c[3] <= 5:
                return True
            return (
                abs(c[0] - bg[0]) <= threshold
                and abs(c[1] - bg[1]) <= threshold
                and abs(c[2] - bg[2]) <= threshold
            )

        left, right, top, bottom = w, -1, h, -1
        for y in range(h):
            for x in range(w):
                if not is_bg(px[x, y]):
                    if x < left:
                        left = x
                    if x > right:
                        right = x
                    if y < top:
                        top = y
                    if y > bottom:
                        bottom = y

        if right < left or bottom < top:
            return img

        pad = max(1, int(min(w, h) * 0.01))
        left = max(0, left - pad)
        top = max(0, top - pad)
        right = min(w - 1, right + pad)
        bottom = min(h - 1, bottom + pad)
        return img.crop((left, top, right + 1, bottom + 1))

    im = _crop_bg(im)

    # If it's not square, we pad it onto a transparent square so ICO generation works.
    size = 1024
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    target = int(size * 0.96)
    im.thumbnail((target, target), Image.Resampling.LANCZOS)
    ox = (size - im.size[0]) // 2
    oy = (size - im.size[1]) // 2
    base.paste(im, (ox, oy), im)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    base.save(out_png, format="PNG")

    # Multi-size ICO for Windows
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    base.save(out_ico, format="ICO", sizes=sizes)


def main() -> None:
    repo = Path(__file__).resolve().parents[2]
    src = repo / "assets" / "band_base.png"
    if not src.is_file():
        src = repo / "assets" / "app_icon.png"
    if not src.is_file():
        raise SystemExit(f"missing icon source: {src}")

    out_png = repo / "assets" / "app_icon.png"
    out_ico = repo / "assets" / "app_icon.ico"
    _make_icon(src, out_png, out_ico)
    print(f"wrote: {out_png}")
    print(f"wrote: {out_ico}")


if __name__ == "__main__":
    main()
