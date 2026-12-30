from datetime import datetime

from finder.parser import Query, extract_date, kind_to_exts, parse


def test_kind_words_picture_and_pdf() -> None:
    assert kind_to_exts("picture") == ["jpg", "jpeg", "png", "webp", "heic"]
    assert kind_to_exts("pdf") == ["pdf"]


def test_parse_find_system_pdf_last_week() -> None:
    q = parse("find system pdf from last week")
    assert isinstance(q, Query)
    assert q.name == "system"
    assert q.exts == ["pdf"]
    assert isinstance(q.since, datetime)
    assert q.mode == "name"


def test_parse_photo_jodell_png() -> None:
    q = parse("photo jodell png")
    assert q.name == "jodell"
    assert q.exts == ["png"]
    assert q.mode == "name"


def test_parse_document_yesterday() -> None:
    q = parse("document report yesterday")
    assert q.name == "report"
    assert q.exts == ["docx", "doc", "pdf"]
    assert isinstance(q.since, datetime)


def test_parse_spreadsheet_and_video() -> None:
    q1 = parse("spreadsheet budget")
    assert q1.name == "budget"
    assert q1.exts == ["xlsx", "xls", "csv"]

    q2 = parse("video holiday")
    assert q2.name == "holiday"
    assert q2.exts == ["mp4", "mkv", "mov", "avi", "webm"]


def test_parse_audio_last_month() -> None:
    q = parse("audio meeting from last month")
    assert q.name == "meeting"
    assert q.exts == ["mp3", "wav", "m4a", "flac", "ogg"]
    assert isinstance(q.since, datetime)


def test_parse_folder_filter() -> None:
    q = parse("in downloads invoice pdf")
    assert q.folder == "downloads"
    assert q.name == "invoice"
    assert q.exts == ["pdf"]


def test_parse_content_mode() -> None:
    q = parse("about accreditation")
    assert q.mode == "content"
    assert q.name == "accreditation"


def test_parse_image_semantic_mode() -> None:
    q = parse("photo of a beach")
    assert q.mode == "image"
    assert q.name == "a beach"
    assert q.exts == ["jpg", "jpeg", "png", "webp", "heic"]


def test_parse_plain_filename() -> None:
    q = parse("notes.txt")
    assert q.name == "notes.txt"
    assert q.exts is None
    assert q.since is None
    assert q.folder is None
    assert q.mode == "name"


def test_parse_empty_and_whitespace() -> None:
    q = parse("   ")
    assert q.name == ""
    assert q.mode == "name"


def test_extract_date_preserves_remaining_text() -> None:
    dt, rem = extract_date("system pdf from yesterday")
    assert isinstance(dt, datetime)
    assert rem == "system pdf"


def test_parse_whisper_punctuation_and_multiword_folder() -> None:
    q1 = parse("find profile.jpg.")
    assert q1.name == "profile.jpg"

    q2 = parse("server.js in enrollment api")
    assert q2.name == "server.js"
    assert q2.folder == "enrollment api"

    q3 = parse("/find app chrome")
    assert q3.name == "chrome"
    assert q3.exts == ["lnk", "exe", "url", "appref-ms"]


def test_parse_exact_natural_dates() -> None:
    q1 = parse("last november 18 2026")
    assert q1.name == ""
    assert q1.since == datetime(2026, 11, 18, 0, 0)
    assert q1.until == datetime(2026, 11, 19, 0, 0)

    q2 = parse("nov 18 2026")
    assert q2.since == datetime(2026, 11, 18, 0, 0)
    assert q2.until == datetime(2026, 11, 19, 0, 0)

    q3 = parse("pdf nov 18 2025 in downloads")
    assert q3.exts == ["pdf"]
    assert q3.folder == "downloads"
    assert q3.since == datetime(2025, 11, 18, 0, 0)
    assert q3.until == datetime(2025, 11, 19, 0, 0)

    q4 = parse("from nov 18 2025")
    assert q4.since == datetime(2025, 11, 18, 0, 0)
    assert q4.until is None
