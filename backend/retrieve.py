from ingest import COLLECTION, get_embedder, get_qdrant

TOP_K = 5


def search(question: str, limit: int = TOP_K) -> list[dict]:
    client = get_qdrant()
    if not client.collection_exists(COLLECTION):
        return []  # nothing has been uploaded yet

    vector = next(iter(get_embedder().query_embed(question))).tolist()
    result = client.query_points(
        collection_name=COLLECTION, query=vector, limit=limit, with_payload=True
    )
    return [
        {
            "number": number,
            "filename": point.payload["filename"],
            "page": point.payload["page"],
            "score": round(point.score, 3),
            "text": point.payload["text"],
        }
        for number, point in enumerate(result.points, start=1)
    ]