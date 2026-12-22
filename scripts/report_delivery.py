"""Deliver the weekly report as a focused PR body and titled comments."""

import argparse
import re
import subprocess
from pathlib import Path

LIMIT = 60_000
MARKER = "<!-- weekly-repo-report-continuation -->"
DIRECTIVE = re.compile(r"^<!-- weekly-report-comment: ([^\n]+) -->$", re.MULTILINE)
NOTICE = "\n\n_Additional comparisons continue in the automated PR comments below._\n"


def byte_count(value):
    return len(value.encode("utf-8"))


def records(text):
    """Keep a bullet and its indented comparisons together; retain headings."""
    current = ""
    for line in text.splitlines(keepends=True):
        if line.startswith(("- ", "##", "**")) and current:
            yield current
            current = ""
        current += line
    if current:
        yield current


def chunks(text, budget):
    parts = []
    current = ""
    for record in records(text):
        if byte_count(record) > budget:
            # Never silently truncate a comparison or generate malformed Markdown.
            raise ValueError("One report entry exceeds the continuation budget")
        if current and byte_count(current + record) > budget:
            parts.append(current)
            current = ""
        current += record
    if current.strip():
        parts.append(current)
    return parts


def report_parts(report, limit=LIMIT):
    """Keep high-signal sections in the body; route named sections to comments."""
    sections = DIRECTIVE.split(report)
    primary = sections[0]
    groups = [(sections[i], sections[i+1]) for i in range(1, len(sections), 2)]
    groups = [(title, content) for title, content in groups if content.strip()]
    if not groups and byte_count(primary) <= limit:
        return primary, []

    def group_parts(title, content):
        # Include title, marker and conservative space for chunk numbering.
        prefix = f"{MARKER}\n## {title}"
        budget = limit - byte_count(prefix) - 48
        if budget <= 0:
            raise ValueError("Report limit too small for comment header")
        pieces = chunks(content, budget)
        return [
            prefix + (f" (part {i}/{len(pieces)})" if len(pieces) > 1 else "") +
            "\n\n" + piece.lstrip("\n")
            for i, piece in enumerate(pieces, 1)
        ]

    def index(entries):
        return NOTICE + "\n" + "".join(
            f"- {title}" + (f" ({len(parts)} comments)" if len(parts) > 1 else "") + "\n"
            for title, parts in entries
        )

    entries = [(title, group_parts(title, content)) for title, content in groups]
    body = primary.rstrip() + index(entries)
    if byte_count(body) > limit:
        # Pathological weeks can also overflow the main sections. Keep the
        # overview and as many whole primary records as fit, explicitly mark
        # the rest as primary overflow, and deliver it before routine comments.
        title = "Main report continuation"
        reserve = byte_count(index(entries)) + byte_count(title) + 60
        budget = limit - reserve
        if budget <= 0:
            raise ValueError("Comment index exceeds the configured limit")
        pieces = chunks(primary, budget)
        first = pieces[0] if pieces else ""
        remainder = "".join(pieces[1:])
        if remainder:
            entries.insert(0, (title, group_parts(title, remainder)))
        body = first.rstrip() + index(entries)
    comments = [part for _, parts in entries for part in parts]
    if any(byte_count(part) > limit for part in [body, *comments]):
        raise ValueError("Report part exceeds the configured limit")
    return body, comments


def prepare(body_path, directory):
    report = body_path.read_text(encoding="utf-8")
    body, comments = report_parts(report)
    directory.mkdir(parents=True, exist_ok=True)
    for stale in directory.glob("part-*.md"):
        stale.unlink()
    for i, comment in enumerate(comments, 1):
        (directory / f"part-{i:06}.md").write_text(comment, encoding="utf-8")
    body_path.write_text(body, encoding="utf-8")
    print(f"Report: {byte_count(report)} bytes; PR body: {byte_count(body)} bytes; "
          f"continuation comments: {len(comments)}")


def gh(*args):
    return subprocess.check_output(["gh", "api", *args], text=True)


def publish(repository, number, directory, api=gh):
    """Upsert only our bot's marked comments; leave human discussion intact."""
    endpoint = f"repos/{repository}/issues/{number}/comments"
    existing = api(
        endpoint, "--paginate",
        "--jq", '.[] | select(.user.login == "github-actions[bot]" and '
        f'(.body | startswith("{MARKER}\\n"))) | .id',
    ).split()
    parts = sorted(directory.glob("part-*.md"))
    for index, part in enumerate(parts):
        if index < len(existing):
            api(f"repos/{repository}/issues/comments/{existing[index]}",
                "--method", "PATCH", "-F", f"body=@{part}")
        else:
            api(endpoint, "--method", "POST", "-F", f"body=@{part}")
    for comment_id in existing[len(parts):]:
        api(f"repos/{repository}/issues/comments/{comment_id}", "--method", "DELETE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("body", type=Path)
    prep.add_argument("directory", type=Path)
    post = sub.add_parser("publish")
    post.add_argument("repository")
    post.add_argument("number", type=int)
    post.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.body, args.directory)
    else:
        publish(args.repository, args.number, args.directory)


if __name__ == "__main__":
    main()
