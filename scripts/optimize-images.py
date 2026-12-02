"""Generate the WebP assets used by the React frontend.

Source PNGs live in ``tmp/image-originals`` (kept out of the repository after
the first pass). Run this script after replacing one of those source images:

    python scripts/optimize-images.py

The generated files are committed under ``frontend/src/assets/images`` so Vite
can fingerprint them and the deployment can cache them immutably.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "tmp" / "image-originals"
OUTPUT_DIR = ROOT / "frontend" / "src" / "assets" / "images"

# source file, output file, maximum width, maximum height, quality
JOBS = [
    ("login-campus.png", "login-campus.webp", 1024, 1536, 82),
    ("campus-hero.png", "campus-hero.webp", 1600, 733, 82),
    ("home-campus-banner.png", "home-campus-banner.webp", 1600, 600, 82),
    ("assistant-avatar.png", "assistant-avatar.webp", 256, 256, 84),
    ("learning-campus-autumn.webp", "learning-campus-autumn.webp", 800, 450, 80),
]


def render(source: Path, target: Path, width: int, height: int, quality: int) -> None:
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened)
        if image.mode not in {"RGB", "RGBA"}:
            image = image.convert("RGB")
        image.thumbnail((width, height), Image.Resampling.LANCZOS)
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target, "WEBP", quality=quality, method=6)
    print(
        f"{source.name} -> {target.relative_to(ROOT)} "
        f"({target.stat().st_size / 1024:.0f} KB, {image.width}x{image.height})"
    )


def main() -> None:
    missing = [name for name, *_ in JOBS if not (SOURCE_DIR / name).exists()]
    if missing:
        raise SystemExit(
            "Missing source images in tmp/image-originals: " + ", ".join(missing)
        )
    for source_name, output_name, width, height, quality in JOBS:
        render(SOURCE_DIR / source_name, OUTPUT_DIR / output_name, width, height, quality)


if __name__ == "__main__":
    main()
