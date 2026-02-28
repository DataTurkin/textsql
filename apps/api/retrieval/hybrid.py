from apps.api.retrieval.embeddings import Embedder
from apps.api.retrieval.qdrant_store import QdrantStore
from apps.api.retrieval.bm25_store import BM25Store
from apps.api.retrieval.reranker import Reranker

class HybridRetriever:
    def __init__(self, qdrant_url: str, meili_url: str, meili_key: str):
        self.embedder = Embedder()
        self.qdrant = QdrantStore(qdrant_url)
        self.bm25 = BM25Store(meili_url, meili_key)
        self.reranker = Reranker()

    def retrieve(self, query: str, k_vec: int = 24, k_bm25: int = 50, k_final: int = 12):
        v = self.embedder.embed([query])[0]
        vec_payloads = self.qdrant.search(v, top_k=k_vec)
        bm_hits = self.bm25.search(query, top_k=k_bm25)

        cand_texts = []
        for c in vec_payloads:
            cand_texts.append(f"{c.get('type')}::{c.get('name')}::{c.get('desc','')}")
        for h in bm_hits:
            name = h.get("name") or h.get("id")
            desc = h.get("desc","")
            cand_texts.append(f"{h.get('type','doc')}::{name}::{desc}")

        final = self.reranker.rerank(query, cand_texts, top_k=k_final)
        return final
