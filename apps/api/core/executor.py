import duckdb
import psycopg
from contextlib import contextmanager
from apps.api.core.config import settings

@contextmanager
def get_conn():
    if settings.EXECUTION_DIALECT == "duckdb":
        con = duckdb.connect(":memory:")
        try:
            yield con
        finally:
            con.close()
    elif settings.EXECUTION_DIALECT == "postgres":
        if not settings.PG_DSN:
            raise RuntimeError("PG_DSN is required when EXECUTION_DIALECT=postgres")
        with psycopg.connect(settings.PG_DSN) as con:
            yield con
    else:
        raise RuntimeError("Unsupported EXECUTION_DIALECT")

def execute_sql(sql: str) -> list[dict]:
    with get_conn() as con:
        cur = con.cursor()
        cur.execute(sql)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        return [dict(zip(cols, r)) for r in rows]
