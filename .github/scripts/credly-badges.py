#!/usr/bin/env python3
"""Write every badge on the public Credly profile into README.md.

One JSON request to https://www.credly.com/users/<user>/badges.json, newest
first, expired badges dropped, each badge linked to its verification page with
its issue date underneath. No dependency on a third-party action or grouping:
one centred row, in date order.

GitHub strips CSS from READMEs and a <br> inside inline content breaks the
whole line, so a caption cannot be pinned under an inline image with HTML. Each
badge is therefore rendered as one SVG (the Credly image with the caption drawn
under it) in assets/certifications/, and the README shows those SVGs exactly
like the stack icons: the same width, the same three-non-breaking-space gap.
The short caption keeps every SVG the same width; the full badge name is in
the hover title of the image and its link.

A 404 (no such profile) or a profile with no badges is not a failure: the
placeholder line is kept and the run succeeds.

Usage: credly-badges.py [README_PATH]      user from CREDLY_USERNAME
       credly-badges.py --file badges.json [README_PATH]   (offline test)
"""

import argparse
import base64
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

USER = os.environ.get("CREDLY_USERNAME", "samy-tamim")
API = "https://www.credly.com/users/{user}/badges.json"

THUMB = 100
SPACER = "&nbsp;&nbsp;&nbsp;"  # same gap as the stack icon row
ASSETS = Path("assets/certifications")
CAPTION_GAP = 6  # px between the badge image and its caption
LINE = 13  # px caption line height
FONT = 11
PLACEHOLDER = "_Badges sync automatically after certification._"
IMAGES: dict[str, str] = {}  # badge image URL -> base64 PNG, fetched once per run

# Caption names: redundant suffixes dropped, then capped to fit THUMB px.
NAME_SUFFIXES = (" Skill Badge", " Badge", " Certification")
NAME_MAX = 14

START = "<!-- CREDLY-BADGES:START -->"
END = "<!-- CREDLY-BADGES:END -->"


def get(url: str, accept: str, attempts: int = 3) -> bytes:
    """GET a URL, retrying transient failures but not a wrong username."""
    request = urllib.request.Request(
        url,
        headers={"Accept": accept, "User-Agent": "credly-badges-readme"},
    )
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if 400 <= error.code < 500 and error.code != 429:
                raise
            if attempt == attempts:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == attempts:
                raise
        time.sleep(5 * attempt)
    raise SystemExit("unreachable")  # pragma: no cover


def fetch(url: str) -> dict:
    """GET the JSON API."""
    return json.loads(get(url, "application/json").decode("utf-8"))


def fetch_badges(user: str) -> list[dict]:
    """Every badge on the profile, following Credly's own pagination links."""
    url = API.format(user=user)
    badges, seen = [], set()
    while url and url not in seen:
        seen.add(url)
        page = fetch(url)
        data = page.get("data")
        if not isinstance(data, list):
            raise SystemExit(f"ERROR: unexpected API payload for {url}")
        badges += data
        url = (page.get("metadata") or {}).get("next_page_url")
        if url and not url.startswith("https://www.credly.com/users/"):
            raise SystemExit(f"ERROR: refusing to follow {url}")
    return badges


def as_date(badge: dict, key: str) -> date | None:
    try:
        return date.fromisoformat(str(badge.get(key) or ""))
    except ValueError:
        return None


def select(badges: list[dict], today: date) -> list[dict]:
    """Drop expired and imageless badges, newest first, undated ones last."""
    alive = []
    for badge in badges:
        if not (badge.get("badge_template") or {}).get("image_url"):
            continue
        expires = as_date(badge, "expires_at_date")
        if expires is None or expires >= today:
            alive.append(badge)

    dated = [badge for badge in alive if as_date(badge, "issued_at_date")]
    dated.sort(key=lambda badge: as_date(badge, "issued_at_date"), reverse=True)
    return dated + [badge for badge in alive if not as_date(badge, "issued_at_date")]


def short_name(full: str) -> str:
    """Caption-friendly name: redundant suffixes dropped, width capped."""
    name = full
    for suffix in NAME_SUFFIXES:
        if name.endswith(suffix) and len(name) - len(suffix) >= 8:
            name = name[: -len(suffix)]
            break
    if len(name) > NAME_MAX:
        name = name[: NAME_MAX - 1].rstrip() + "…"
    return name


def slug(badge: dict) -> str:
    """Stable, URL-safe file name for one badge."""
    template = badge.get("badge_template") or {}
    name = re.sub(r"[^a-z0-9]+", "-", (template.get("name") or "").lower()).strip("-")
    if name:
        return name[:48].rsplit("-", 1)[0] or name[:48]
    return str(badge.get("id") or "badge")


