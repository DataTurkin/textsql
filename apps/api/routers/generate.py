from fastapi import APIRouter
from apps.api.core.llm_client import chat

router = APIRouter(tags=["generate"])

SYSTEM = (
    "You are an expert SQL generator for Postgres dialect. "
    "Only output SQL without explanations. Use tables/columns from context."
)

@router.post("/generate-sql")
def generate_sql(payload: dict):
    question = payload.get("question")
    context = payload.get("context", {})
    context_text = str(context)
    prompt = (
        f"Context (tables, columns, joins):\n{context_text}\n\n"
        f"Question: {question}\n"
        f"Produce a single SELECT query with LIMIT if not provided."
    )
    sql = chat([
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": prompt},
    ])
    return {"sql_raw": sql}
