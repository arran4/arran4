"""Track public repository state independently of the profile tables."""

import argparse
import json
import subprocess
from pathlib import Path

if __package__:
    from .repo_metadata import public_metadata, load_metadata, context
else:
    from repo_metadata import public_metadata, load_metadata, context

FIELDS = {
    "archived": "Archive status",
    "disabled": "Disabled status",
    "fork": "Fork status",
    "is_template": "Template status",
    "default_branch": "Default branch",
    "language": "Primary language",
    "mirror_url": "Mirror URL",
    "has_issues": "Issues enabled",
    "has_discussions": "Discussions enabled",
    "has_wiki": "Wiki enabled",
}


def snapshot(owned, starred):
    records = {}
    for source, repositories in (("owned", owned), ("starred", starred)):
        if not isinstance(repositories, list):
            raise ValueError("Expected a repository list")
        for repo in repositories:
            # The profile repository is public. Never persist private metadata.
            if repo.get("private") is not False or repo.get("visibility", "public") != "public":
                continue
            key = str(repo["id"])
            record = records.setdefault(key, {"name": repo["full_name"], "sources": []})
            if source not in record["sources"]:
                record["sources"].append(source)
            for field in FIELDS:
                if field in repo and field not in record:
                    record[field] = repo[field]
    return records


def save_snapshot(records, path):
    # Keep one stable line per repository for small, reviewable Git diffs.
    lines = [
        "  " + json.dumps(key) + ": " + json.dumps(records[key], sort_keys=True)
        for key in sorted(records, key=int)
    ]
    Path(path).write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def link(record):
    name = record["name"]
    return f"[{name}](https://github.com/{name})"


def display(value):
    if value is None:
        return "(none)"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value).replace("\n", " ").replace("|", r"\|")


def historical_table_context(ref):
    """Recover last-known static context from the previously published tables."""
    if __package__:
        from .parse_diff import Row
    else:
        from parse_diff import Row
    records = {}
    for path in ("README.md", "licenses.md", "starred.md"):
        result = subprocess.run(["git", "show", f"{ref}:{path}"], text=True,
                                capture_output=True)
        if result.returncode:
            continue
        for line in result.stdout.splitlines():
            if not line.startswith("| ["):
                continue
            row = Row(line)
            if row.repo_url == f"https://github.com/{row.name}":
                records[row.name] = {"description": row.desc, "homepage": row.homepage,
                                     "topics": sorted(row.get_tags_set())}
    return records


def compare(previous, current, metadata=None, historical=None):
    changes = {}

    def add(category, line):
        if metadata is not None:
            record = current.get(key) or previous[key]
            old_details = (historical or {}).get(record["name"], {})
            details = context({**old_details, **record, **metadata.get(record["name"], {})}, tags=True)
            if details:
                line += " — " + details
        changes.setdefault(category, []).append(line)

    for key in sorted(previous.keys() | current.keys(),
                      key=lambda k: (current.get(k) or previous[k])["name"].casefold()):
        old, new = previous.get(key), current.get(key)
        if old is None or new is None:
            record = new or old
            add("Newly observed" if new else "No longer observed",
                f"{link(record)} ({', '.join(record['sources'])})")
            continue
        if old["name"] != new["name"]:
            add("Renamed or transferred (by repository ID)",
                f"{link(new)}: formerly {old['name']}")
        for source, label in (("owned", "Owned-list"), ("starred", "Starred-list")):
            if (source in old["sources"]) != (source in new["sources"]):
                add(f"{label} membership changes",
                    f"{link(new)}: {'added' if source in new['sources'] else 'removed'}")
        for field, label in FIELDS.items():
            if field not in old or field not in new:
                continue
            before, after = old[field], new[field]
            if before == after:
                continue
            # Null is meaningful for language and mirror URL, not boolean flags.
            if field not in ("language", "mirror_url") and (before is None or after is None):
                continue
            if field == "archived":
                add("Archived" if after else "Unarchived", link(new))
            elif field == "disabled":
                add("Disabled" if after else "Re-enabled", link(new))
            else:
                add(label, f"{link(new)}: {display(before)} → {display(after)}")
    return changes


def report(current, previous=None, metadata=None, historical=None):
    print("## Repository state changes\n")
    if previous is None:
        print("Initial public repository-state baseline; prior lifecycle changes cannot be reconstructed.")
        return
    changes = compare(previous, current, metadata, historical)
    if not changes:
        print("No repository state changes detected.")
        return
    print("Net changes against the previous merged snapshot, matched by repository ID. "
          "Absence does not establish deletion or un-starring.\n")
    # Surface lifecycle changes before less significant metadata changes.
    priority = ["Archived", "Unarchived", "Disabled", "Re-enabled",
                "Renamed or transferred (by repository ID)", "Newly observed", "No longer observed"]
    for category in sorted(changes, key=lambda c: (priority.index(c) if c in priority else len(priority), c)):
        lines = changes[category]
        print(f"**{category} ({len(lines)})**")
        for line in lines:
            print(f"- {line}")
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("snapshot")
    build.add_argument("owned")
    build.add_argument("starred")
    build.add_argument("output")
    build.add_argument("--metadata")
    digest = sub.add_parser("report")
    digest.add_argument("current")
    digest.add_argument("previous", nargs="?")
    digest.add_argument("--metadata")
    digest.add_argument("--previous-ref")
    args = parser.parse_args()
    if args.command == "snapshot":
        owned, starred = load(args.owned), load(args.starred)
        save_snapshot(snapshot(owned, starred), args.output)
        if args.metadata:
            Path(args.metadata).write_text(json.dumps(public_metadata(owned, starred),
                                                       ensure_ascii=False, sort_keys=True),
                                            encoding="utf-8")
    else:
        report(load(args.current), load(args.previous) if args.previous else None,
               load_metadata(args.metadata) if args.metadata else None,
               historical_table_context(args.previous_ref) if args.previous_ref else None)


if __name__ == "__main__":
    main()
