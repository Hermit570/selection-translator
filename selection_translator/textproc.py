"""Pure text handling: undo visual line wraps, and split long text losslessly."""
import re

# Han, kana, bopomofo, CJK punctuation and full-width forms. Hangul is left out on
# purpose: Korean separates words with spaces, so its lines are joined like Latin.
_CJK = re.compile(
    "[\u2e80-\u2fdf\u3000-\u312f\u3190-\u31ff\u3400-\u4dbf\u4e00-\u9fff"
    "\uf900-\ufaff\ufe30-\ufe4f\uff01-\uff9f\uffe0-\uffe6"
    "\U00020000-\U0003ffff]"
)
_WIDE = re.compile("[\u1100-\u115f\uac00-\ud7a3]|" + _CJK.pattern)
_LIST_ITEM = re.compile(
    r"(?:[-*+\u2022\u2023\u2043\u25aa\u25ab\u25cf\u25cb\u25e6\u25a0\u25a1\u2013\u2014\uf0b7]\s+\S"
    r"|[\u2022\u25cf\u25cb\u25a0\u25a1\u25aa]\S"
    r"|\d{1,3}(?:\.\d{1,3})*[.)]\s+\S"
    r"|\d{1,3}[\u3001\uff0e\uff09]"
    r"|\d{1,3}\.(?=[\u3400-\u9fff])"
    r"|[(\uff08](?:\d{1,3}|[A-Za-z]|[ivxIVX]+|[\u4e00-\u5341]+)[)\uff09]"
    r"|[A-Za-z]\)\s+\S"
    r"|[\u4e00-\u5341]{1,3}\u3001"
    r"|[\u2460-\u2473])"
)
_LETTER_ITEM = re.compile(r"([A-Za-z])\.\s+\S")
_HYPHEN_END = re.compile(r"([^\W\d_]+)([-\u2010])$")
_WORD_START = re.compile(r"[^\W\d_]+")
_SENTENCE_END = re.compile(r"[.!?:;\u3002\uff01\uff1f\uff1a\uff1b\u2026][\"'\u201d\u2019\u300d\u300f)\uff09]*$")
# First halves that normally keep their hyphen ("well-\nknown" -> "well-known").
_KEEP_HYPHEN = {
    "all", "cross", "ex", "full", "half", "high", "long", "low", "real", "self",
    "short", "single", "so", "well",
}

NARROWEST_WRAP = 20  # columns; blocks narrower than this are not a wrapped column
FULL_LINE = 0.75     # a wrapped line fills at least this share of the block width


def _width(s):
    return sum(2 if _WIDE.match(c) else 1 for c in s)


def _first_word_width(s):
    if _CJK.match(s):
        return 2
    return _width(re.match(r"\S+", s).group())


def _letter_list(lines):
    """True when lines carry consecutive markers (a. b.), so 'J. Smith' is not a list."""
    seen = {m.group(1) for m in map(_LETTER_ITEM.match, lines) if m}
    return any(chr(ord(c) + 1) in seen for c in seen)


def _join(left, right, whole):
    """Join two halves of one wrapped line."""
    if left.endswith("\u00ad"):
        return left[:-1] + right
    m = _HYPHEN_END.search(left)
    if m:
        start = _WORD_START.match(right)
        if not start or not right[0].islower():
            return left + right  # COVID-/19, Anglo-/Saxon
        first, second = m.group(1), start.group()
        compound = left[: m.start()].endswith(("-", "\u2010")) or right[start.end():].startswith("-")
        known = re.search(rf"\b{re.escape(first)}-{re.escape(second)}\b", whole, re.I)
        if compound or known or first.lower() in _KEEP_HYPHEN:
            return left + right
        return left[:-1] + right
    if re.search(r"\w[-\u2010]$", left) and not right[0].isspace():
        return left + right  # 2024-/25
    if _CJK.match(left[-1]) and _CJK.match(right[0]):
        return left + right
    return left + " " + right


def _is_wrap(prev, nxt, width):
    """Did `prev` end only because the column was full?"""
    if prev.endswith("\u00ad"):
        return True
    m = _HYPHEN_END.search(prev)
    if m and nxt[0].islower():
        return True
    ended = bool(_SENTENCE_END.search(prev))
    if not ended and nxt[0].islower() and len(prev.split()) >= 3:
        return True
    if width < NARROWEST_WRAP:
        return False
    return _width(prev) + 1 + _first_word_width(nxt) >= FULL_LINE * width


def _reflow(raw_lines, whole):
    lines = [re.sub(r"[ \u00a0]+", " ", ln).strip(" \u3000") for ln in raw_lines]
    width = max(map(_width, lines))
    letters = _letter_list(lines)
    out = [lines[0]]
    prev = lines[0]
    for raw, line in zip(raw_lines[1:], lines[1:]):
        new_item = _LIST_ITEM.match(line) or (letters and _LETTER_ITEM.match(line))
        table = "\t" in line or "\t" in prev
        indented = raw.startswith("\u3000")
        if new_item or table or indented or not _is_wrap(prev, line, width):
            out.append(line)
        else:
            out[-1] = _join(out[-1], line, whole)
        prev = line
    return "\n".join(out)


def normalize(text):
    """Return text with visual wraps joined; paragraphs and list items stay apart."""
    text = text.replace("\0", "")
    text = re.sub("\r\n?|[\u2028\x0b\x0c\x85]", "\n", text).replace("\u2029", "\n\n")
    text = re.sub("\u00ad(?!\\s*\n)", "", text)
    text = re.sub("\u00ad[^\\S\n]+\n", "\u00ad\n", text)
    paragraphs = re.split(r"\n(?:[^\S\n]*\n)+", text)
    result = []
    for p in paragraphs:
        lines = [ln.rstrip() for ln in p.split("\n") if ln.strip()]
        if lines:
            result.append(_reflow(lines, text))
    return "\n\n".join(result).strip()


_BREAKS = (
    re.compile(r"\n\s*\n"),
    re.compile(r"\n"),
    re.compile(r"[\u3002\uff01\uff1f]|[.!?]\s+"),
    re.compile(r"[\uff0c\u3001\uff1b]|\s+"),
)


def split_text(text, limit, measure=len):
    """Split so that measure(chunk) <= limit and ''.join(chunks) == text."""
    chunks = []
    while measure(text) > limit:
        lo, hi = 1, len(text)  # longest prefix that fits, at least one character
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if measure(text[:mid]) <= limit:
                lo = mid
            else:
                hi = mid - 1
        cut = lo
        for pattern in _BREAKS:
            ends = [m.end() for m in pattern.finditer(text, 0, lo)]
            if ends and ends[-1] >= lo // 3:
                cut = ends[-1]
                break
        chunks.append(text[:cut])
        text = text[cut:]
    if text:
        chunks.append(text)
    return chunks


def translate_in_chunks(text, limit, translate_one, measure=len, progress=None):
    """Translate every chunk, keeping the whitespace that separated them."""
    chunks = split_text(text, limit, measure)
    out = []
    for i, chunk in enumerate(chunks, 1):
        if progress:
            progress(i, len(chunks))
        core = chunk.strip()
        if not core:
            out.append(chunk)
            continue
        start = chunk.index(core)
        out.append(chunk[:start] + translate_one(core).strip() + chunk[start + len(core):])
    return "".join(out)
