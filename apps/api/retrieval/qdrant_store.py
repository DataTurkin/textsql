import os

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams


def _is_collection_exists_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "already exists" in text and "collection" in text


class QdrantStore:
    def __init__(self, url: str, collection: str = "schema_chunks", dim: int = 1024):
        self.timeout_sec = float(os.getenv("QDRANT_TIMEOUT_SEC", "120"))
        self.upsert_batch_size = max(1, int(os.getenv("QDRANT_UPSERT_BATCH_SIZE", "512")))
        self.cl = QdrantClient(url=url, timeout=self.timeout_sec)
        self.collection = collection
        self.dim = dim
        self.ensure()

    def ensure(self):
        collections = self.cl.get_collections().collections
        if self.collection not in [c.name for c in collections]:
            try:
                self.cl.create_collection(
                    self.collection,
                    vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
                )
            except Exception as exc:
                # Parallel startup of API and worker can race on create_collection.
                # If another process already created it, this is safe to ignore.
                if not _is_collection_exists_error(exc):
                    raise

    def upsert(self, ids: list[int], vectors: list[list[float]], payloads: list[dict]):
        if not (len(ids) == len(vectors) == len(payloads)):
            raise ValueError("ids, vectors and payloads sizes must match")

        total = len(ids)
        for start in range(0, total, self.upsert_batch_size):
            end = min(start + self.upsert_batch_size, total)
            points = [
                PointStruct(id=i, vector=v, payload=p)
                for i, v, p in zip(ids[start:end], vectors[start:end], payloads[start:end])
            ]
            self.cl.upsert(self.collection, points)

    def search(self, vector: list[float], top_k: int = 24):
        res = self.cl.search(self.collection, query_vector=vector, limit=top_k)
        return [r.payload for r in res]
