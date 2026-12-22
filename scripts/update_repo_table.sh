#!/usr/bin/env bash
set -euo pipefail

USER="arran4"

TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

fetch_github_api() {
  local url="$1"
  local accept_header="$2"
  local output_file="$3"

  echo "Fetching: $url" >&2

  local curl_opts=(
    -sSL
    -H "Accept: $accept_header"
    -w "%{http_code}"
  )

  if [ -n "${GITHUB_TOKEN:-}" ]; then
    curl_opts+=(-H "Authorization: Bearer $GITHUB_TOKEN")
  fi

  local response_file="$TMP_DIR/curl_response"
  local headers_file="$TMP_DIR/curl_headers"
  local http_code
  local max_retries=5
  local attempt=0

  while [ $attempt -lt $max_retries ]; do
    if ! http_code=$(curl "${curl_opts[@]}" -D "$headers_file" -o "$response_file" "$url"); then
      local exit_code=${PIPESTATUS[0]}
      echo "Error fetching $url (curl exit code $exit_code)" >&2
      if [ $attempt -eq $((max_retries-1)) ]; then
        return $exit_code
      fi
      local sleep_time=$((2 ** attempt))
      echo "Retrying in $sleep_time seconds (attempt $((attempt+1))/$max_retries)..." >&2
      sleep $sleep_time
      attempt=$((attempt+1))
      continue
    fi

    if [ "$http_code" -eq 200 ]; then
      mv "$response_file" "$output_file"
      return 0
    fi

    if [ "$http_code" -eq 403 ] || [ "$http_code" -eq 429 ] || [ "$http_code" -ge 500 ]; then
      if [ $attempt -eq $((max_retries-1)) ]; then
        echo "Error fetching $url: HTTP status $http_code (Max retries reached)" >&2
        return 22
      fi

      local sleep_time=$((2 ** attempt))
      local retry_after=$(grep -i '^Retry-After:' "$headers_file" | tail -n 1 | awk '{print $2}' | tr -d '\r' || true)
      local reset_time=$(grep -i '^x-ratelimit-reset:' "$headers_file" | tail -n 1 | awk '{print $2}' | tr -d '\r' || true)

      if [ -n "$retry_after" ] && [ "$retry_after" -eq "$retry_after" ] 2>/dev/null; then
        sleep_time=$retry_after
      elif [ -n "$reset_time" ] && [ "$reset_time" -eq "$reset_time" ] 2>/dev/null; then
        local current_time=$(date +%s)
        if [ "$reset_time" -gt "$current_time" ]; then
          sleep_time=$((reset_time - current_time + 1))
        fi
      fi

      echo "HTTP Error $http_code fetching $url. Retrying in $sleep_time seconds (attempt $((attempt+1))/$max_retries)..." >&2
      sleep $sleep_time
      attempt=$((attempt+1))
      continue
    fi

    echo "Error fetching $url: HTTP status $http_code" >&2
    echo "Response body:" >&2
    cat "$response_file" >&2
    return 22
  done

  echo "Max retries exceeded for fetching $url" >&2
  return 22
}

PAGE=1
ALL="$TMP_DIR/all.json"
: > "$ALL"

while true; do
  PAGE_FILE="$TMP_DIR/page_${PAGE}.json"
  fetch_github_api "https://api.github.com/users/${USER}/repos?per_page=100&page=${PAGE}" "application/vnd.github.mercy-preview+json" "$PAGE_FILE"
  COUNT=$(jq 'length' "$PAGE_FILE")
  jq -s 'add' "$ALL" "$PAGE_FILE" > "$ALL.tmp"
  mv "$ALL.tmp" "$ALL"
  if [ "$COUNT" -lt 100 ]; then
    break
  fi
  PAGE=$((PAGE+1))
  sleep 1
done

# Both sources feed a public profile. Filter before any table or release work.
jq '[.[] | select(.private == false and .visibility == "public")]' "$ALL" > "$ALL.tmp"
mv "$ALL.tmp" "$ALL"

FILTERED="$TMP_DIR/filtered.json"
jq '[.[] | select(.fork == false and .archived == false)]' "$ALL" > "$FILTERED"

SORTED="$TMP_DIR/sorted.json"
jq 'sort_by(.name)' "$FILTERED" > "$SORTED"

