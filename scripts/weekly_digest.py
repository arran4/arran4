"""Human-readable weekly PR digest for changes to repository tables.

The diff parser supplies the canonical change records. This module renders a
quick-to-scan, complete change-only report without a duplicated appendix.
"""

import sys
import re
from urllib.parse import quote

if __package__:
    from .repo_metadata import context, homepage_link
else:
    from repo_metadata import context, homepage_link


def _repo_link(repo):
    name = repo.key
    url = repo.repo_url or repo.old_repo_url
    return f"[{name}]({url})" if url else f"`{name}`"


def _tag(value):
    if not value:
        return ""
    return re.sub(r" \(\d{4}-\d{2}-\d{2}\)$", "", value.strip())


def _labelled_release(repo, release, get_release_link, *, old=False):
    tag = _tag(release)
    if not tag:
        return "(none)"
    url = (repo.old_repo_url or repo.repo_url) if old else (repo.repo_url or repo.old_repo_url)
    # Code spans need a delimiter longer than any run of backticks in the tag.
    fence = "`" * (1 + max((len(m) for m in re.findall(r"`+", tag)), default=0))
    label = f"{fence} {tag} {fence}" if "`" in tag else f"{fence}{tag}{fence}"
    if url and url.startswith("https://github.com/"):
        return f"[{label}]({url}/releases/tag/{quote(tag, safe='')})"
    return label


def _gap_days(repo, parse_date):
    before = parse_date(repo.old_release)
    after = parse_date(repo.release)
    if before and after:
        return (after - before).days
    return None


def _release_line(repo, parse_date, get_release_link, metadata, languages):
    old = _labelled_release(repo, repo.old_release, get_release_link, old=True)
    new = _labelled_release(repo, repo.release, get_release_link)
    days = _gap_days(repo, parse_date)
    interval = f" ({days:+d}d)" if days is not None else ""
    date = parse_date(repo.release)
    line = f"{_repo_link(repo)}: {old} → {new}{interval}"
    if date:
        line += f" · {date:%Y-%m-%d}"
    if repo.repo_url and repo.repo_url == repo.old_repo_url and _tag(repo.release) and _tag(repo.old_release):
        before, after = (quote(_tag(r), safe="") for r in (repo.old_release, repo.release))
        line += f" · [compare]({repo.repo_url}/compare/{before}...{after})"
    return _with_context(line, repo, metadata, languages)


def _with_context(line, repo, metadata, languages, *, tags=False, description=True):
    current = repo.has_new
    record = {
        "description": repo.desc if current else repo.old_desc,
        "homepage": repo.homepage if current else repo.old_homepage,
        "topics": sorted(repo.get_tags_set(current)),
        "language": languages.get(repo.key),
    }
    if current:
        record.update(metadata.get(repo.key, {}))
    else:
        # A removed table entry may still be a public repository in another
        # source. Keep last-known table fields, but show available live counts.
        live = metadata.get(repo.key, {})
        for field in ("language", "stargazers_count"):
            if field in live:
                record[field] = live[field]
    details = context(record, tags=tags, description=description)
    return line + (" — " + details if details else "")


def _print_items(out, label, items):
    if items:
        print(f"\n**{label} ({len(items)})**", file=out)
        for item in items:
            print(f"- {item}", file=out)


