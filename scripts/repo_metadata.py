"""Transient public repository context shared by weekly report renderers."""

import json
import re
from pathlib import Path
from urllib.parse import quote, urlsplit


def public_metadata(*lists):
    records = {}
    for repos in lists:
        for repo in repos:
            if repo.get("private") is not False or repo.get("visibility") != "public":
                continue
            name = repo.get("full_name")
            if name:
                records[name] = {field: repo[field] for field in
                                 ("language", "stargazers_count", "description", "homepage", "topics")
                                 if field in repo}
    return records


def load_metadata(path="repo_metadata.json"):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def plain(value):
    value = " ".join(str(value or "").split())
    return re.sub(r"([\\\x60*_\[\]<>~])", r"\\\1", value)


def homepage_link(value):
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return plain(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return plain(value)
    label = plain(parsed.hostname.removeprefix("www.") +
                  (parsed.path.rstrip("/") if parsed.path != "/" else ""))
    url = quote(value, safe=":/?#@!$&'*+,;=%~-._")
    return f"🔗 [{label}]({url})"


def star_count(count):
    if type(count) is not int or count < 0:
        return ""
    if count >= 1_000_000:
        return f"★ {count / 1_000_000:.1f}m"
    if count >= 1000:
        return f"★ {count / 1000:.1f}k"
    return f"★ {count}"


def context(record, *, tags=False, description=True):
    """Unknown metadata is omitted, never represented as zero."""
    parts = [plain(record.get("language")), star_count(record.get("stargazers_count")),
             homepage_link(record.get("homepage"))]
    if description:
        parts.append(plain(record.get("description")))
    if tags and record.get("topics"):
        parts.append("Topics: " + ", ".join(plain(t) for t in record["topics"]))
    return " — ".join(p for p in parts if p)