SYNONYMS='{
  "golang": "go",
  "golang-library": ["go", "library"],
  "go-library": ["go", "library"],
  "util": "utility",
  "fun": "for-fun",
  "amusement": "for-fun",
  "rss-generator": "rss",
  "rss-gen": "rss",
  "awesome": "awesome-list",
  "dart-library": "dart",
  "dartlang": "dart",
  "tool": "utility",
  "github-action": "github-actions",
  "github-workflow": "github-actions",
  "githubpages": "github-pages",
  "gentoo-overlay": ["gentoo", "overlay"],
  "gentoo-portage-overlay": ["gentoo", "overlay"],
  "portage-overlay": ["gentoo", "overlay"],
  "google-appengine": "google-app-engine",
  "go-google-app-engine": ["go", "google-app-engine"],
  "cli-tool": "cli",
  "cli-app": "cli",
  "commandline-tool": "cli",
  "command-line": "cli",
  "desktop-app": "desktop",
  "desktop-util": "desktop",
  "dotfile": "dotfiles",
  "flutter-library": ["flutter", "library"],
  "testing": "test",
  "games": "game",
  "mac": "macos",
  "systemtray": "system-tray",
  "system-tray-icons": "system-tray",
  "sys-icon": "system-tray",
  "cheetsheet": "cheatsheet",
  "vimcheatsheet": ["vim", "cheatsheet"],
  "vim-cheatsheet": ["vim", "cheatsheet"]
}'
MIN_TAG_COUNT=3

INTERESTING_TAGS=$(jq -c --argjson synonyms "$SYNONYMS" --argjson min_count "$MIN_TAG_COUNT" '[.[].topics | select(. != null) | [ .[] | if $synonyms[.] then (if ($synonyms[.] | type) == "array" then $synonyms[.][] else $synonyms[.] end) else . end ] | unique | .[]] | group_by(.) | map({tag: .[0], count: length}) | sort_by(-.count) | map(select(.count >= $min_count)) | map(.tag)' "$SORTED")

