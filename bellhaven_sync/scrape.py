from __future__ import annotations

import html
import re
import urllib.request

from .config import USER_AGENT
from .normalize import slug_key


class ScrapeError(RuntimeError):
    pass


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def _text(fragment: str) -> str:
    cleaned = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return html.unescape(re.sub(r"[ \t]+", " ", cleaned)).strip()


def directory_slugs(base_url: str) -> list[str]:
    """Every community URL, including the homepage feature that is not in the directory."""
    seen: set[str] = set()
    ordered: list[str] = []
    page = 1
    while page <= 20:
        url = base_url + ("/communities" if page == 1 else f"/communities?page={page}")
        body = fetch(url)
        shown = re.search(r"Page\s+(\d+)\s*/\s*(\d+)", body)
        if not shown:
            raise ScrapeError(f"Community directory page {page} had no pager")
        shown_page = int(shown.group(1))
        total_pages = int(shown.group(2))
        if shown_page != page:
            break
        for href in re.findall(r'href="(/communities/[^"?#]+)"', body):
            if href not in seen:
                seen.add(href)
                ordered.append(href)
        if page >= total_pages:
            break
        page += 1
    home = fetch(base_url + "/")
    for href in re.findall(r'href="(/communities/[^"?#]+)"', home):
        if href not in seen:
            seen.add(href)
            ordered.append(href)
    if len(ordered) < 30:
        raise ScrapeError(
            f"Only found {len(ordered)} community links. Refusing to diff ownership from a partial scrape."
        )
    return ordered


def parse_detail(body: str, slug: str, base_url: str) -> dict:
    title = re.search(r"<h1>(.*?)</h1>", body, re.S)
    if not title:
        raise ScrapeError(f"No community name at {slug}")
    address_html = re.search(r"<dt>Address</dt>\s*<dd>(.*?)</dd>", body, re.S)
    care_html = re.search(r"<dt>Care Offerings</dt>\s*<dd>(.*?)</dd>", body, re.S)
    admin_html = re.search(r"<dt>Administrator</dt>\s*<dd>(.*?)</dd>", body, re.S)
    phone_html = re.search(r"<dt>Phone</dt>\s*<dd>(.*?)</dd>", body, re.S)
    if not (address_html and care_html and admin_html and phone_html):
        raise ScrapeError(f"Community page {slug} is missing address, care, administrator, or phone")
    lines = [_text(part) for part in re.split(r"<br\s*/?>", address_html.group(1), flags=re.I)]
    lines = [line for line in lines if line]
    if len(lines) < 2:
        raise ScrapeError(f"Could not split the address on {slug}: {lines!r}")
    city_line = re.match(r"^(.*?),\s*([A-Z]{2})\s+(\d{5})(?:-\d{4})?$", lines[1])
    if not city_line:
        raise ScrapeError(f"Could not parse city/state/zip on {slug}: {lines[1]!r}")
    offerings = [
        html.unescape(item).strip()
        for item in re.findall(r'class="badge">(.*?)</span>', care_html.group(1), re.S)
    ]
    if not offerings:
        raise ScrapeError(f"No care offerings on {slug}")
    path = slug if slug.startswith("/") else "/" + slug
    return {
        "slug": slug_key(path),
        "url": base_url + path,
        "name": _text(title.group(1)),
        "street": lines[0],
        "city": city_line.group(1).strip(),
        "state": city_line.group(2),
        "zip": city_line.group(3),
        "care": offerings,
        "admin": _text(admin_html.group(1)),
        "phone": _text(phone_html.group(1)),
    }


def scrape_locations(base_url: str) -> list[dict]:
    locations = []
    for slug in directory_slugs(base_url):
        locations.append(parse_detail(fetch(base_url + slug), slug, base_url))
    if len(locations) < 30:
        raise ScrapeError(f"Parsed only {len(locations)} locations")
    return locations
