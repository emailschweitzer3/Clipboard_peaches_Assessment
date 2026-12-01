from __future__ import annotations

import re
from difflib import SequenceMatcher

_STREET = {
    "street": "st",
    "st": "st",
    "avenue": "ave",
    "ave": "ave",
    "boulevard": "blvd",
    "blvd": "blvd",
    "road": "rd",
    "rd": "rd",
    "drive": "dr",
    "dr": "dr",
    "lane": "ln",
    "ln": "ln",
    "court": "ct",
    "ct": "ct",
    "place": "pl",
    "pl": "pl",
    "terrace": "ter",
    "ter": "ter",
    "circle": "cir",
    "cir": "cir",
    "highway": "hwy",
    "hwy": "hwy",
    "parkway": "pkwy",
    "pkwy": "pkwy",
    "pike": "pike",
    "pk": "pike",
    "north": "n",
    "n": "n",
    "south": "s",
    "s": "s",
    "east": "e",
    "e": "e",
    "west": "w",
    "w": "w",
    "northwest": "nw",
    "nw": "nw",
    "northeast": "ne",
    "ne": "ne",
    "southwest": "sw",
    "sw": "sw",
    "southeast": "se",
    "se": "se",
}

_CARE = {
    "assisted living": "Assisted Living",
    "memory support": "Memory Care",
    "memory care": "Memory Care",
    "short-term rehabilitation & nursing": "Skilled Nursing",
    "short-term rehabilitation and nursing": "Skilled Nursing",
    "skilled nursing": "Skilled Nursing",
    "independent living": "Independent Living",
}


def norm_street(value: str | None) -> str:
    text = (value or "").lower().replace(".", " ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    tokens = [_STREET.get(token, token) for token in text.split()]
    return " ".join(tokens)


def norm_name(value: str | None) -> str:
    text = (value or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    drop = {"the", "of", "at", "and", "a"}
    replace = {"centre": "center", "rehab": "rehabilitation"}
    tokens = [replace.get(token, token) for token in text.split() if token not in drop]
    return " ".join(tokens)


def name_ratio(left: str | None, right: str | None) -> float:
    a = norm_name(left)
    b = norm_name(right)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def same_text(left: str | None, right: str | None) -> bool:
    return re.sub(r"\s+", " ", left or "").strip() == re.sub(r"\s+", " ", right or "").strip()


def norm_person(value: str | None) -> str:
    text = (value or "").lower()
    text = re.sub(r"[^a-z\s]", " ", text)
    return " ".join(text.split())


def is_weak_street(value: str | None) -> bool:
    raw = (value or "").lower().replace(".", "")
    if not raw.strip():
        return True
    return bool(re.search(r"\bp\s*o\s+box\b", raw) or re.search(r"\bpo box\b", raw))


def map_care(offerings: list[str]) -> tuple[str, list[str]]:
    mapped: list[str] = []
    for offering in offerings:
        key = re.sub(r"\s+", " ", offering.replace("&", " and ")).strip().lower()
        # The source label uses "&", which we also match before the and-rewrite.
        direct = _CARE.get(re.sub(r"\s+", " ", offering).strip().lower())
        label = direct or _CARE.get(key)
        if label and label not in mapped:
            mapped.append(label)
    if not mapped:
        return "", []
    return mapped[0], mapped[1:]


def care_sentence(extras: list[str]) -> str:
    return "Also offered per Bellhaven website: " + ", ".join(extras) + "."


def slug_key(slug: str) -> str:
    slug = slug.strip().strip("/")
    if slug.startswith("communities/"):
        slug = slug[len("communities/") :]
    return slug
