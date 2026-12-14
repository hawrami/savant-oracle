"""Secret redaction. Runs on every file before anything leaves the machine.

Replacements never add or remove newlines, so line numbers in the packed text
always match the file on disk.
"""
from __future__ import annotations

import fnmatch
import math
import re
from collections import Counter
from dataclasses import dataclass

# Files whose whole purpose is to hold credentials: never packed, always reported.
SECRET_FILES = [
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".netrc", "_netrc", ".pgpass", ".npmrc", ".pypirc",
    ".htpasswd", "credentials", "credentials.json", "client_secret*.json", "service-account*.json",
    "service_account*.json", "*.tfstate", "*.tfstate.backup", "*.tfvars", "*.ovpn", "secrets.yml",
    "secrets.yaml", "secrets.json", "secrets.toml",
]
# Templates of the above are documentation, not credentials.
SECRET_FILE_EXCEPTIONS = ["*.example", "*.sample", "*.template", "*.dist", "*.tmpl"]


def is_secret_file(name: str) -> bool:
    low = name.lower()
    if any(fnmatch.fnmatch(low, p) for p in SECRET_FILE_EXCEPTIONS):
        return False
    return any(fnmatch.fnmatch(low, p) for p in SECRET_FILES)


@dataclass(frozen=True)
class Redaction:
    line: int
    kind: str


# The body must look like key material (base64 lines, optional PEM headers), so code that only
# mentions a BEGIN marker is left alone and an unterminated key stops where the base64 stops.
_PRIVATE_KEY = re.compile(
    r"""-----BEGIN[ ](?:[A-Z0-9]+[ ])*PRIVATE[ ]KEY(?:[ ]BLOCK)?-----
        (?:(?:\\[nr]|[\s"'+\\,()]|\b[bru]{1,2}(?=["']))*                     # line joins, incl. string concatenation
           (?:[A-Za-z][A-Za-z\-]*:[ ][^\n"']*|[A-Za-z0-9+/=.]{8,}|=[A-Za-z0-9+/]{4}))+
        (?:(?:\\[nr]|[\s"'+\\,()])*[A-Za-z0-9+/=]{0,8}(?:\\[nr]|\s)*-----END[ ](?:[A-Z0-9]+[ ])*PRIVATE[ ]KEY(?:[ ]BLOCK)?-----)?""",
    re.X,
)

# (kind, pattern, group holding the secret)
_TOKENS: list[tuple[str, re.Pattern[str], int]] = [
    ("aws-access-key", re.compile(r"\b((?:AKIA|ASIA|AROA|AIDA)[0-9A-Z]{16})\b"), 1),
    ("github-token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"), 1),
    ("gitlab-token", re.compile(r"\b(glpat-[A-Za-z0-9_\-]{16,})"), 1),
    ("slack-token", re.compile(r"\b(xox[abeoprs]-[A-Za-z0-9\-]{10,})"), 1),
    ("slack-webhook", re.compile(r"hooks\.slack\.com/services/([A-Za-z0-9/]{20,})"), 1),
    ("google-api-key", re.compile(r"\b(AIza[0-9A-Za-z_\-]{35})"), 1),
    ("google-oauth", re.compile(r"\b(ya29\.[0-9A-Za-z_\-]{20,}|GOCSPX-[0-9A-Za-z_\-]{20,})"), 1),
    ("api-key", re.compile(r"\b((?:sk|pk|rk)[-_](?:live|test|ant|proj|or)[-_][A-Za-z0-9_\-]{16,}|sk-[A-Za-z0-9]{20,})"), 1),
    ("huggingface-token", re.compile(r"\b(hf_[A-Za-z0-9]{30,})"), 1),
    ("npm-token", re.compile(r"\b(npm_[A-Za-z0-9]{36})"), 1),
    ("pypi-token", re.compile(r"\b(pypi-[A-Za-z0-9_\-]{40,})"), 1),
    ("databricks-token", re.compile(r"\b(dapi[0-9a-f]{32})"), 1),
    ("jwt", re.compile(r"\b(eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})"), 1),
    ("azure-storage-key", re.compile(r"AccountKey=([A-Za-z0-9+/=]{40,})"), 1),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9_\-.=+/]{20,})"), 1),
]
_URL_CREDS = re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@'\"{}$<>]+:([^\s@/'\"{}$<>]{3,})@", re.I)

# secret-ish name = "value". The value is redacted only if it also looks random.
_KEYWORD = re.compile(
    r"(?i)passw(?:or)?d|pwd|secret|token|api[_\-]?key|access[_\-]?key|private[_\-]?key|credential|"
    r"auth[_\-]?key|encryption[_\-]?key|passphrase|signing[_\-]?key")
