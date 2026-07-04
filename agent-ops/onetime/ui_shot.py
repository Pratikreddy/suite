#!/usr/bin/env python3
"""Headless one-shot screenshot of the Palimpsest UI for proof loops.

Transient: launches headless chromium shell, renders one URL, saves one PNG,
exits. Nothing persists.

  ui_shot.py <url> <out.png> [--full] [--width 1440] [--height 900] [--wait 1.5]
"""
from __future__ import annotations

import argparse
import sys

from playwright.sync_api import sync_playwright


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("out")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--wait", type=float, default=1.5)
    parser.add_argument("--js", default="", help="JS to run before the shot (e.g. click a tab)")
    args = parser.parse_args()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": args.width, "height": args.height})
        page.goto(args.url, wait_until="networkidle", timeout=30_000)
        if args.js:
            page.evaluate(args.js)
        page.wait_for_timeout(int(args.wait * 1000))
        page.screenshot(path=args.out, full_page=args.full)
        browser.close()
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
