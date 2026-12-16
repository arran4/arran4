"""Fit weekly report comparisons into a PR body and, only if needed, comments."""

import argparse
import re
import subprocess
from pathlib import Path

LIMIT = 60_000
MARKER = "<!-- weekly-repo-report-continuation -->"
# Only shorten links whose label is exactly the repository path. Preserve
# arbitrary links, release tags, descriptions and all before/after values.
REPO_LINK = re.compile(r"\[([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\]\(https://github\.com/\1\)")
NOTICE = "\n\n_Additional comparisons continue in the numbered automated PR comments below._\n"


def byte_count(value):
    return len(value.encode("utf-8"))


def compact(report):
    return REPO_LINK.sub(r"<https://github.com/\1>", report)


def report_parts(report, limit=LIMIT):
    """Return the PR body and ordered continuation comment bodies."""
    if byte_count(report) <= limit:
        return report, []
    report = compact(report)
    if byte_count(report) <= limit:
        return report, []

    # A details block cannot span comments. Uncollapse the generated release
    # section in this fallback, preserving its heading and every entry.
    report = re.sub(
        r"(?m)^<details>\n<summary>(Other latest-release changes \(\d+\))</summary>\n",
        r"**\1**\n", report,
    )
    report = re.sub(r"(?m)^</details>\n", "", report)

    # Keep each top-level bullet and its indented before/after lines together.
    # A heading is kept with the first following entry when possible.
    records = []
    current = ""
    for line in report.splitlines(keepends=True):
        if line.startswith(("- ", "#", "**")) and current:
            records.append(current)
            current = ""
        current += line
    if current:
        records.append(current)

    # Reserve space for the notice and numbered comment headers, including
    # UTF-8 overhead. A single generated entry should be much smaller.
    budget = limit - max(byte_count(NOTICE), byte_count(MARKER) + 100)
    if budget <= 0:
        raise ValueError("Report limit too small for continuation headers")
    chunks = []
    chunk = ""
    for record in records:
        if byte_count(record) > budget:
            raise ValueError("One report entry exceeds the continuation budget")
        if chunk and byte_count(chunk + record) > budget:
            chunks.append(chunk)
            chunk = ""
        chunk += record
    if chunk:
        chunks.append(chunk)

    if len(chunks) == 1:
        return chunks[0], []
    comments = [
        f"{MARKER}\n## Weekly repository update — continuation {i}/{len(chunks)-1}\n\n{chunk}"
        for i, chunk in enumerate(chunks[1:], 1)
    ]
    body = chunks[0] + NOTICE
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
