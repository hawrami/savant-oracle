"""Check every citation against the text Savant was given. Anything that fails is dropped and counted."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from .pack import File

FUZZY = 0.88  # similarity needed when a quote is not an exact substring
MIN_QUOTE = 3
MAX_RANGE = 200


@dataclass
class Citation:
    group: str
    path: str
    start: int
    end: int
    quote: str
    note: str
    status: str = "verified"  # or "relocated": right quote, wrong line numbers, fixed here


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _clean_quote(q: str) -> str:
    # tolerate a copied "42|" prefix and a trailing ellipsis
    q = "\n".join(re.sub(r"^\s*\d+\|", "", ln) for ln in q.split("\n"))
    return re.sub(r"\s*(\.\.\.|…)\s*$", "", q)


def _match(quote: str, text: str) -> bool:
    """quote and text are normalised."""
    if quote in text:
        return True
    if len(quote) < 12:
        return False
    # A fuzzy match must still contain the same identifiers, or x_id would pass for y_id.
    if not set(re.findall(r"\w+", quote)) <= set(re.findall(r"\w+", text)):
        return False
    m = SequenceMatcher(None, quote, text, autojunk=False)
    return sum(b.size for b in m.get_matching_blocks()) / len(quote) >= FUZZY


def verify(items: list[dict], files: dict[str, File]) -> tuple[list[Citation], list[dict]]:
    """Return (good citations, rejected items with a reason)."""
    good: list[Citation] = []
    bad: list[dict] = []
    norm_lines: dict[str, list[str]] = {}
    seen = set()
    for it in items:
        path = str(it.get("path", "")).strip().removeprefix("./")
        a, b = it.get("start_line"), it.get("end_line")

        def reject(reason: str):
            bad.append({"path": path, "start": a, "end": b, "quote": str(it.get("quote", ""))[:160], "reason": reason})

        f = files.get(path)
        if f is None:
            reject("file is not in the snapshot")
            continue
        if path not in norm_lines:
            norm_lines[path] = [norm(x) for x in f.lines]
        lines = norm_lines[path]
        quote = norm(_clean_quote(str(it.get("quote", ""))))
        if len(quote) < MIN_QUOTE:
            reject("no usable quote")
            continue
        if not isinstance(a, int) or not isinstance(b, int):
            reject("no line numbers")
            continue
        if b < a:
            a, b = b, a
        status = "verified"
        in_bounds = 1 <= a and b <= len(lines) and b - a < MAX_RANGE
        if not (in_bounds and _match(quote, norm(" ".join(lines[a - 1:b])))):
            hits = [i for i, ln in enumerate(lines, 1) if quote in ln]
            if not hits:  # a quote spanning lines
                span = quote.count(" ") and max(1, str(it.get("quote", "")).count("\n") + 1)
                hits = [i for i in range(1, len(lines) + 1)
                        if span and span > 1 and quote in norm(" ".join(lines[i - 1:i - 1 + span]))]
            near = [h for h in hits if abs(h - a) <= 10]
            pick = near[0] if len(near) == 1 else hits[0] if len(hits) == 1 else None
            if pick is None:
                reject("quote not found at the cited lines" if not hits else "quote is ambiguous and not at the cited lines")
                continue
            n = str(it.get("quote", "")).strip().count("\n")
            a, b, status = pick, min(pick + n, len(lines)), "relocated"
        key = (it.get("group", ""), path, a, b)
        if key in seen:
            continue
        seen.add(key)
        good.append(Citation(str(it.get("group", "")), path, a, b, str(it.get("quote", "")).strip(),
                             str(it.get("note", "")), status))
    return good, bad


def as_dicts(cs: list[Citation]) -> list[dict]:
    return [asdict(c) for c in cs]


_TICKED = re.compile(r"`([A-Za-z_][\w.$-]{2,})`")
_WORD = re.compile(r"(?<![\w/.-])[A-Za-z_]\w{4,}(?![\w/])")
_COMMON = 200  # a name with more hits than this says nothing about which ones matter


def names_in(request: str) -> list[str]:
    """Names someone asked about: anything in backticks, or words that look like code (snake_case, camelCase, ALL_CAPS)."""
    words = _TICKED.findall(request) + [w for w in _WORD.findall(request)
                                        if "_" in w.strip("_") or re.search(r"[a-z][A-Z]", w) or (w.isupper() and len(w) > 5)]
    return list(dict.fromkeys(words))[:20]


def uncited_mentions(request: str, files: dict[str, File], citations: list[Citation], limit: int = 60) -> dict | None:
    """Plain text search for those names, minus what the answer already cites.

    The model can overlook a literal match in a very long input. This costs nothing and can't.
    """
    cited: dict[str, list[tuple[int, int]]] = {}
    for c in citations:
        cited.setdefault(c.path, []).append((c.start, c.end))
    names = names_in(request)
    common: dict[str, int] = {}
    found: dict[tuple[str, int], str] = {}
    lines = {name: [(p, i, ln) for p, f in sorted(files.items()) if name in f.text for i, ln in enumerate(f.lines, 1) if name in ln]
             for name in names}
    for name in sorted(names, key=lambda n: len(lines[n])):  # rarest first, so a common class name can't push the renamed one off the list
        hits = lines[name]
        if len(hits) > _COMMON:
            common[name] = len(hits)
            continue
        for p, i, ln in hits:
            if not any(a <= i <= b for a, b in cited.get(p, ())):
                found.setdefault((p, i), ln.strip()[:160])
    if not found and not common:
        return None
    out: dict = {"count": len(found), "places": [f"{p}:{i}: {ln}" for (p, i), ln in list(found.items())[:limit]]}
    if len(found) > limit:
        out["not_listed"] = len(found) - limit
    if common:
        out["too_common_to_list"] = common
    return out
