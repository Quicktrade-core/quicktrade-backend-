# fetch_watch_images.py
"""
Fetch 20 watch images and save them to a folder on the Desktop.

Usage:
    python fetch_watch_images.py

Requires:
    pip install requests
"""

import os
import sys
import time
from pathlib import Path

import requests


# -------- config --------
FOLDER_NAME = "watch-images"
COUNT = 20

# Where to save — Desktop by default. Works on Windows, macOS, Linux.
DESKTOP = Path.home() / "Desktop"
OUTPUT_DIR = DESKTOP / FOLDER_NAME

# Source: picsum.photos with a seed gives a real photograph, deterministic per seed.
# Swap to another source if you want content-aware images (see notes below).
def image_url(seed: int) -> str:
    return f"https://picsum.photos/seed/watch{seed}/500/500"


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Saving to: {OUTPUT_DIR}")

    saved = 0
    failed = 0

    for i in range(1, COUNT + 1):
        url = image_url(i)
        filename = f"watch_{i:02d}.jpg"
        filepath = OUTPUT_DIR / filename

        if filepath.exists():
            print(f"[{i:02d}/{COUNT}] skip (already exists): {filename}")
            saved += 1
            continue

        try:
            print(f"[{i:02d}/{COUNT}] downloading {url}")
            r = requests.get(url, timeout=30)
            r.raise_for_status()

            # picsum.photos may redirect; save the final response content
            with open(filepath, "wb") as f:
                f.write(r.content)

            saved += 1
            time.sleep(0.2)  # be polite, avoid hammering the host

        except requests.exceptions.RequestException as e:
            failed += 1
            print(f"   ! failed: {e}")

    print(f"\nDone. Saved: {saved}, Failed: {failed}")
    print(f"Location: {OUTPUT_DIR}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())