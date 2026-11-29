"""Fetch GitHub profile data and render the README's analytics SVGs."""

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen

OUTPUT = Path(__file__).resolve().parents[1] / "assets" / "analytics"
CARD = "#161B22"
BORDER = "#30363D"
TEXT = "#E6EDF3"
MUTED = "#ADB9C7"
PURPLE = "#A78BFA"
BLUE = "#58A6FF"
GREENS = ("#21262D", "#0E4429", "#006D32", "#26A641", "#39D353")

USER_QUERY = """
query($login: String!, $start: DateTime!, $year: DateTime!, $end: DateTime!) {
  user(login: $login) {
    pullRequests { totalCount }
    year: contributionsCollection(from: $year, to: $end) { totalCommitContributions }
    activity: contributionsCollection(from: $start, to: $end) {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount contributionLevel } }
      }
    }
  }
}
"""

REPO_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    repositories(first: 20, after: $cursor, ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount
        forkCount
        isFork
        languages(first: 100) {
          pageInfo { hasNextPage }
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def graphql(query, **variables):
    request = Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Content-Type": "application/json",
            "User-Agent": "profile-readme-analytics",
        },
    )
    with urlopen(request, timeout=45) as response:
        result = json.load(response)
    if result.get("errors"):
        raise RuntimeError("; ".join(error["message"] for error in result["errors"]))
    return result["data"]["user"]


def collect(login, today):
    def midnight(day):
        return f"{day.isoformat()}T00:00:00Z"

    user = graphql(
        USER_QUERY,
        login=login,
        start=midnight(today - timedelta(days=364)),
        year=midnight(today.replace(month=1, day=1)),
        end=f"{today.isoformat()}T23:59:59Z",
    )
    calendar = user["activity"]["contributionCalendar"]
    totals = {
        "Stars": 0,
        "Forks": 0,
        "Commits": user["year"]["totalCommitContributions"],
        "Pull requests": user["pullRequests"]["totalCount"],
        "Contributions": calendar["totalContributions"],
    }
    languages = Counter()
    colors = {}
    cursor = None
    while True:
        page = graphql(REPO_QUERY, login=login, cursor=cursor)["repositories"]
        totals["Repositories"] = page["totalCount"]
        for repo in page["nodes"]:
            totals["Stars"] += repo["stargazerCount"]
            totals["Forks"] += repo["forkCount"]
            if repo["isFork"]:
                continue
            if repo["languages"]["pageInfo"]["hasNextPage"]:
                raise RuntimeError("A repository exceeded the language query limit")
            for edge in repo["languages"]["edges"]:
                name, color = edge["node"]["name"], edge["node"]["color"]
                languages[name] += edge["size"]
                colors[name] = color if color and re.fullmatch(r"#[0-9a-fA-F]{6}", color) else PURPLE
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]

    top = languages.most_common(5)
    remaining = languages.total() - sum(size for _, size in top)
    breakdown = [(name, size, colors[name]) for name, size in top]
    if remaining:
        breakdown.append(("Other", remaining, MUTED))
    return totals, breakdown, calendar["weeks"]


def rect(x, y, width, height, fill, radius=0, stroke="none"):
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" fill="{fill}" stroke="{stroke}"/>'


def text(x, y, value, size=13, fill=TEXT, anchor="start", weight=400):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
        f'font-weight="{weight}">{escape(str(value))}</text>'
    )


def svg(width, height, title, elements, description=""):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title, quote=True)}">\n'
        f'<title>{escape(title)}</title><desc>{escape(description)}</desc>\n'
        '<g font-family="-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif">\n'
        + "\n".join(elements) + "\n</g>\n</svg>\n"
    )


def stats_card(totals, year):
    values = [("Stars", "Stars"), ("Repositories", "Repos"), ("Commits", f"Commits ({year})"),
              ("Pull requests", "Pull requests")]
    elements = [rect(0.5, 0.5, 419, 111, CARD, 12, BORDER)]
    descriptions = []
    for index, (key, label) in enumerate(values):
        x = 52 + index * 105
        value = f"{totals[key]:,}" if totals else "—"
        descriptions.append(f"{label} {value}")
        if index:
            elements.append(rect(x - 52, 34, 1, 44, BORDER))
        elements += [text(x, 52, value, 24, TEXT, "middle", 700),
                     text(x, 75, label, 12, MUTED, "middle")]
    return svg(420, 112, "GitHub statistics", elements, ", ".join(descriptions))


