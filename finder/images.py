import gc
from pathlib import Path


IMAGE_MODEL = "Qdrant/clip-ViT-B-32-vision"
TEXT_MODEL = "Qdrant/clip-ViT-B-32-text"


def embed_images_batch(paths: list[str | Path]) -> list[list[float]]:
    """Lazily load CLIP vision model, embed image paths, and free RAM afterward."""
    if not paths:
        return []
    from fastembed import ImageEmbedding

    model = ImageEmbedding(model_name=IMAGE_MODEL)
    try:
        return [vec.tolist() for vec in model.embed([str(p) for p in paths])]
    finally:
        del model
        gc.collect()


def embed_image(path: str | Path) -> list[float]:
    """Embed a single image into a CLIP vector."""
    vecs = embed_images_batch([path])
    return vecs[0] if vecs else []


def embed_text(text: str) -> list[float]:
    """Lazily load CLIP text model, embed query text, and free RAM afterward."""
    if not text.strip():
        return []
    from fastembed import TextEmbedding

    model = TextEmbedding(model_name=TEXT_MODEL)
    try:
        vecs = list(model.embed([text]))
        return vecs[0].tolist() if vecs else []
    finally:
        del model
        gc.collect()
