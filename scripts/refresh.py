"""Update only the public profile's marked highlights and new personal projects."""
import argparse
import json
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

USER = "Patel230"
PROFILE = f"{USER}/{USER}"
IST = timezone(timedelta(hours=5, minutes=30))
START, END = "<!-- recent-work:start -->", "<!-- recent-work:end -->"
NAME = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
NOISE = re.compile(
    r"(?i)^(?:chore|ci|build|style|test|deps|merge|revert|bump|wip|sync|format|release v?\d)\b"
    r"|dependabot|renovate\[bot\]|lockfile|\[skip ci\]|^update readme"
)
SECTIONS = {
    "Games and experiments": r"\bgames?\b|godot|three\.js|unity",
    "Education and careers": r"educat|learning resource|quiz|student|exam|career|job application|tutorial",
    "Developer tools": r"\bcli\b|coding|terminal|developer|\bapi\b|git |compiler|sdk|debug|agent",
    "Work and collaboration": r"workspace|productivity|collaborat|workflow|writing|research|publishing",
}


def api(path, **params):
    url = "https://api.github.com/" + path + "?" + urlencode(params)
    headers = {"User-Agent": "Patel230-profile", "Accept": "application/vnd.github+json"}
    if os.getenv("GH_TOKEN") and path.startswith("search/"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=25) as res:
                return json.load(res)
        except (URLError, TimeoutError) as exc:
            if attempt == 2 or (isinstance(exc, HTTPError) and exc.code not in (429, 500, 502, 503, 504)):
                raise
            time.sleep(3 * (attempt + 1))


def search(kind, query, sort):
    # A busy repository should not hide other contributions on the next page.
    for page in range(1, 4):
        data = api("search/" + kind, q=query, sort=sort, order="desc", per_page=100, page=page)
        if data.get("incomplete_results"):
            raise RuntimeError("Incomplete GitHub search. Keeping the previous profile.")
        yield from data["items"]
        if page * 100 >= data["total_count"]:
            break


def safe_repo(repo):
    return bool(NAME.fullmatch(repo) and repo.lower() != PROFILE.lower()
                and repo.split("/")[1].lower() not in (".github", ".", "..", "homebrew-tap"))


def clean(text):
    # Treat public titles as untrusted text. No markup, mentions or raw links.
    text = " ".join((text or "").strip().split("\n", 1)[0].split())
    if not text or NOISE.search(text) or re.search(r"(?i)https?://|www\.|@|[<>]|[a-z0-9_/-]{38,}", text):
        return ""
    text = re.sub(r"(?i)^(?:feat|fix|perf|docs|refactor|feature|improvement)(?:\([^)]*\))?!?:\s*", "", text)
    text = re.sub(r"^(?:\[[^\]]{1,32}\]\s*|[A-Z]+-\d+[: ]+)+", "", text)
    text = re.sub(r"\s*\(#\d+\)$", "", text)
    text = re.sub(r"\s+[—–]\s+", " · ", text)
    if len(text) > 99:
        text = re.split(r"[.·] |[!?] ", text, maxsplit=1)[0]
    text = "".join(c for c in text if unicodedata.category(c)[0] not in "CZ" or c == " ")
    text = re.sub(r"[^\w ·.,?!'’/+()&:-]", "", text).strip(" .:-")
    if len(text) < 8 or NOISE.search(text):
        return ""
    if len(text) > 99:
        text = text[:97].rsplit(" ", 1)[0].rstrip(" ,:-") + "…"
    return text[0].upper() + text[1:]