def languages_card(languages):
    elements = [rect(0.5, 0.5, 419, 111, CARD, 12, BORDER),
                text(18, 27, "Most Used Languages", 17, TEXT, weight=700),
                rect(18, 38, 384, 11, BORDER, 5.5)]
    if not languages:
        message = "No language data" if languages == [] else "Awaiting first GitHub Actions refresh"
        return svg(420, 112, "Most used languages", elements + [text(18, 77, message, 13, MUTED)], message)
    elements += ['<defs><clipPath id="bar">' + rect(18, 38, 384, 11, TEXT, 5.5) + '</clipPath></defs>',
                 '<g clip-path="url(#bar)">']
    total = sum(size for _, size, _ in languages)
    offset = 0
    labels = []
    for name, size, color in languages:
        width = 384 * size / total
        elements.append(rect(round(18 + offset, 4), 38, round(width, 4), 11, color))
        offset += width
        labels.append((name, f"{100 * size / total:.1f}%", color))
    elements.append("</g>")
    for index, (name, percent, color) in enumerate(labels):
        x, y = 18 + (index % 3) * 130, 73 + (index // 3) * 22
        label = name if len(name) <= 13 else name[:12] + "…"
        elements += [rect(x, y - 9, 9, 9, color, 4.5), text(x + 15, y, f"{label} {percent}", 11)]
    return svg(420, 112, "Most used languages", elements,
               ", ".join(f"{name} {percent}" for name, percent, _ in labels))


def contribution_graph(weeks, totals, mobile=False):
    width, height = (360, 292) if mobile else (860, 151)
    elements = [rect(0, 0, width, height, "#0D1117", 12)]
    if mobile:
        elements.append(rect(16, 253, 328, 1, BORDER))
    else:
        elements.append(rect(683, 21, 1, 108, BORDER))
    levels = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2,
              "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
    if weeks is None:
        elements.append(text(20, 78, "Awaiting first GitHub Actions refresh", 14, MUTED))
    else:
        previous_month = None
        previous_label = -4
        for index, week in enumerate(weeks):
            row, column = divmod(index, 27) if mobile else (0, index)
            if column == 0:
                previous_month = None
                previous_label = index - 4
            x = 16 + column * 12.2
            top = row * 123
            for entry in week["contributionDays"]:
                day = date.fromisoformat(entry["date"])
                if day.month != previous_month:
                    if index - previous_label >= 3 and (column != 0 or day.day <= 24):
                        elements.append(text(x, top + 23, day.strftime("%b"), 10, MUTED))
                        previous_label = index
                    previous_month = day.month
                y = top + 33 + ((day.weekday() + 1) % 7) * (13 if mobile else 15)
                fill = GREENS[levels[entry["contributionLevel"]]]
                elements.append(rect(round(x, 2), y, 9.5, 11, fill, 2.5))
    for index, (key, color) in enumerate(zip(("Contributions", "Stars", "Forks"), (GREENS[-1], PURPLE, BLUE))):
        x, y = (16 + index * 114, 276) if mobile else (699, 47 + index * 37)
        value = f"{totals[key]:,}" if totals else "—"
        elements.append(rect(x, y - 8, 7, 7, color, 3.5))
        if mobile:
            elements.append(text(x + 12, y, f"{value} {key}", 10, TEXT, weight=600))
        else:
            elements += [text(x + 55, y, value, 15, TEXT, "end", 700),
                         text(x + 63, y, key, 12, MUTED)]
    summary = ", ".join(f"{totals[key]:,} {key.lower()}" for key in ("Contributions", "Stars", "Forks")) if totals else ""
    return svg(width, height, "GitHub contribution calendar for the past year", elements, summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("login")
    parser.add_argument("--placeholder", action="store_true")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    today = datetime.now(timezone.utc).date()
    totals, languages, weeks = (None, None, None) if args.placeholder else collect(args.login, today)
    cards = {
        "stats.svg": stats_card(totals, today.year),
        "languages.svg": languages_card(languages),
        "contributions.svg": contribution_graph(weeks, totals),
        "contributions-mobile.svg": contribution_graph(weeks, totals, mobile=True),
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, content in cards.items():
        (args.output / name).write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
