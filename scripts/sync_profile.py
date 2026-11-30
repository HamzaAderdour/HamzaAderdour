"""Refresh the GitHub profile's featured projects from public metadata."""

import base64
import binascii
import html
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


OWNER = "HamzaAderdour"
API = "https://api.github.com"
START = "<!-- PORTFOLIO-PROJECTS:START -->"
END = "<!-- PORTFOLIO-PROJECTS:END -->"
README = Path(__file__).resolve().parents[1] / "README.md"
TEXT_FIELDS = ("title_en", "title_fr", "category", "domain")


def get_json(path):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "hamzaaderdour-profile-sync",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(f"{API}{path}", headers=headers), timeout=20) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        raise ValueError(f"GitHub request failed for {path}: {exc}") from exc


def featured_repositories():
    page = 1
    while True:
        query = urlencode({"per_page": 100, "page": page, "type": "owner", "sort": "full_name"})
        repos = get_json(f"/users/{OWNER}/repos?{query}")
        if not isinstance(repos, list):
            raise ValueError(f"Expected a repository list on page {page}")
        for repo in repos:
            if repo["private"] is False and "portfolio-featured" in repo["topics"]:
                yield repo
        if len(repos) < 100:
            return
        page += 1


def read_metadata(repo):
    name = repo["name"]
    query = urlencode({"ref": repo["default_branch"]})
    response = get_json(f"/repos/{OWNER}/{quote(name, safe='')}/contents/portfolio.json?{query}")
    try:
        if response["encoding"] != "base64":
            raise ValueError("expected base64 file content")
        data = json.loads(base64.b64decode("".join(response["content"].split()), validate=True))
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise ValueError(f"{name}: cannot decode portfolio.json: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{name}: portfolio.json must contain an object")
    for field in TEXT_FIELDS:
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise ValueError(f"{name}: {field} must be a non-empty string")
    order = data.get("featured_order")
    if type(order) is not int or order < 1:
        raise ValueError(f"{name}: featured_order must be a positive integer")
    metrics = data.get("metrics")
    if not isinstance(metrics, list) or any(not isinstance(item, str) or not item.strip() for item in metrics):
        raise ValueError(f"{name}: metrics must be an array of non-empty strings")
    return data


def cell(value):
    value = html.escape(" ".join(value.split()), quote=False)
    return re.sub(r"([\\|\[\]`*_~])", r"\\\1", value)


def render_projects():
    projects = {}
    for repo in featured_repositories():
        data = read_metadata(repo)
        order = data["featured_order"]
        if order in projects:
            other, _ = projects[order]
            raise ValueError(f"Duplicate featured_order {order}: {other} and {repo['name']}")
        projects[order] = (repo["name"], data)
    if not projects:
        raise ValueError("GitHub returned no public portfolio-featured repositories")
    rows = ["| Project | Category | Domain | Highlights |", "| --- | --- | --- | --- |"]
    for _, (name, data) in sorted(projects.items()):
        link = f"https://github.com/{OWNER}/{quote(name, safe='')}"
        title = cell(data["title_en"])
        category = cell(data["category"].capitalize())
        domain = cell(data["domain"])
        metrics = " · ".join(map(cell, data["metrics"]))
        rows.append(f"| [{title}]({link}) | {category} | {domain} | {metrics} |")
    return "\n".join(rows)


def sync(path=README):
    original = path.read_bytes().decode("utf-8")
    starts = list(re.finditer(rf"^{re.escape(START)}\r?$", original, re.M))
    ends = list(re.finditer(rf"^{re.escape(END)}\r?$", original, re.M))
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() >= ends[0].start():
        raise ValueError("README must contain one ordered pair of standalone portfolio markers")
    newline = "\r\n" if original[starts[0].start():starts[0].end()].endswith("\r") else "\n"
    table = render_projects().replace("\n", newline)
    start = starts[0].start() + len(START)
    updated = original[:start] + newline * 2 + table + newline * 2 + original[ends[0].start():]
    if updated == original:
        return False
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staging = Path(temporary.name)
        try:
            temporary.write(updated.encode("utf-8"))
            temporary.close()
            staging.chmod(path.stat().st_mode & 0o777)
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)
    return True


if __name__ == "__main__":
    try:
        changed = sync()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Profile sync failed: {exc}")
    print("Updated featured projects." if changed else "Featured projects already current.")
