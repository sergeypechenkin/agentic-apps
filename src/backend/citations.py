"""Check the page of a citation against the cited PDF.

The index stores the page of every chunk (Document Layout skill), and the agent copies it into the
citation. The backend still opens the cited PDF to make sure the page exists and, when the quoted
sentence is found on a different page, corrects it; a page it cannot validate is dropped (fail closed).
"""

import io
import re

from pypdf import PdfReader

_MIN_OVERLAP = 0.8
_PREFER_OVERLAP = 0.5
_ANSWER_OVERLAP = 0.5
_STOP = frozenset("that this with from have must within your their there which would should about because other these those into than then them they were been what when where while also only each more most such".split())


def _norm(text: str) -> str:
    text = re.sub(r"<!--.*?-->", " ", text or "", flags=re.S)
    return re.sub(r"[^0-9a-z]+", " ", text.lower()).strip()


_CACHE: dict[tuple[str, str], tuple[str, ...]] = {}


def page_texts(path: str, etag: str, loader) -> tuple[str, ...]:
    key = (path, etag)
    if key not in _CACHE:
        if len(_CACHE) >= 64:
            _CACHE.pop(next(iter(_CACHE)))
        reader = PdfReader(io.BytesIO(loader()))
        _CACHE[key] = tuple(_norm(p.extract_text() or "") for p in reader.pages)
    return _CACHE[key]


def _overlap(words: list[str], text: str) -> float:
    have = set(text.split())
    return sum(w in have for w in words) / len(words)


def non_latin(text: str) -> bool:
    """True when most letters of the text are not Latin (for example a Russian answer)."""
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and sum(1 for ch in letters if ch.isascii()) / len(letters) < 0.5


def numbers_supported(pages: tuple[str, ...], page: int, answer: str) -> bool:
    """Language-independent check: some number of the answer (days, hours, amounts) appears on the page.
    An answer without any number cannot be checked this way and passes."""
    if not 1 <= page <= len(pages):
        return False
    nums = set(re.findall(r"\d+", answer))
    return not nums or bool(nums & set(re.findall(r"\d+", pages[page - 1])))


def answer_supported(pages: tuple[str, ...], page: int, answer: str) -> bool:
    """Fallback when the agent gave no usable quote: most content words of the answer must be on the cited page."""
    if not 1 <= page <= len(pages):
        return False
    words = [w for w in _norm(answer).split() if len(w) > 3 and w not in _STOP]
    if len(words) < 3:
        return False
    return _overlap(words, pages[page - 1]) >= _ANSWER_OVERLAP


def find_page(pages: tuple[str, ...], quote: str, prefer: int | None = None) -> int | None:
    """1-based page that contains the quote.

    The page the index reported (`prefer`) wins when the quote is on it (exact, or >= 50% of its words).
    Otherwise the quote must be found verbatim on another page, or match one with >= 80% of its words.
    """
    q = _norm(quote)
    if not q:
        return None
    words = q.split()
    if prefer and 1 <= prefer <= len(pages):
        text = pages[prefer - 1]
        if q in text or (len(words) >= 4 and _overlap(words, text) >= _PREFER_OVERLAP):
            return prefer
    for i, text in enumerate(pages, start=1):
        if q in text:
            return i
    if len(words) < 4:
        return None
    best, best_page = 0.0, None
    for i, text in enumerate(pages, start=1):
        score = _overlap(words, text)
        if score > best:
            best, best_page = score, i
    return best_page if best >= _MIN_OVERLAP else None
