from pathlib import Path
import time
import numpy as np
import pytest

from finder import db, scanner, ui, voice


def test_voice_transcribe_empty_audio() -> None:
    assert voice.transcribe_audio(np.zeros(0, dtype=np.float32)) == ""


def test_voice_hotkey_flow_updates_popup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    docs = tmp_path / "Docs"
    docs.mkdir()
    (docs / "system.pdf").write_bytes(b"pdf")

    monkeypatch.setattr(voice, "record_and_transcribe", lambda: "find system pdf")

    conn = db.init_db(tmp_path / "voice.db")
    scanner.scan(conn, [str(docs)], [])
    popup = ui.FinderPopup(conn)
    try:
        popup.start_voice_search()
        for _ in range(40):
            if popup.results:
                break
            time.sleep(0.05)
        assert len(popup.results) == 1
        assert popup.results[0]["name"] == "system.pdf"
    finally:
        conn.close()
