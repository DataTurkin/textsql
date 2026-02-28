import meilisearch

class BM25Store:
    def __init__(self, url: str, key: str, index: str = "schema_bm25"):
        self.cl = meilisearch.Client(url, key)
        self.idx = self.cl.index(index)
        try:
            self.idx.get_raw_info()
        except Exception:
            self.cl.create_index(index, {"primaryKey": "id"})

    def upsert(self, docs: list[dict]):
        self.idx.add_documents(docs)

    def search(self, q: str, top_k: int = 50):
        res = self.idx.search(q, {"limit": top_k})
        return res["hits"]
