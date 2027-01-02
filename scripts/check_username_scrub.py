"""How many edit summaries would still mention a username after `clean_comment`?

Counts, over every human edit summary in Postgres, summaries containing a token sequence
(1-4 words) equal to some editor's username (4+ characters), before and after cleaning with
the names of that page's editors. Prints the most common remaining matches so they can be
checked by hand (most are ordinary words that are also usernames). See D-045.

    python scripts/check_username_scrub.py
"""

from __future__ import annotations

import collections
import re

import psycopg

from wikipulse.ai.explain import clean_comment
from wikipulse.config import load_settings

TOKEN = re.compile(r"[\w~.'\-]+")


def main() -> None:
    conn = psycopg.connect(load_settings().database_url)
    rows = conn.execute("SELECT wiki, page_id, user_name, comment, is_bot FROM edits").fetchall()
    names = {u for _, _, u, _, _ in rows if u and len(u) >= 4}
    page_names: dict[tuple, list[str]] = collections.defaultdict(list)
    for wiki, page, user, _, _ in rows:
        if user:
            page_names[(wiki, page)].append(user)

    def hit(text: str) -> str | None:
        t = TOKEN.findall(text)
        for n in range(1, 5):
            for i in range(len(t) - n + 1):
                if (g := " ".join(t[i : i + n])) in names:
                    return g
        return None

    human = [(w, p, c) for w, p, _, c, bot in rows if c and not bot]
    before = after = 0
    left: collections.Counter = collections.Counter()
    for wiki, page, comment in human:
        before += bool(hit(comment))
        cleaned = clean_comment(comment, page_names[(wiki, page)])
        if h := hit(cleaned):
            after += 1
            left[(h, cleaned[:120])] += 1
    n = len(human) or 1
    print(f"human edit summaries: {len(human)}; with a username before cleaning: "
          f"{before} ({before / n:.2%}); after: {after} ({after / n:.2%})")  # fmt: skip
    for (h, text), count in left.most_common(12):
        print(f"{count:6d}  {h!r}  |  {text}")


if __name__ == "__main__":
    main()
