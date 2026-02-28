from time import perf_counter

from fastapi import APIRouter

from apps.api.core.executor import execute_sql
from apps.api.core.guard import SqlGuard
from apps.api.core.llm_client import chat
from apps.api.planning.intent import classify_intent
from apps.api.planning.planner import build_context_struct
from apps.api.routers.context import retriever as shared_retriever

router = APIRouter(tags=["ask"])
retriever = shared_retriever
guard = SqlGuard(["ads", "dm", "ods"], force_limit=1000)

SYSTEM = (
    "You are an expert SQL generator for Postgres dialect. "
    "Only output SQL without explanations. Use tables/columns from context."
)


def _elapsed_ms(start_ts: float) -> float:
    return round((perf_counter() - start_ts) * 1000, 2)


def _as_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


@router.post("/ask")
def ask(payload: dict):
    total_started = perf_counter()
    question = str(payload.get("question", "")).strip()
    if not question:
        return {
            "ok": False,
            "error": {"stage": "input", "message": "question is required"},
            "stages": [],
            "total_duration_ms": _elapsed_ms(total_started),
        }

    dry_run = _as_bool(payload.get("dry_run", False), default=False)
    include_candidates = _as_bool(payload.get("include_candidates", True), default=True)
    try:
        preview_limit = int(payload.get("preview_limit", 10))
    except (TypeError, ValueError):
        preview_limit = 10
    preview_limit = max(1, min(preview_limit, 1000))

    stages = []
    current_stage = "intent"
    stage_started = perf_counter()

    try:
        intent = classify_intent(question)
        stages.append(
            {
                "name": "intent",
                "status": "ok",
                "duration_ms": _elapsed_ms(stage_started),
                "output": {"intent": intent},
            }
        )

        current_stage = "retrieval"
        stage_started = perf_counter()
        ranked = retriever.retrieve(question)
        candidates = build_context_struct(ranked)
        retrieval_output = {
            "tables_found": len(candidates.get("tables", [])),
            "columns_found": len(candidates.get("columns", [])),
            "joins_found": len(candidates.get("joins", [])),
        }
        if include_candidates:
            retrieval_output["candidates"] = candidates
        stages.append(
            {
                "name": "retrieval",
                "status": "ok",
                "duration_ms": _elapsed_ms(stage_started),
                "output": retrieval_output,
            }
        )

        current_stage = "sql_generation"
        stage_started = perf_counter()
        context_text = str(candidates)
        prompt = (
            f"Context (tables, columns, joins):\n{context_text}\n\n"
            f"Question: {question}\n"
            f"Produce a single SELECT query with LIMIT if not provided."
        )
        sql_raw = chat(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ]
        )
        stages.append(
            {
                "name": "sql_generation",
                "status": "ok",
                "duration_ms": _elapsed_ms(stage_started),
                "output": {"sql_raw": sql_raw},
            }
        )

        current_stage = "guard"
        stage_started = perf_counter()
        sql_rewritten = guard.validate_and_rewrite(sql_raw)
        safety = {"limit_enforced": True, "schemas": ["ADS", "DM", "ODS"]}
        stages.append(
            {
                "name": "guard",
                "status": "ok",
                "duration_ms": _elapsed_ms(stage_started),
                "output": {"sql_rewritten": sql_rewritten, "safety": safety},
            }
        )

        current_stage = "execution"
        stage_started = perf_counter()
        rows = []
        if not dry_run:
            rows = execute_sql(sql_rewritten)
        execution_output = {
            "executed": not dry_run,
            "rows_count": len(rows),
            "result_preview": rows[:preview_limit],
        }
        stages.append(
            {
                "name": "execution",
                "status": "ok",
                "duration_ms": _elapsed_ms(stage_started),
                "output": execution_output,
            }
        )

        return {
            "ok": True,
            "question": question,
            "dry_run": dry_run,
            "stages": stages,
            "final": {
                "intent": intent,
                "sql_raw": sql_raw,
                "sql_rewritten": sql_rewritten,
                "safety": safety,
                "rows_count": len(rows),
                "result_preview": rows[:preview_limit],
            },
            "total_duration_ms": _elapsed_ms(total_started),
        }
    except Exception as exc:
        stages.append(
            {
                "name": current_stage,
                "status": "error",
                "duration_ms": _elapsed_ms(stage_started),
                "error": str(exc),
            }
        )
        return {
            "ok": False,
            "question": question,
            "dry_run": dry_run,
            "stages": stages,
            "error": {"stage": current_stage, "message": str(exc)},
            "total_duration_ms": _elapsed_ms(total_started),
        }
