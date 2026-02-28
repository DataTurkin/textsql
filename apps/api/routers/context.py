from fastapi import APIRouter
from apps.api.core.config import settings
from apps.api.retrieval.hybrid import HybridRetriever
from apps.api.planning.intent import classify_intent
from apps.api.planning.planner import build_context_struct

router = APIRouter(tags=["context"])
retriever = HybridRetriever(settings.QDRANT_URL, settings.MEILI_URL, settings.MEILI_MASTER_KEY)

@router.post("/prepare-context")
def prepare_context(payload: dict):
    question = payload.get("question", "")
    intent = classify_intent(question)
    ranked = retriever.retrieve(question)
    ctx = build_context_struct(ranked)
    return {"intent": intent, "candidates": ctx}
