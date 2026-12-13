# -*- coding: utf-8 -*-
"""Copy Career Simulation output into the Harvus Firebase Hosting directory."""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "frontend" / "hugo-landing" / "public"
DEFAULT_DEST = ROOT / "frontend" / "harvus-hosting" / "public"

ASSET_FILES = (
    Path("css") / "job-simulation.css",
    Path("css") / "animate.css",
    Path("css") / "style.default.css",
    Path("css") / "custom.css",
    Path("css") / "owl.carousel.css",
    Path("css") / "owl.theme.css",
    Path("js") / "job-simulation.js",
    Path("img") / "logo-transparent.png",
    Path("img") / "favicon.ico",
    Path("img") / "apple-touch-icon.png",
)

LEGAL_PAGES = (
    Path("terms-of-service") / "index.html",
    Path("privacy-policy") / "index.html",
)

NOT_FOUND = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Harvus</title>
</head>
<body>
  <p>Page not found.</p>
  <p><a href="/">Back to Harvus</a></p>
</body>
</html>
"""


def copy_file(source_root: Path, dest_root: Path, relative: Path) -> None:
    src = source_root / relative
    if not src.is_file():
        raise FileNotFoundError(f"Missing Harvus asset: {src}")
    dest = dest_root / relative
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def build(source_root: Path, dest_root: Path) -> None:
    product = source_root / "career-simulation" / "index.html"
    if not product.is_file():
        raise FileNotFoundError(f"Missing Career Simulation page: {product}")

    if dest_root.exists():
        shutil.rmtree(dest_root)
    dest_root.mkdir(parents=True)

    shutil.copy2(product, dest_root / "index.html")
    for relative in LEGAL_PAGES:
        copy_file(source_root, dest_root, relative)
    for relative in ASSET_FILES:
        copy_file(source_root, dest_root, relative)
    (dest_root / "404.html").write_text(NOT_FOUND, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    args = parser.parse_args()
    build(args.source.resolve(), args.dest.resolve())
    print(f"Harvus hosting files written to {args.dest.resolve()}")


if __name__ == "__main__":
    main()
