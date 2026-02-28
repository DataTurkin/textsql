from typing import Any

def build_context_struct(ranked_texts: list[str]) -> dict[str, Any]:
    tables = []
    columns = []
    for t in ranked_texts:
        parts = t.split("::")
        if len(parts) >= 2:
            if parts[0] == "table":
                tables.append({"name": parts[1], "score": 0.9})
            elif parts[0] == "column":
                name = parts[1]
                if "." in name:
                    tbl, col = name.split(".", 1)
                    columns.append({"table": tbl, "column": col, "score": 0.85})
    return {"tables": tables[:6], "columns": columns[:12], "joins": []}
