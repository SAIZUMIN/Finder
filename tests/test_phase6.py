from pathlib import Path
from PIL import Image
import pytest

from finder import db, images, parser, scanner, search, ui, worker


def test_image_indexing_and_similarity_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pics = tmp_path / "Pics"
    pics.mkdir()
    beach = pics / "beach.png"
    dog = pics / "dog.png"
    Image.new("RGB", (32, 32), "#3399ff").save(beach)
    Image.new("RGB", (32, 32), "#aa6633").save(dog)

    def fake_batch(paths: list[str | Path]) -> list[list[float]]:
        out: list[list[float]] = []
        for p in paths:
            out.append([1.0, 0.0, 0.0] if "beach" in str(p) else [0.0, 1.0, 0.0])
        return out

    monkeypatch.setattr(images, "embed_images_batch", fake_batch)
    monkeypatch.setattr(images, "embed_text", lambda _t: [0.9, 0.1, 0.0])

    conn = db.init_db(tmp_path / "img.db")
    try:
        scanner.scan(conn, [str(pics)], [])
        assert worker.index_images(conn, batch_size=10) == 2
        # Already indexed images are skipped
        assert worker.index_images(conn, batch_size=10) == 0

        q = parser.parse("photo of a beach")
        assert q.mode == "image"
        hits = search.by_image(conn, images.embed_text(q.name), limit=10)
        assert len(hits) == 2
        assert hits[0]["name"] == "beach.png"
        assert hits[0]["score"] > hits[1]["score"]

        popup = ui.FinderPopup(conn)
        api = ui._JsApi(popup)
        res = api.search("photo of a beach")
        assert res["items"][0]["name"] == "beach.png"
        assert api.preview_data(str(beach)).startswith("data:image/png;base64,")
    finally:
        conn.close()
