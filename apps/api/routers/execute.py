from fastapi import APIRouter
from apps.api.core.guard import SqlGuard
from apps.api.core.executor import execute_sql

router = APIRouter(tags=["execute"])
_guard = SqlGuard(["ads","dm","ods"], force_limit=1000)

@router.post("/execute")
def execute(payload: dict):
    sql = payload.get("sql")
    dry_run = bool(payload.get("dry_run", True))
    sql2 = _guard.validate_and_rewrite(sql)
    result_preview = []
    if not dry_run:
        result_preview = execute_sql(sql2)
    return {
        "sql_rewritten": sql2,
        "safety": {"limit_enforced": True, "schemas": ["ADS","DM","ODS"]},
        "result_preview": result_preview[:10]
    }