COMMON_JQ='
  def calc_score($new_size; $tags_len):
    if $tags_len == 0 then 10
    elif $new_size >= 4 and $new_size <= 9 then 100
    elif $new_size >= 2 and $new_size <= 3 then 50 + $new_size
    elif $new_size > 9 then 40 - $new_size
    else 0 end;

  def optimize_groups:
    until(.changed == false or .iteration >= 20;
      .changed = false
      | .iteration = .iteration + 1
      | .groups = (
          reduce .items[] as $item ({};
            .[($item.tags | tojson)] = (.[($item.tags | tojson)] // 0) + 1
          )
        )
      | reduce range(.items | length) as $idx (.;
          .groups as $g
          | .items[$idx] as $item
          | if ($item.tags | length) > 0 and $g[($item.tags | tojson)] == 1 then
              (
                [
                  range($item.tags | length) |
                  . as $i |
                  ($item.tags[:$i] + $item.tags[$i+1:]) as $cand_tags |
                  (($g[($cand_tags | tojson)] // 0) + 1) as $new_size |
                  {
                    tags: $cand_tags,
                    score: calc_score($new_size; $cand_tags | length)
                  }
                ]
                | sort_by([-.score, .tags])
                | .[0]
              ) as $best
              | if $best != null and $best.score > 0 then
                  .items[$idx].tags = $best.tags
                  | .groups[($item.tags | tojson)] = (.groups[($item.tags | tojson)] - 1)
                  | .groups[($best.tags | tojson)] = (.groups[($best.tags | tojson)] // 0) + 1
                  | .changed = true
                else
                  .
                end
            else
              .
            end
        )
    )
    | .items;

  def interesting_tags: $ext_interesting_tags;
  def synonyms: $ext_synonyms;
  def normalize_topics($topics):
    ($topics // []) | [ .[] | if synonyms[.] then (if (synonyms[.] | type) == "array" then synonyms[.][] else synonyms[.] end) else . end ] | unique;
  def initial_tags($topics):
    normalize_topics($topics) as $all
    | [ $all[] | select(. as $tag | (interesting_tags | index($tag)) != null) ] | sort;
  def tag_label($tags):
    if ($tags | length) == 0 then null
    elif ($tags | length) == 1 then $tags[0]
    else ($tags | join(" + "))
    end;
  def grouped_tags($topics; $optimized_tags):
    normalize_topics($topics) as $all
    | (reduce $all[] as $tag (
        {selected: [], other: []};
        if (($optimized_tags | index($tag)) != null) then
          .selected += [$tag]
        else
          .other += [$tag]
        end
      )) as $parts
    | if ($parts.selected | length) >= 2 then
        [($parts.selected | sort | join(" + "))] + $parts.other
      else
        $parts.selected + $parts.other
      end;
'

TABLE="$TMP_DIR/table.md"
jq -r --arg user "$USER" --argjson ext_interesting_tags "$INTERESTING_TAGS" --argjson ext_synonyms "$SYNONYMS" "$COMMON_JQ"'
  def repo_row($repo):
    "| [" + $user + "/" + $repo.name + "](https://github.com/" + $user + "/" + $repo.name + ")"
    + (if $repo.homepage != null and $repo.homepage != "" then " [🔗](" + $repo.homepage + ")" else "" end) + " | "
    + ($repo.description // "") + " | "
    + (grouped_tags($repo.topics; $repo.tags) | join(", ")) + " |";
  def table_for($heading; $repos):
    if ($repos | length) == 0 then null
    else
      "### " + $heading + "\n"
      + "| Repository | Description | Tags |\n"
      + "|---|---|---|\n"
      + ($repos | map(repo_row(.)) | join("\n"))
      + "\n"
    end;
  {
    items: [.[] | {name: .name, description: .description, topics: .topics, homepage: .homepage, tags: initial_tags(.topics)}],
    iteration: 0,
    changed: true
  } | optimize_groups | map(.label = tag_label(.tags)) as $items
  | (
      $items
      | map(select(.label != null))
      | group_by(.label)
      | sort_by(.[0].label)
      | map(table_for(.[0].label; .))
    ) as $group_tables
  | (
      $items
      | map(select(.label == null))
      | table_for("Unmatched"; .)
    ) as $unmatched_table
  | ($group_tables + [$unmatched_table])
  | map(select(. != null and . != ""))
  | join("\n")
' "$SORTED" > "$TABLE"

LICENSES_TABLE="$TMP_DIR/licenses_table.md"
jq -r --arg user "$USER" --argjson ext_interesting_tags "$INTERESTING_TAGS" --argjson ext_synonyms "$SYNONYMS" "$COMMON_JQ"'
  def repo_row_license($repo):
    "| [" + $user + "/" + $repo.name + "](https://github.com/" + $user + "/" + $repo.name + ")"
    + (if $repo.homepage != null and $repo.homepage != "" then " [🔗](" + $repo.homepage + ")" else "" end) + " | "
    + ($repo.description // "") + " | "
    + ($repo.license.spdx_id // $repo.license.name // "") + " | "
    + (grouped_tags($repo.topics; $repo.tags) | join(", ")) + " |";
  def table_for_license($heading; $repos):
    if ($repos | length) == 0 then null
    else
      "### " + $heading + "\n"
      + "| Repository | Description | License | Tags |\n"
      + "|---|---|---|---|\n"
      + ($repos | map(repo_row_license(.)) | join("\n"))
      + "\n"
    end;
  def license_group($license):
    if ($license == null or ($license.spdx_id == null and $license.name == null)) then "No License"
    else ($license.spdx_id // $license.name)
    end;
  {
    items: [.[] | {label: license_group(.license), name: .name, description: .description, topics: .topics, homepage: .homepage, license: .license, tags: initial_tags(.topics)}],
    iteration: 0,
    changed: true
  } | optimize_groups as $items
  | (
      $items
      | group_by(.label)
      | sort_by(.[0].label)
      | map(table_for_license(.[0].label; .))
    )
  | map(select(. != null and . != ""))
  | join("\n")
' "$SORTED" > "$LICENSES_TABLE"


README="README.md"
START='<!--repos-start-->'
END='<!--repos-end-->'

awk -v start="$START" -v end="$END" -v table_file="$TABLE" '
FNR==NR{lines[NR]=$0;next}
$0==start{print;for(i=1;i<=length(lines);i++)print lines[i];skip=1;next}
$0==end{skip=0;print;next}
!skip{print}
' "$TABLE" "$README" > "$README.tmp" && mv "$README.tmp" "$README"

LICENSES_MD="licenses.md"
if [ ! -f "$LICENSES_MD" ]; then
  echo "# Licenses" > "$LICENSES_MD"
  echo "" >> "$LICENSES_MD"
  echo "List of repositories and their licenses." >> "$LICENSES_MD"
  echo "" >> "$LICENSES_MD"
  echo "$START" >> "$LICENSES_MD"
  echo "$END" >> "$LICENSES_MD"
fi

awk -v start="$START" -v end="$END" -v table_file="$LICENSES_TABLE" '
FNR==NR{lines[NR]=$0;next}
$0==start{print;for(i=1;i<=length(lines);i++)print lines[i];skip=1;next}
$0==end{skip=0;print;next}
!skip{print}
' "$LICENSES_TABLE" "$LICENSES_MD" > "$LICENSES_MD.tmp" && mv "$LICENSES_MD.tmp" "$LICENSES_MD"

PAGE=1
ALL_STARRED="$TMP_DIR/all_starred.json"
: > "$ALL_STARRED"

while true; do
  PAGE_FILE="$TMP_DIR/page_starred_${PAGE}.json"
  fetch_github_api "https://api.github.com/users/${USER}/starred?per_page=100&page=${PAGE}" "application/vnd.github.v3+json" "$PAGE_FILE"
  COUNT=$(jq 'length' "$PAGE_FILE")
  jq -s 'add' "$ALL_STARRED" "$PAGE_FILE" > "$ALL_STARRED.tmp"
  mv "$ALL_STARRED.tmp" "$ALL_STARRED"
  if [ "$COUNT" -lt 100 ]; then
    break
  fi
  PAGE=$((PAGE+1))
  sleep 1
done

jq '[.[] | select(.private == false and .visibility == "public")]' "$ALL_STARRED" > "$ALL_STARRED.tmp"
mv "$ALL_STARRED.tmp" "$ALL_STARRED"

STARRED_RELEASES="$TMP_DIR/starred_releases.json"
if [ -z "${GITHUB_TOKEN:-}" ]; then
  echo "Error: GITHUB_TOKEN is not set. Aborting to prevent wiping out release history." >&2
  exit 1
fi
python3 scripts/fetch_starred_releases.py "$ALL_STARRED" "$STARRED_RELEASES" || exit 1

ALL_STARRED_WITH_RELEASES="$TMP_DIR/all_starred_with_releases.json"
jq -s '.[0] as $releases | .[1] | map(. + {latest_release_tag: $releases[.full_name | ascii_downcase]?.tagName, latest_release_date: $releases[.full_name | ascii_downcase]?.publishedAt})' "$STARRED_RELEASES" "$ALL_STARRED" > "$ALL_STARRED_WITH_RELEASES"
mv "$ALL_STARRED_WITH_RELEASES" "$ALL_STARRED"

SORTED_STARRED="$TMP_DIR/sorted_starred.json"
jq 'sort_by(.full_name // .name)' "$ALL_STARRED" > "$SORTED_STARRED"

STARRED_TABLE="$TMP_DIR/starred_table.md"
jq -r --argjson ext_interesting_tags "$INTERESTING_TAGS" --argjson ext_synonyms "$SYNONYMS" "$COMMON_JQ"'
  def repo_row_starred($repo):
    "| [" + ($repo.full_name // $repo.name) + "](" + $repo.html_url + ")"
    + (if $repo.homepage != null and $repo.homepage != "" then " [🔗](" + $repo.homepage + ")" else "" end) + " | "
    + ($repo.description // "") + " | "
    + (if $repo.latest_release_tag != null then $repo.latest_release_tag + (if $repo.latest_release_date != null then " (" + ($repo.latest_release_date[0:10]) + ")" else "" end) else "" end) + " | "
    + (grouped_tags($repo.topics; $repo.tags) | join(", ")) + " |";
  def table_for_starred($heading; $repos):
    if ($repos | length) == 0 then null
    else
      "### " + $heading + "\n"
      + "| Repository | Description | Latest Release | Tags |\n"
      + "|---|---|---|---|\n"
      + ($repos | map(repo_row_starred(.)) | join("\n"))
      + "\n"
    end;
  {
    items: [.[] | {name: .name, full_name: .full_name, description: .description, topics: .topics, homepage: .homepage, html_url: .html_url, tags: initial_tags(.topics), latest_release_tag: .latest_release_tag, latest_release_date: .latest_release_date}],
    iteration: 0,
    changed: true
  } | optimize_groups | map(.label = tag_label(.tags)) as $items
  | (
      $items
      | map(select(.label != null))
      | group_by(.label)
      | sort_by(.[0].label)
      | map(table_for_starred(.[0].label; .))
    ) as $group_tables
  | (
      $items
      | map(select(.label == null))
      | table_for_starred("Unmatched"; .)
    ) as $unmatched_table
  | ($group_tables + [$unmatched_table])
  | map(select(. != null and . != ""))
  | join("\n")
' "$SORTED_STARRED" > "$STARRED_TABLE"

STARRED_MD="starred.md"
if [ ! -f "$STARRED_MD" ]; then
  echo "# Starred Repositories" > "$STARRED_MD"
  echo "" >> "$STARRED_MD"
  echo "List of starred repositories." >> "$STARRED_MD"
  echo "" >> "$STARRED_MD"
  echo "$START" >> "$STARRED_MD"
  echo "$END" >> "$STARRED_MD"
fi

awk -v start="$START" -v end="$END" -v table_file="$STARRED_TABLE" '
FNR==NR{lines[NR]=$0;next}
$0==start{print;for(i=1;i<=length(lines);i++)print lines[i];skip=1;next}
$0==end{skip=0;print;next}
!skip{print}
' "$STARRED_TABLE" "$STARRED_MD" > "$STARRED_MD.tmp" && mv "$STARRED_MD.tmp" "$STARRED_MD"

# Keep volatile context out of the committed lifecycle snapshot.
python3 scripts/repo_state.py snapshot "$ALL" "$ALL_STARRED" repo_state.json --metadata repo_metadata.json