def collect(since):
    # Use explicit public filters even though the workflow token is repo-scoped.
    items, launches = [], {}
    def add(rank, repo, date, suffix, label):
        if safe_repo(repo) and date and date >= since and label:
            items.append((rank, date, repo, suffix, label))

    for r in search("repositories", f"user:{USER} is:public fork:false created:>={since}", "updated"):
        name = r["full_name"]
        if (not safe_repo(name) or r.get("private", True) or r.get("fork") or r.get("archived")
                or not r.get("size") or r["owner"]["login"].lower() != USER.lower()):
            continue
        label = clean(r.get("description"))
        add(5, name, r["created_at"], "", "New project" + (" · " + label if label else ""))
        if label:
            launches[name] = (label, " ".join(r.get("topics") or []))

    for event in api(f"users/{USER}/events/public", per_page=100):
        if event.get("type") != "ReleaseEvent" or not event.get("public"):
            continue
        release = event.get("payload", {}).get("release") or {}
        tag = release.get("tag_name", "")
        if (release.get("author", {}).get("login") == USER and not release.get("draft")
                and not release.get("prerelease") and re.fullmatch(r"[\w.-]{1,36}", tag)):
            add(4, event["repo"]["name"], release.get("published_at"),
                "/releases/tag/" + tag, "Released " + tag)

    scope = f"author:{USER} is:public -repo:{PROFILE}"
    for pr in search("issues", f"is:pr is:merged {scope} merged:>={since}", "updated"):
        if (pr.get("user") or {}).get("login") != USER:
            continue
        repo = pr["repository_url"].split("/repos/")[-1]
        date = pr.get("pull_request", {}).get("merged_at")
        rank = 3 if re.match(r"(?i)^(feat|perf|add|introduce)", pr["title"]) else 2
        add(rank, repo, date, f"/pull/{int(pr['number'])}", clean(pr["title"]))

    for c in search("commits", f"{scope} author-date:>={since}", "author-date"):
        r = c["repository"]
        if (r.get("private", True) or r.get("fork") or (c.get("author") or {}).get("login") != USER
                or not re.fullmatch(r"[a-f0-9]{40}", c["sha"]) or len(c.get("parents", [])) > 1):
            continue
        add(1, r["full_name"], c["commit"]["author"]["date"],
            "/commit/" + c["sha"], clean(c["commit"]["message"]))
    return items, launches


def render(readme, items, launches, now):
    if readme.count(START) != 1 or readme.count(END) != 1 or readme.index(START) >= readme.index(END):
        raise ValueError("Expected one intact recent-work block")
    before, rest = readme.split(START)
    prior, after = rest.split(END)
    seen, highlights = set(), []
    for _, date, repo, suffix, label in sorted(items, reverse=True):
        if repo.lower() in seen:
            continue
        seen.add(repo.lower())
        link = "https://github.com/" + repo + suffix
        highlights.append((link, f"- [{repo}]({link}) — {label}"))
        if len(highlights) == 3:
            break
    if highlights and any(f"]({link})" not in prior for link, _ in highlights):
        lines = "\n".join(line for _, line in highlights)
        prior = f"\n### Recent work · {now:%B} {now.day}, {now.year}\n\n{lines}\n"

    for repo, (label, topics) in sorted(launches.items()):
        link = "https://github.com/" + repo
        if re.search(re.escape(link) + r'(?=["/\s)#?]|$)', before + after, re.I):
            continue
        for section, pattern in SECTIONS.items():
            if not re.search(pattern, label + " " + topics, re.I):
                continue
            heading = "### " + section + "\n"
            if after.count(heading) == 1:
                intro, body = after.split(heading)
                boundary = re.search(r"\n(?:### |---\n)", body)
                if boundary:
                    pos = boundary.start()
                    after = (intro + heading + body[:pos] +
                             f"\n[{repo.split('/')[1]}]({link}) — {label}\n" + body[pos:])
            break
    return before + START + prior + END + after


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    now = datetime.now(IST)
    # Cover delayed starts by measuring from the previous Sunday at 19:00 IST.
    sunday = (now - timedelta(days=(now.weekday() + 1) % 7)).replace(
        hour=19, minute=0, second=0, microsecond=0)
    since = min(now, sunday) - timedelta(days=7)
    items, launches = collect(since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    path = Path("README.md")
    original = path.read_bytes().decode("utf-8")
    result = render(original, items, launches, now)
    if result == original:
        status = "No new highlights or project links."
    elif args.preview:
        status = "Preview only. No files changed."
    else:
        path.write_bytes(result.encode("utf-8"))
        status = "Prepared README.md for commit."
    print(status, len(items), "eligible public contributions.")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(status, result.split(START)[1].split(END)[0], sep="\n", file=summary)


if __name__ == "__main__":
    main()
