import os
import uuid
from functools import lru_cache
from pathlib import Path

from fastembed import TextEmbedding
from pypdf import PdfReader
from qdrant_client import QdrantClient, models
from cache import bump_index_version
COLLECTION = "documents"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
VECTOR_SIZE = 384      # fixed by EMBED_MODEL
CHUNK_SIZE = 1000      # characters
CHUNK_OVERLAP = 150    # characters
BATCH_SIZE = 64


@lru_cache
def get_embedder() -> TextEmbedding:
    return TextEmbedding(model_name=EMBED_MODEL)


@lru_cache
def get_qdrant() -> QdrantClient:
    return QdrantClient(url=os.environ["QDRANT_URL"])


def ensure_collection() -> None:
    client = get_qdrant()
    if not client.collection_exists(COLLECTION):
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=models.VectorParams(
                size=VECTOR_SIZE, distance=models.Distance.COSINE
            ),
        )


def chunk_text(text: str) -> list[str]:
    text = " ".join(text.split())  # collapse newlines and repeated spaces
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            # prefer to end on a sentence, otherwise on a word
            floor = start + CHUNK_SIZE // 2
            cut = text.rfind(". ", floor, end)
            if cut == -1:
                cut = text.rfind(" ", floor, end)
            if cut != -1:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end == len(text):
            break
        # step back for the overlap, then forward to the next word
        start = end - CHUNK_OVERLAP
        space = text.find(" ", start, end)
        if space != -1:
            start = space + 1
    return chunks


def load_chunks(path: Path) -> list[dict]:
    chunks = []
    for page_number, page in enumerate(PdfReader(path).pages, start=1):
        for text in chunk_text(page.extract_text()):
            chunks.append({"text": text, "page": page_number})
    return chunks


def ingest_document(path: str, document_id: str, filename: str) -> int:
    chunks = load_chunks(Path(path))
    if not chunks:
        raise ValueError("No extractable text found (is this a scanned PDF?)")

    vectors = get_embedder().passage_embed(
        [c["text"] for c in chunks], batch_size=BATCH_SIZE
    )
    points = [
        models.PointStruct(
            id=str(uuid.uuid5(uuid.UUID(document_id), str(i))),
            vector=vector.tolist(),
            payload={
                "document_id": document_id,
                "filename": filename,
                "chunk_index": i,
                **chunk,
            },
        )
        for i, (chunk, vector) in enumerate(zip(chunks, vectors))
    ]

    ensure_collection()
    bump_index_version()
    try:
        _replace_points(document_id, points)
    finally:
        bump_index_version()
    return len(points)


def _replace_points(document_id: str, points: list[models.PointStruct]) -> None:
    client = get_qdrant()
    # remove chunks from an earlier upload of the same file
    client.delete(
        collection_name=COLLECTION,
        points_selector=models.Filter(
            must=[
                models.FieldCondition(
                    key="document_id", match=models.MatchValue(value=document_id)
                )
            ]
        ),
        wait=True,
    )
    client.upload_points(
        collection_name=COLLECTION, points=points, batch_size=BATCH_SIZE, wait=True
    )