def render_report(repo_changes, languages, format_card, parse_date,
                  get_release_link, escape_md, bold_difference=None, out=None, metadata=None):
    """Print every tracked change once, with before/after comparisons."""
    if out is None:
        out = sys.stdout
    metadata = metadata or {}
    repos = sorted(repo_changes.values(), key=lambda r: (r.key or "").casefold())
    if not repos:
        print("No tracked repository changes were detected.", file=out)
        return

    added_stars, added_repos, removed_repos = [], [], []
    descriptions, tags, homepages, licenses, renames, releases = [], [], [], [], [], []
    for repo in repos:
        link = _repo_link(repo)
        enriched = _with_context(link, repo, metadata, languages)
        if not repo.has_new:
            removed_repos.append(_with_context(link, repo, metadata, languages, tags=True))
            continue
        if not repo.has_old:
            line = _with_context(link, repo, metadata, languages, tags=True)
            if repo.release:
                line += f"; latest {_labelled_release(repo, repo.release, get_release_link)}"
                date = parse_date(repo.release)
                if date:
                    line += f" ({date:%Y-%m-%d})"
            if repo.is_star and repo.source_lists == {'latest release'}:
                added_stars.append(line)
            else:
                added_repos.append(line)
            continue

        if repo.old_name != repo.name or repo.old_repo_url != repo.repo_url:
            renames.append(f"{enriched}: formerly `{repo.old_name or repo.key}`")
        if repo.desc != repo.old_desc:
            descriptions.append((_with_context(link, repo, metadata, languages, description=False), repo.old_desc or "", repo.desc or ""))
        before, after = repo.get_tags_set(False), repo.get_tags_set(True)
        if before != after:
            changes = [f"+`{escape_md(t)}`" for t in sorted(after - before)]
            changes += [f"−`{escape_md(t)}`" for t in sorted(before - after)]
            tags.append(f"{enriched}: {', '.join(changes)}")
        if repo.homepage != repo.old_homepage:
            homepages.append(
                f"{enriched}: {homepage_link(repo.old_homepage) or '(none)'} → "
                f"{homepage_link(repo.homepage) or '(none)'}"
            )
        if repo.license != repo.old_license:
            licenses.append(f"{enriched}: `{escape_md(repo.old_license or 'none')}` → "
                            f"`{escape_md(repo.license or 'none')}`")
        if repo.release != repo.old_release:
            releases.append(repo)

    print("## Weekly change overview\n", file=out)
    print("| Tracked changes | Count |", file=out)
    print("| --- | ---: |", file=out)
    for label, count in [
        ("Repositories with table changes", len(repos)),
        ("New starred-table entries", len(added_stars)),
        ("Other new table entries", len(added_repos)),
        ("Removed from tables", len(removed_repos)),
        ("Description changes", len(descriptions)),
        ("Topic/tag changes", len(tags)),
        ("Homepage changes", len(homepages)),
        ("License changes", len(licenses)),
        ("Possible renames or transfers (table matching)", len(renames)),
        ("Latest-release changes", len(releases)),
    ]:
        print(f"| {label} | {count} |", file=out)
    print("\nCounts describe changes to table rows, not all releases published during the week. A row appearing or disappearing does not establish repository creation or deletion. See repository state changes for lifecycle comparisons.", file=out)

    if added_stars or added_repos or removed_repos:
        print("\n## Table membership changes", file=out)
        _print_items(out, "New starred-table entries", added_stars)
        _print_items(out, "Other new table entries", added_repos)
        _print_items(out, "Removed from tables", removed_repos)

    if releases:
        print("\n## Release digest\n", file=out)
        print(f"**{len(releases)} repositories changed their latest release.** "
              "Intervals compare the publication dates of the previously recorded and current latest releases; "
              "intermediate versions may have been skipped.", file=out)
        long_gap = sorted((r for r in releases if (_gap_days(r, parse_date) or 0) >= 100),
                          key=lambda r: (-_gap_days(r, parse_date), r.key.casefold()))
        other = [r for r in releases if r not in long_gap]
        other.sort(key=lambda r: (-(_gap_days(r, parse_date) if _gap_days(r, parse_date) is not None else -1), r.key.casefold()))
        _print_items(out, "Long-gap releases (100+ days)",
                     [_release_line(r, parse_date, get_release_link, metadata, languages) for r in long_gap])

    if descriptions or tags or homepages or licenses or renames:
        print("\n<!-- weekly-report-comment: Metadata changes -->", file=out)
        if descriptions:
            print(f"\n**Descriptions ({len(descriptions)})**", file=out)
            for link, old, new in descriptions:
                if bold_difference:
                    before, after = bold_difference(old, new)
                else:
                    before, after = escape_md(old), escape_md(new)
                print(f"- {link}", file=out)
                print(f"  - **Before:** {before or '(none)'}", file=out)
                print(f"  - **After:** {after or '(none)'}", file=out)
        _print_items(out, "Topics and tags (+added, −removed)", tags)
        _print_items(out, "Homepages", homepages)
        _print_items(out, "Licenses", licenses)
        _print_items(out, "Possible renames and transfers (table matching)", renames)

    if releases:
        buckets = [
            ("30–99 days", lambda d: d is not None and 30 <= d < 100),
            ("8–29 days", lambda d: d is not None and 8 <= d < 30),
            ("Within 7 days", lambda d: d is not None and 0 <= d < 8),
            ("Newly tagged or undated", lambda d: d is None or d < 0),
        ]
        for label, matches in buckets:
            rows = [r for r in other if matches(_gap_days(r, parse_date))]
            if rows:
                print(f"\n<!-- weekly-report-comment: Other latest-release changes — {label} -->", file=out)
                _print_items(out, label,
                             [_release_line(r, parse_date, get_release_link, metadata, languages) for r in rows])