def caption(badge: dict) -> list[str]:
    """The caption lines under one badge: short name, rule, dates."""
    template = badge.get("badge_template") or {}
    issued = (badge.get("issued_at_date") or "")[:10]
    lines = [short_name(template.get("name") or "Badge"), "─", issued or "—"]
    expires = (badge.get("expires_at_date") or "")[:10]
    if expires:
        lines.append(f"exp. {expires}")
    return lines


def badge_svg(badge: dict, image: str, lines: list[str]) -> str:
    """The Credly image with its caption drawn underneath, as one SVG."""
    full = (badge.get("badge_template") or {}).get("name") or "Badge"
    height = THUMB + CAPTION_GAP + LINE * len(lines)
    text = "".join(
        f'<text x="{THUMB // 2}" y="{THUMB + CAPTION_GAP + LINE * (index + 1) - 3}">'
        f"{html.escape(line, quote=False)}</text>"
        for index, line in enumerate(lines)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{THUMB}" height="{height}" '
        f'viewBox="0 0 {THUMB} {height}" role="img" '
        f'aria-label="{html.escape(full, quote=True)}">\n'
        "  <style>\n"
        "    text { fill: #57606A; font-family: -apple-system, BlinkMacSystemFont, "
        "'Segoe UI', Helvetica, Arial, sans-serif; font-size: "
        f"{FONT}px; text-anchor: middle; }}\n"
        "    @media (prefers-color-scheme: dark) {\n"
        "      text { fill: #8B949E; }\n"
        "    }\n"
        "  </style>\n"
        f'  <image width="{THUMB}" height="{THUMB}" href="data:image/png;base64,{image}"/>\n'
        f"  {text}\n"
        "</svg>\n"
    )


def badge_html(badge: dict, slug: str, height: int) -> str:
    """The README markup for one badge: its SVG, linked, with a hover title."""
    full = (badge.get("badge_template") or {}).get("name") or "Badge"
    name = html.escape(full, quote=True)
    link = html.escape(f"https://www.credly.com/badges/{badge.get('id', '')}", quote=True)
    source = html.escape(f"{ASSETS.as_posix()}/{slug}.svg", quote=True)
    return (
        f'<a href="{link}" title="{name}" target="_blank" rel="noopener noreferrer">'
        f'<img src="{source}" alt="{name}" title="{name}" '
        f'width="{THUMB}" height="{height}"></a>'
    )


def render(badges: list[dict], assets: Path) -> tuple[str, bool]:
    """The README row and whether any badge SVG in the assets folder changed.

    SVGs that are no longer shown are deleted, so the folder never keeps
    badges that expired or were removed from the profile.
    """
    units, wanted, used, changed = [], set(), set(), False
    for badge in badges:
        name = slug(badge)
        unique = name
        counter = 2
        while unique in used:
            unique = f"{name}-{counter}"
            counter += 1
        used.add(unique)

        url = (badge.get("badge_template") or {}).get("image_url")
        if not url.startswith("https://images.credly.com/"):
            raise SystemExit(f"ERROR: refusing to fetch {url}")
        if url not in IMAGES:
            IMAGES[url] = base64.b64encode(get(url, "image/png")).decode("ascii")
        lines = caption(badge)
        svg = badge_svg(badge, IMAGES[url], lines)

        path = assets / f"{unique}.svg"
        wanted.add(path)
        if not path.exists() or path.read_text(encoding="utf-8") != svg:
            path.write_text(svg, encoding="utf-8")
            changed = True
        units.append(badge_html(badge, unique, THUMB + CAPTION_GAP + LINE * len(lines)))

    for stale in assets.glob("*.svg"):
        if stale not in wanted:
            stale.unlink()
            changed = True
    if not units:
        return PLACEHOLDER, changed
    return f'<p align="center">{SPACER.join(units)}</p>', changed


def write(readme: Path, section: str) -> bool:
    text = readme.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"ERROR: {START} / {END} markers missing from {readme}.")

    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    updated = f"{head}{START}\n{section}\n{END}{tail}"
    if updated == text:
        return False
    readme.write_text(updated, encoding="utf-8")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("readme", nargs="?", default="README.md")
    parser.add_argument("--file", help="read a saved badges.json instead of the API")
    parser.add_argument("--user", default=USER)
    args = parser.parse_args()

    readme = Path(args.readme)
    if args.file:
        payload = json.loads(Path(args.file).read_text(encoding="utf-8"))
        badges = payload.get("data") or []
    else:
        try:
            badges = fetch_badges(args.user)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            badges = []
            print(f"Credly user '{args.user}' has no public badge JSON (404).")

    shown = select(badges, date.today())
    assets = readme.parent / ASSETS
    assets.mkdir(parents=True, exist_ok=True)
    section, assets_changed = render(shown, assets)
    changed = write(readme, section) or assets_changed
    print(
        f"Wrote {len(shown)} badge(s) to {readme}."
        if changed
        else f"{readme} already up to date ({len(shown)} badge(s))."
    )

    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"count={len(shown)}\n")
            handle.write(f"changed={'true' if changed else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
