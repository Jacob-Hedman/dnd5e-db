"""Wikidot page HTML -> Markdown (stdlib only), plus small helpers used by the parsers.

Only the page body (<div id="page-content"> ... ads) is converted. Links become plain text,
except links to other wiki entries, which are kept as their text only (the site re-links names
from its own index). Tables become pipe tables; colspan cells are padded so rows line up.
"""
import html
import re
from html.parser import HTMLParser

BODY_START = '<div id="page-content">'
BODY_END_MARKERS = ('<div id="wad-dnd5e-floating-video"', '<div class="page-tags">', '<div id="page-info"')


def page_body(raw: str) -> str:
    i = raw.find(BODY_START)
    if i < 0:
        return ""
    j = min((raw.find(m, i) for m in BODY_END_MARKERS if raw.find(m, i) > 0), default=len(raw))
    return raw[i + len(BODY_START):j]


def page_title(raw: str) -> str:
    m = re.search(r'<div class="page-title page-header"><span>(.*?)</span>', raw, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def page_tags(raw: str) -> list[str]:
    m = re.search(r'<div class="page-tags">(.*?)</div>', raw, re.S)
    return re.findall(r">([^<]+)</a>", m.group(1)) if m else []


class _MD(HTMLParser):
    BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "blockquote", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.buf: list[str] = []
        self.list_stack: list[str] = []
        self.table: list[list[tuple[str, int]]] | None = None
        self.cell: list[str] | None = None
        self.cell_span = 1
        self.heading = 0
        self.skip = 0  # inside script/style/table of contents/hover tooltip
        self.spans: list[str] = []  # per open <span>: "hover" | "tip" | ""
        self.divs: list[bool] = []  # per open <div>: True if it is skipped

    # -- text plumbing
    def _flush(self):
        text = "".join(self.buf).replace("  \n", "\x00")
        text = re.sub(r"[ \t]+", " ", text).strip().replace("\x00", "  \n")
        text = re.sub(r"\s*\n\s*", "  \n", text) if "\n" in text else text
        self.buf = []
        if not text:
            return
        if self.heading:
            text = "#" * self.heading + " " + text
        self.out.append(text)

    def _emit(self, s: str):
        if self.cell is not None:
            self.cell.append(s)
        else:
            self.buf.append(s)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
            return
        if tag == "div":
            skipped = a.get("id") == "toc" or "collapsible-block-folded" in (a.get("class") or "")
            self.divs.append(skipped)
            if skipped:
                self.skip += 1
                return
        if tag == "span":
            kind = "tip" if self.spans and self.spans[-1] == "hover" else ("hover" if "hover" in (a.get("class") or "").split() else "")
            self.spans.append(kind)
            if kind == "tip":
                self.skip += 1
            return
        if self.skip:
            return
        if tag == "table":
            self._flush()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.table.append([])
        elif tag in ("td", "th") and self.table is not None:
            self.cell = []
            try:
                self.cell_span = max(1, int(a.get("colspan", "1")))
            except ValueError:
                self.cell_span = 1
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            self.heading = int(tag[1])
        elif tag in ("ul", "ol"):
            self._flush()
            self.list_stack.append(tag)
        elif tag == "li":
            self._flush()
            depth = max(0, len(self.list_stack) - 1)
            self.buf.append("    " * depth + ("1. " if self.list_stack and self.list_stack[-1] == "ol" else "- "))
        elif tag in ("strong", "b"):
            self._emit("**")
        elif tag in ("em", "i"):
            self._emit("*")
        elif tag == "br":
            self._emit(" " if self.cell is not None else "  \n")
        elif tag in self.BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if tag == "div" and self.divs:
            if self.divs.pop():
                self.skip = max(0, self.skip - 1)
                return
        if tag == "span":
            if self.spans and self.spans.pop() == "tip":
                self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in ("td", "th") and self.table is not None and self.cell is not None:
            txt = re.sub(r"\s+", " ", "".join(self.cell)).strip().replace("|", "/")
            if self.table:
                self.table[-1].append((txt, self.cell_span))
            self.cell = None
        elif tag == "table" and self.table is not None:
            self.out.append(_pipe_table(self.table))
            self.table = None
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush()
            self.heading = 0
        elif tag in ("ul", "ol"):
            self._flush()
            if self.list_stack:
                self.list_stack.pop()
        elif tag == "li":
            self._flush()
        elif tag in ("strong", "b"):
            self._emit("**")
        elif tag in ("em", "i"):
            self._emit("*")
        elif tag in self.BLOCK:
            self._flush()

    def handle_data(self, data):
        if not self.skip:
            self._emit(data)

    def result(self) -> str:
        self._flush()
        md = "\n\n".join(self.out)
        md = re.sub(r"\*\*[ \t]*\*\*", "", md)
        md = re.sub(r"(?<!\*)\*[ \t]+\*(?!\*)", " ", md)
        md = re.sub(r"\*\*\*([ \t]*)\*\*\*", r"\1", md)
        return md.strip()


def _pipe_table(rows: list[list[tuple[str, int]]]) -> str:
    flat = []
    for r in rows:
        cells = []
        for txt, span in r:
            cells.append(txt)
            cells += [""] * (span - 1)
        if cells:
            flat.append(cells)
    if not flat:
        return ""
    width = max(len(r) for r in flat)
    flat = [r + [""] * (width - len(r)) for r in flat]
    # A first row that is one title cell spanning the table becomes a caption line.
    caption = ""
    if len(flat) > 1 and sum(1 for c in flat[0] if c) == 1 and len(rows[0]) == 1:
        caption = f"**{flat[0][0]}**\n\n"
        flat = flat[1:]
    head, body = flat[0], flat[1:]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return caption + "\n".join(lines)


def to_markdown(body_html: str) -> str:
    p = _MD()
    p.feed(body_html)
    p.close()
    return p.result()


SOURCE_RE = re.compile(r"^(?:Sources?|Souce):\s*(.+)$", re.M)


# One spelling per book (the wiki writes several).
SOURCE_CANON = {
    "eberron - rising from the last war": "Eberron: Rising from the Last War",
    "mythic odyssey of theros": "Mythic Odysseys of Theros",
    "elemental evil player's guide": "Elemental Evil Player's Companion",
    "spelljamer: adventures in space - astral adventurer's guide": "Spelljammer: Adventures in Space - Astral Adventurer's Guide",
    "astral adventurer's guide": "Spelljammer: Adventures in Space - Astral Adventurer's Guide",
    "spelljammer: adventures in space": "Spelljammer: Adventures in Space - Astral Adventurer's Guide",
    "acquisitions inc": "Acquisitions Incorporated",
    "adventures with muk: dankwood": "Adventures with Muk, Extra Life 2019",
    "bigby presents - glory of the giants": "Bigby Presents: Glory of the Giants",
    "planescape - adventures in the multiverse": "Planescape: Adventures in the Multiverse",
    "dungeon masters guide": "Dungeon Master's Guide",
    "baldur's gate - descent into avernus": "Baldur's Gate: Descent into Avernus",
    "xanathars guide to everything": "Xanathar's Guide to Everything",
    "lost mine of phandelver and phandelver and below = the shattered obelisk": "Phandelver and Below: The Shattered Obelisk",
    "lost mine of phandelver and phandelver and below: the shattered obelisk": "Phandelver and Below: The Shattered Obelisk",
}


def canon_source(name: str) -> str:
    name = re.sub(r"\s+", " ", name.strip().rstrip("."))
    name = SOURCE_CANON.get(name.lower().replace("’", "'"), name)
    if ":" not in name:
        name = name.replace(" - ", ": ", 1)  # "Waterdeep - Dragon Heist" -> "Waterdeep: Dragon Heist"
    return re.sub(r"(?<=\s)The(?=\s)", "the", name) if name.lower().startswith("the wild beyond") else name


def split_sources(text: str) -> list[str]:
    """'A, B' or 'A/B' -> ['A', 'B'], keeping 'Adventures with Muk, Extra Life 2019' and UA titles whole."""
    if EXCLUDED_SOURCE_RE.search(text):
        return [text.strip().rstrip(".")]
    parts = [p.strip() for p in re.split(r",\s+(?!Extra Life)|/", text) if p.strip()]
    return [canon_source(p) for p in parts]


def sources_of(md: str) -> list[str]:
    out: list[str] = []
    for s in SOURCE_RE.findall(md):
        for b in split_sources(s):
            if b not in out:
                out.append(b)
    return out


def strip_sources(md: str) -> str:
    return SOURCE_RE.sub("", md).strip()


# Not ingested (decided 2026-12-09: no UA, no homebrew from the wiki): UA, homebrew, Plane Shift
# (unofficial PDFs), and community / DMs Guild material (ThinkDM, Keith Baker's Eberron books...).
EXCLUDED_SOURCE_RE = re.compile(r"unearthed arcana|\bUA\b|homebrew|plane shift|playtest|one grung above|thinkdm|dms ?guild|"
                                r"exploring eb+er+on|chronicles of eb+er+on|critical role", re.I)
# Published by someone other than Wizards of the Coast: kept, tagged content_type = 'third-party'.
THIRD_PARTY_RE = re.compile(r"tal'?dorei", re.I)


def excluded_source(sources: list[str]) -> bool:
    """True if every listed source is UA / homebrew / unofficial (decided 2026-12-09: not ingested)."""
    return bool(sources) and all(EXCLUDED_SOURCE_RE.search(s) for s in sources)


ORDINAL_RE = re.compile(r"(\d+)(?:st|nd|rd|th)")


def ordinal(s: str) -> int | None:
    m = ORDINAL_RE.search(s or "")
    return int(m.group(1)) if m else None
