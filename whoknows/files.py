"""The text of a repo's files, for the person who knows each one best.

Commits say who changed a file and why; the file says what it actually does.
A source (sources.py) reads the files that the team's history touches, and
this module decides which of them count and turns each into plain text:

    text_of("docs/payments-api.md", raw)   # the text, or None if it isn't something to read

Only text is kept, and the text inside PDFs and Word files (.docx). PDFs need
pypdf (requirements-api.txt); without it they're skipped. Anything that looks
like a key or a credentials file is never read at all (policy.always_private),
nor are pictures, archives, fonts or lockfiles. Big files are cut, and a repo gives at most MAX_FILES files and
MAX_TOTAL bytes, newest history first, so one huge repo can't take over a
team's agents.
"""

from __future__ import annotations

import io
import re
import zipfile

from .policy import always_private

MAX_FILES = 200          # files read from one repo
MAX_BYTES = 200_000      # a text file bigger than this is skipped (minified, generated, data dumps)
MAX_TEXT = 60_000        # characters kept from one file
MAX_TOTAL = 4_000_000    # characters kept from one repo
MAX_DOC = 10_000_000     # a PDF or Word file bigger than this is skipped
MAX_PAGES = 100          # pages read from one PDF
DOCS = (".pdf", ".docx")  # read for the text inside them

# Not worth reading, whatever their history: pictures, media, archives, fonts, builds, lockfiles, data dumps.
NOT_TEXT = re.compile(r"(?i)\.(png|jpe?g|gif|bmp|ico|webp|svg|avif|heic|tiff?|mp[34]|mov|webm|wav|ogg|zip|gz|tgz|bz2|xz|"
                      r"7z|rar|jar|war|whl|exe|dll|so|dylib|bin|o|a|class|pyc|woff2?|ttf|otf|eot|psd|sketch|fig|"
                      r"doc|xlsx?|pptx?|sqlite3?|db|parquet|min\.js|min\.css|map|lock)$"
                      r"|(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|cargo\.lock|go\.sum)$")


def wanted(path: str, size: int | None = None) -> bool:
    """Whether a file is worth reading for its text: not private, not binary by its name, not too big."""
    if always_private(path) or NOT_TEXT.search(path):
        return False
    return size is None or size <= (MAX_DOC if path.lower().endswith(DOCS) else MAX_BYTES)


def text_of(path: str, raw: bytes) -> str | None:
    """A file's text, cut to MAX_TEXT characters, or None when it isn't text."""
    if not wanted(path, len(raw)):
        return None
    if path.lower().endswith(DOCS):
        try:
            text = _pdf(raw) if path.lower().endswith(".pdf") else _docx(raw)
        except Exception:
            return None  # broken, encrypted, or not what its name says: it just isn't read
        text = re.sub(r"[ \t]+\n", "\n", re.sub(r"\n{3,}", "\n\n", text or "")).strip()
        return text[:MAX_TEXT] if text else None
    if b"\x00" in raw[:8192]:
        return None  # binary, whatever its name says
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    text = text.replace("\r\n", "\n")
    return text[:MAX_TEXT] if text.strip() else None


def pick(paths: list[str]) -> list[str]:
    """The files to read from a repo, in the order given (newest history first), within MAX_FILES."""
    return [p for p in paths if wanted(p)][:MAX_FILES]


def _pdf(raw: bytes) -> str:
    """The text of a PDF's first MAX_PAGES pages, a blank line between pages. Scans with no text give nothing."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        return ""
    return "\n\n".join((page.extract_text() or "") for page in reader.pages[:MAX_PAGES])


def _docx(raw: bytes) -> str:
    """The text of a Word file's paragraphs, from its document.xml, one paragraph a line."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > MAX_DOC * 5:
            return ""  # unpacks to far more than any real document
        xml = z.read(info).decode("utf-8", "replace")
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        p = re.sub(r"<w:tab/>", "\t", p)
        p = re.sub(r"<w:br/>", "\n", p)
        paras.append("".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", p)))
    text = "\n".join(paras)
    for entity, char in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        text = text.replace(entity, char)
    return text
