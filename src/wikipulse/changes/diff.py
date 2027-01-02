"""Turn a MediaWiki diff (Action API `compare`, table format) into structured changes,
then into a plain-English summary. Pure functions, standard library only.

Rows in the diff table:
  context    both sides unchanged         (class diff-context)
  removed    a deleted line, no partner   (diff-deletedline + diff-empty)
  added      an added line, no partner    (diff-empty + diff-addedline)
  changed    a line edited in place       (diff-deletedline + diff-addedline, with
                                           <del>/<ins class="diffchange"> inside)
  lineno     "Line 494:" separators       (diff-lineno)
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class Row:
    kind: str  # context | added | removed | changed
    old: str = ""
    new: str = ""


class _DiffParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[Row] = []
        self._cells: list[tuple[str, str]] = []
        self._cls: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._cells = []
        elif tag == "td":
            self._cls = dict(attrs).get("class", "") or ""
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "td" and self._cls is not None:
            self._cells.append((self._cls, "".join(self._buf)))
            self._cls = None
        elif tag == "tr":
            self._finish_row()

    def handle_data(self, data):
        if self._cls is not None:
            self._buf.append(data)

    def _finish_row(self):
        cls = [c for c, _ in self._cells]
        text = {(c.split() or [""])[0]: t for c, t in self._cells}  # class-less cells: ""
        dele = next((t for c, t in self._cells if "diff-deletedline" in c), None)
        add = next((t for c, t in self._cells if "diff-addedline" in c), None)
        if any("diff-lineno" in c for c in cls):
            return
        if dele is not None and add is not None:
            self.rows.append(Row("changed", dele, add))
        elif dele is not None:
            self.rows.append(Row("removed", old=dele))
        elif add is not None:
            self.rows.append(Row("added", new=add))
        elif "diff-context" in text:
            self.rows.append(Row("context", old=text["diff-context"], new=text["diff-context"]))


def parse_diff(body: str) -> list[Row]:
    p = _DiffParser()
    p.feed(body or "")
    return p.rows


# ----------------------------------------------------------------- wikitext -> text

_REF = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", re.IGNORECASE | re.DOTALL)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_FILE = re.compile(r"\[\[(?:File|Image|Category):[^\]]*\]\]", re.IGNORECASE)
_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]")
_EXTLINK = re.compile(r"\[https?://\S+\s*([^\]]*)\]")
_HEADING = re.compile(r"^\s*(={2,6})\s*(.*?)\s*\1\s*$")


def _strip_templates(s: str) -> str:
    out, depth, i = [], 0, 0
    while i < len(s):
        if s.startswith("{{", i):
            depth += 1
            i += 2
        elif s.startswith("}}", i) and depth:
            depth -= 1
            i += 2
        else:
            if depth == 0:
                out.append(s[i])
            i += 1
    return "".join(out)


def plain(wikitext: str) -> str:
    s = html.unescape(wikitext or "")
    s = _COMMENT.sub("", s)
    s = _REF.sub("", s)
    s = _strip_templates(s)
    s = _FILE.sub("", s)
    s = _LINK.sub(r"\1", s)
    s = _EXTLINK.sub(r"\1", s)
    s = _TAG.sub("", s)
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"^[*#:;]+\s*", "", s.strip())
    return re.sub(r"\s+", " ", s).strip()


def words(s: str) -> int:
    return len(re.findall(r"\w+", s))


_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def sentences(text: str) -> list[str]:
    return [x.strip() for x in _SENT.split(text) if len(x.strip()) > 1]


def heading(wikitext: str) -> str | None:
    m = _HEADING.match(html.unescape(wikitext or ""))
    return m.group(2).strip() if m else None


# ----------------------------------------------------------------------- summary


@dataclass
class ChangeSummary:
    summary: str
    words_added: int
    words_removed: int
    refs_added: int
    refs_removed: int
    links_added: int
    links_removed: int
    sections: list[str]
    key_changes: list[dict] = field(default_factory=list)


def _amount(n: int, noun: str) -> str:
    """'1 word', 'about 230 words' (exact under 10)."""
    return f"{'about ' if n >= 10 else ''}{n} {noun}{'' if n == 1 else 's'}"


def _count(pattern: str, s: str) -> int:
    return len(re.findall(pattern, s or "", re.IGNORECASE))


def summarize(
    rows: list[Row],
    *,
    edits: int,
    editors: int,
    period: str,
    comment_sections: list[str] | None = None,
    reverts: int = 0,
    max_key: int = 6,
) -> ChangeSummary:
    """Rule-based plain-English summary of a diff (Phase 9 adds an AI-written one)."""
    added_text = removed_text = ""
    refs_a = refs_r = links_a = links_r = 0
    sections: list[str] = list(dict.fromkeys(comment_sections or []))
    key: list[dict] = []
    current_section = None
    for r in rows:
        h = heading(r.new) or heading(r.old)
        if r.kind == "context":
            if h:
                current_section = h
            continue
        if h and h not in sections:
            sections.append(h)
        elif current_section and current_section not in sections:
            sections.append(current_section)
        old_p, new_p = plain(r.old), plain(r.new)
        refs_a += max(_count(r"<ref", r.new) - _count(r"<ref", r.old), 0)
        refs_r += max(_count(r"<ref", r.old) - _count(r"<ref", r.new), 0)
        links_a += max(_count(r"\[\[", r.new) - _count(r"\[\[", r.old), 0)
        links_r += max(_count(r"\[\[", r.old) - _count(r"\[\[", r.new), 0)
        if r.kind == "added":
            added_text += " " + new_p
            if new_p:
                key.append({"kind": "added", "text": new_p})
        elif r.kind == "removed":
            removed_text += " " + old_p
            if old_p:
                key.append({"kind": "removed", "text": old_p})
        else:  # changed in place: compare sentence by sentence
            olds, news = set(sentences(old_p)), set(sentences(new_p))
            gone = [s for s in sentences(old_p) if s not in news]
            came = [s for s in sentences(new_p) if s not in olds]
            removed_text += " " + " ".join(gone)
            added_text += " " + " ".join(came)
            if gone or came:
                key.append({"kind": "reworded", "before": " ".join(gone), "after": " ".join(came)})
    wa, wr = words(added_text), words(removed_text)
    key.sort(key=lambda k: -len(k.get("text", "") + k.get("after", "") + k.get("before", "")))

    def join(items: list[str]) -> str:
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

    # Group by verb: "added 6 words and 1 reference, and removed 40 words".
    added = [_amount(n, w) for n, w in ((wa, "word"), (refs_a, "reference")) if n]
    removed = [_amount(n, w) for n, w in ((wr, "word"), (refs_r, "reference")) if n]
    clauses = [f"{verb} {join(items)}" for verb, items in (("added", added), ("removed", removed))
               if items]  # fmt: skip
    net_change = any(r.kind != "context" for r in rows)
    if clauses:
        what = ", and ".join(clauses)
    elif net_change:
        what = "made formatting or markup changes only"
    else:  # e.g. an edit war that ended where it started
        what = "left the page exactly as it was: the edits cancelled each other out"
    who = (
        f"{edits} edit{'s' if edits != 1 else ''} by {editors} editor{'s' if editors != 1 else ''}"
    )
    where = ""
    if sections:
        quoted = [f"'{s}'" for s in sections[:3]]
        where = " in the " + (
            " and ".join(quoted)
            if len(quoted) <= 2
            else ", ".join(quoted[:-1]) + " and " + quoted[-1]
        )
        where += " section" + ("s" if len(sections) > 1 else "")
    if not net_change:
        where = ""  # no net change, so no sections to point at
    text = f"{who} {period} {what}{where}."
    if reverts:
        text += (
            f" {reverts} of the {edits} edits {'was a revert' if reverts == 1 else 'were reverts'}."
        )
    return ChangeSummary(
        text[0].upper() + text[1:],
        wa,
        wr,
        refs_a,
        refs_r,
        links_a,
        links_r,
        sections[:10],
        key[:max_key],
    )