_ASSIGN = re.compile(
    r"""(?P<name>[\w\-]+)["']?\s*(?:=>|:=|[:=])\s*
    (?:[bru]{0,2}(?P<q>["'])(?P<qv>[^"'\n]{8,})(?P=q)|(?P<bare>[^\s"'\#,;(){}\[\]<>]{12,}))""", re.X)
# Names that point at a secret rather than holding one.
_NOT_SECRET_NAME = re.compile(r"(?i)[_\-](?:path|file|filename|uri|url|endpoint|dir|name|type|id|ttl|expiry|header)$")
# A long random-looking quoted literal with no helpful name next to it.
_LITERAL = re.compile(r"""["']([A-Za-z0-9+/_\-]{40,}={0,2})["']""")
_HEX = re.compile(r"^(?:0x)?[0-9a-fA-F\-]+$")


def entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def _classes(s: str) -> int:
    return sum((any(c.islower() for c in s), any(c.isupper() for c in s), any(c.isdigit() for c in s),
                any(not c.isalnum() for c in s)))


def _looks_random(v: str, bare: bool) -> bool:
    if any(t in v for t in ("{{", "${", "}}", "%(", "$(", "<", "[REDACTED")):
        return False  # template or placeholder, not a value
    if bare and re.fullmatch(r"[A-Za-z_][\w.]*", v) and not any(c.isdigit() for c in v):
        return False  # plain identifier or attribute access: token = self.access_token
    if bare and ("(" in v or re.fullmatch(r"[a-z_][a-z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)+", v)):
        return False  # dotted code reference: token = creds.oauth2_token
    if " " in v.strip():
        return False  # prose
    if "://" in v or re.match(r"^[~.]{0,2}/[\w.\-]+/", v) or re.search(r"\.(?:pem|p8|key|json|ya?ml|txt|sql|py)$", v):
        return False  # a URL or a path (passwords inside URLs are handled separately)
    if re.fullmatch(r"[a-z]+(?:[_\-. ][a-z]+)*", v):
        return False  # words, such as "my-test-password"
    digits = any(c.isdigit() for c in v)
    return (digits or _classes(v) >= 3) and entropy(v) >= 2.5


def _assignments(text: str):
    """Assignments whose own name is secret-ish. Scans only lines that contain a keyword."""
    done = -1
    for kw in _KEYWORD.finditer(text):
        if kw.start() < done:
            continue
        start = text.rfind("\n", 0, kw.start()) + 1
        end = text.find("\n", kw.end())
        done = end = len(text) if end < 0 else end
        for m in _ASSIGN.finditer(text, start, end):
            if _KEYWORD.search(m.group("name")) and not _NOT_SECRET_NAME.search(m.group("name")):
                yield m


def redact(text: str) -> tuple[str, list[Redaction]]:
    """Return (text with secrets masked, what was masked). Newlines are preserved exactly."""
    found: list[Redaction] = []
    spans: list[tuple[int, int, str]] = []

    for m in _PRIVATE_KEY.finditer(text):
        spans.append((m.start(), m.end(), "private-key"))
    for kind, rx, g in _TOKENS:
        spans += [(m.start(g), m.end(g), kind) for m in rx.finditer(text)]
    spans += [(m.start(1), m.end(1), "url-password") for m in _URL_CREDS.finditer(text)]
    for m in _assignments(text):
        g = "qv" if m.group("qv") is not None else "bare"
        calls = g == "bare" and text[m.end(g):m.end(g) + 1] == "("  # token = b64decode(x)
        if not calls and _looks_random(m.group(g), bare=g == "bare"):
            spans.append((m.start(g), m.end(g), "assigned-secret"))
    for m in _LITERAL.finditer(text):
        v = m.group(1)
        if not _HEX.match(v) and _classes(v) >= 3 and entropy(v) >= 4.5:
            spans.append((m.start(1), m.end(1), "high-entropy-string"))

    if not spans:
        return text, found
    # merge overlaps, keeping the first kind
    spans.sort(key=lambda s: (s[0], -s[1]))
    merged: list[list] = []
    for a, b, k in spans:
        if merged and a < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b, k])

    out, pos, line = [], 0, 1
    for a, b, k in merged:
        out.append(text[pos:a])
        line += text.count("\n", pos, a)
        found.append(Redaction(line, k))
        body = text[a:b]
        # mask each line of the match separately so the line count cannot change
        out.append("\n".join(f"[REDACTED:{k}]" + ("\r" if ln.endswith("\r") else "") if ln.strip() else ln
                             for ln in body.split("\n")))
        line += body.count("\n")
        pos = b
    out.append(text[pos:])
    return "".join(out), found
