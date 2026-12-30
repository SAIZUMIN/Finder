from dataclasses import dataclass
from datetime import datetime, timedelta
import re


KIND_MAP: dict[str, list[str]] = {
    "picture": ["jpg", "jpeg", "png", "webp", "heic"],
    "photo": ["jpg", "jpeg", "png", "webp", "heic"],
    "image": ["jpg", "jpeg", "png", "webp", "heic"],
    "pdf": ["pdf"],
    "document": ["docx", "doc", "pdf"],
    "doc": ["docx", "doc"],
    "spreadsheet": ["xlsx", "xls", "csv"],
    "excel": ["xlsx", "xls", "csv"],
    "video": ["mp4", "mkv", "mov", "avi", "webm"],
    "audio": ["mp3", "wav", "m4a", "flac", "ogg"],
    "text": ["txt", "md"],
    "app": ["lnk", "exe", "url", "appref-ms"],
    "apps": ["lnk", "exe", "url", "appref-ms"],
    "docs": ["docx", "doc", "pdf"],
    "pdfs": ["pdf"],
}

EXPLICIT_EXTS = {"png", "jpg", "jpeg", "webp", "heic", "pdf", "docx", "doc", "xlsx", "csv", "txt", "mp4", "mp3"}
DATE_RE = re.compile(
    r"\b(?:from\s+|since\s+)?(yesterday|today|last\s+week|last\s+month|last\s+year|\d+\s+(?:day|days|week|weeks|month|months)\s+ago)\b",
    re.IGNORECASE,
)
_MONTHS = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
EXACT_DATE_RE = re.compile(
    rf"\b(?P<prefix>(?:since|from|on|last)\s+)?(?P<date>(?:(?:{_MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s*,?\s*\d{{4}})?|\d{{4}}-\d{{1,2}}-\d{{1,2}}))\b",
    re.IGNORECASE,
)
FOLDER_TAIL_RE = re.compile(r"\s+in\s+([A-Za-z0-9_ .-]+)$", re.IGNORECASE)
FOLDER_HEAD_RE = re.compile(r"^in\s+([A-Za-z0-9_.-]+)\b", re.IGNORECASE)
IMAGE_SEMANTIC_RE = re.compile(r"^(?:photo|picture|image)\s+of\s+(.+)$", re.IGNORECASE)
RECENT_RE = re.compile(r"^(?:last\s+open(?:ed)?|recent(?:ly\s+open(?:ed)?)?)(?:\s+(.*))?$", re.IGNORECASE)
FILLER_WORDS = {"find", "/find", "search", "show", "me", "files", "file"}


@dataclass
class Query:
    """Structured representation of a parsed search query."""

    name: str
    exts: list[str] | None = None
    since: datetime | None = None
    until: datetime | None = None
    folder: str | None = None
    mode: str = "name"


def kind_to_exts(word: str) -> list[str] | None:
    """Map a natural-language file kind word to extensions."""
    return KIND_MAP.get(word.lower().strip())


def extract_date_range(text: str) -> tuple[datetime | None, datetime | None, str]:
    """Extract relative or exact date phrases and return (since, until, cleaned_text)."""
    exact = EXACT_DATE_RE.search(text)
    if exact:
        import dateparser

        prefix = (exact.group("prefix") or "").strip().lower()
        phrase = exact.group("date")
        dt = dateparser.parse(phrase, settings={"PREFER_DATES_FROM": "past"})
        if dt is not None:
            start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
            until = None if prefix in ("since", "from") else start + timedelta(days=1)
            cleaned = f"{text[:exact.start()]} {text[exact.end():]}".strip()
            cleaned = re.sub(r"\s+", " ", cleaned)
            return start, until, cleaned

    match = DATE_RE.search(text)
    if not match:
        return None, None, text.strip()
    phrase = match.group(1)
    import dateparser

    dt = dateparser.parse(phrase, settings={"PREFER_DATES_FROM": "past"})
    until: datetime | None = None
    if dt is not None and phrase.lower() == "yesterday" and not match.group(0).lower().startswith(("from ", "since ")):
        dt = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        until = dt + timedelta(days=1)
    cleaned = f"{text[:match.start()]} {text[match.end():]}".strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return dt, until, cleaned


def extract_date(text: str) -> tuple[datetime | None, str]:
    """Extract a date phrase and return (since_datetime, cleaned_text)."""
    since, _, cleaned = extract_date_range(text)
    return since, cleaned


def parse(text: str) -> Query:
    """Parse natural-language search input into a Query contract."""
    raw = text.strip()
    if not raw:
        return Query(name="")

    if raw.lower().startswith("about "):
        return Query(name=raw[6:].strip(), mode="content")

    if raw.lower() in ("/stat", "/stats", "stat", "stats"):
        return Query(name="", mode="stat")

    rec_match = RECENT_RE.match(raw)
    if rec_match:
        tail = (rec_match.group(1) or "").strip()
        exts: list[str] = []
        kept_rec: list[str] = []
        for tok in tail.split():
            low = tok.strip(".,!?;:").lower()
            if low in FILLER_WORDS:
                continue
            if low in EXPLICIT_EXTS:
                exts.append(low)
            elif low in KIND_MAP:
                exts.extend(KIND_MAP[low])
            else:
                kept_rec.append(tok.strip(".,!?;:"))
        return Query(name=" ".join(kept_rec), exts=exts or None, mode="recent")

    since, until, rest = extract_date_range(raw)

    img_match = IMAGE_SEMANTIC_RE.match(rest)
    if img_match:
        return Query(
            name=img_match.group(1).strip(),
            exts=KIND_MAP["image"],
            since=since,
            until=until,
            mode="image",
        )

    folder: str | None = None
    f_match = FOLDER_TAIL_RE.search(rest) or FOLDER_HEAD_RE.search(rest)
    if f_match:
        folder = f_match.group(1).strip()
        rest = re.sub(r"\s+", " ", f"{rest[:f_match.start()]} {rest[f_match.end():]}").strip()

    explicit_exts: list[str] = []
    kind_exts: list[str] = []
    kept: list[str] = []
    for tok in rest.split():
        cleaned = tok.strip(".,!?;:")
        if not cleaned:
            continue
        low = cleaned.lower()
        if low in FILLER_WORDS:
            continue
        if low in EXPLICIT_EXTS:
            explicit_exts.append(low)
        elif low in KIND_MAP:
            kind_exts.extend(KIND_MAP[low])
        else:
            kept.append(cleaned)

    exts = explicit_exts or kind_exts or None
    return Query(name=" ".join(kept), exts=exts, since=since, until=until, folder=folder, mode="name")
