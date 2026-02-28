import argparse
import os
import re
from collections import defaultdict

from sqlglot import exp, parse

from apps.api.retrieval.bm25_store import BM25Store
from apps.api.retrieval.embeddings import Embedder
from apps.api.retrieval.qdrant_store import QdrantStore

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
MEILI_URL = os.getenv("MEILI_URL", "http://meilisearch:7700")
MEILI_KEY = os.getenv("MEILI_MASTER_KEY", "meili_dev_key")
EMBED_BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "128"))

TABLE_COMMENT_RE = re.compile(
    r"COMMENT\s+ON\s+TABLE\s+([^\s]+)\s+IS\s+'((?:''|[^'])*)'\s*;",
    flags=re.IGNORECASE,
)
COLUMN_COMMENT_RE = re.compile(
    r"COMMENT\s+ON\s+COLUMN\s+([^\s]+)\s+IS\s+'((?:''|[^'])*)'\s*;",
    flags=re.IGNORECASE,
)
CREATE_TABLE_START_RE = re.compile(
    r"""
    \bcreate\s+table\s+
    (?:if\s+not\s+exists\s+)?
    (?P<name>(?:"[^"]+"|\w+)(?:\s*\.\s*(?:"[^"]+"|\w+))?)
    \s*\(
    """,
    flags=re.IGNORECASE | re.VERBOSE,
)

COLUMN_CONSTRAINT_PREFIXES = (
    "constraint ",
    "primary key",
    "foreign key",
    "unique ",
    "check ",
    "exclude ",
    "like ",
)


def _split_qualified(identifier: str) -> list[str]:
    parts = re.findall(r'"[^"]+"|[^.]+', identifier)
    cleaned = []
    for part in parts:
        p = part.strip()
        if p.startswith('"') and p.endswith('"'):
            p = p[1:-1]
        cleaned.append(p)
    return cleaned


def _decode_sql_string(value: str) -> str:
    return value.replace("''", "'")


def _extract_comments(sql_text: str) -> tuple[dict[tuple[str, str], str], dict[tuple[str, str, str], str]]:
    table_comments: dict[tuple[str, str], str] = {}
    column_comments: dict[tuple[str, str, str], str] = {}

    for match in TABLE_COMMENT_RE.finditer(sql_text):
        parts = _split_qualified(match.group(1))
        comment = _decode_sql_string(match.group(2))
        if len(parts) == 1:
            key = ("", parts[0].lower())
        else:
            key = (parts[-2].lower(), parts[-1].lower())
        table_comments[key] = comment

    for match in COLUMN_COMMENT_RE.finditer(sql_text):
        parts = _split_qualified(match.group(1))
        comment = _decode_sql_string(match.group(2))
        if len(parts) == 2:
            key = ("", parts[0].lower(), parts[1].lower())
        else:
            key = (parts[-3].lower(), parts[-2].lower(), parts[-1].lower())
        column_comments[key] = comment

    return table_comments, column_comments


def _name_of(node) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if hasattr(node, "name") and node.name:
        return node.name
    if hasattr(node, "this") and isinstance(node.this, str):
        return node.this
    return str(node)


def _normalize_table_identifier(name: str) -> str:
    return re.sub(r"\s*\.\s*", ".", name.strip())


def _find_matching_paren(text: str, open_idx: int) -> int | None:
    depth = 0
    in_single = False
    in_double = False
    i = open_idx

    while i < len(text):
        ch = text[i]

        if in_single:
            if ch == "'" and i + 1 < len(text) and text[i + 1] == "'":
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            if ch == '"' and i + 1 < len(text) and text[i + 1] == '"':
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1

    return None


def _split_top_level_csv(block: str) -> list[str]:
    parts = []
    start = 0
    depth = 0
    in_single = False
    in_double = False
    i = 0

    while i < len(block):
        ch = block[i]

        if in_single:
            if ch == "'" and i + 1 < len(block) and block[i + 1] == "'":
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            if ch == '"' and i + 1 < len(block) and block[i + 1] == '"':
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(block[start:i].strip())
            start = i + 1
        i += 1

    tail = block[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_column_definition(definition: str) -> tuple[str | None, str]:
    s = definition.strip()
    if not s:
        return None, ""

    lower = s.lower()
    if lower.startswith(COLUMN_CONSTRAINT_PREFIXES):
        return None, ""

    if s[0] == '"':
        i = 1
        while i < len(s):
            if s[i] == '"' and i + 1 < len(s) and s[i + 1] == '"':
                i += 2
                continue
            if s[i] == '"':
                i += 1
                break
            i += 1
        ident = s[:i]
        rest = s[i:].strip()
    else:
        m = re.match(r"^([A-Za-z_][\w$]*)\s*(.*)$", s)
        if not m:
            return None, ""
        ident = m.group(1)
        rest = m.group(2).strip()

    if not rest:
        return None, ""

    column_name = _split_qualified(ident)[-1]

    type_tokens = []
    for token in rest.split():
        key = token.lower()
        if key in {"not", "null", "default", "constraint", "primary", "references", "check", "unique", "collate"}:
            break
        type_tokens.append(token)

    column_type = " ".join(type_tokens).strip() or rest
    return column_name, column_type


def _extract_schema_items_fallback(
    ddl_text: str,
    table_comments: dict[tuple[str, str], str],
    column_comments: dict[tuple[str, str, str], str],
) -> tuple[list[dict], list[dict]]:
    table_rows: list[dict] = []
    column_rows: list[dict] = []
    table_index: dict[tuple[str, str], int] = {}

    for match in CREATE_TABLE_START_RE.finditer(ddl_text):
        raw_name = _normalize_table_identifier(match.group("name"))
        parts = _split_qualified(raw_name)
        if not parts:
            continue

        if len(parts) == 1:
            schema_name = ""
            table_name = parts[0]
        else:
            schema_name = parts[-2]
            table_name = parts[-1]

        open_idx = match.end() - 1
        close_idx = _find_matching_paren(ddl_text, open_idx)
        if close_idx is None:
            continue

        table_key = (schema_name.lower(), table_name.lower())
        if table_key not in table_index:
            table_index[table_key] = len(table_rows)
            table_desc = table_comments.get(table_key) or table_comments.get(("", table_name.lower()), "")
            table_rows.append(
                {
                    "table": table_name,
                    "description": table_desc,
                    "schema": schema_name.lower() or "public",
                }
            )

        columns_block = ddl_text[open_idx + 1 : close_idx]
        for item in _split_top_level_csv(columns_block):
            col_name, col_type = _parse_column_definition(item)
            if not col_name:
                continue

            col_desc = column_comments.get((schema_name.lower(), table_name.lower(), col_name.lower()))
            if not col_desc:
                col_desc = column_comments.get(("", table_name.lower(), col_name.lower()), "")

            column_rows.append(
                {
                    "table": table_name,
                    "column": col_name,
                    "type": col_type,
                    "description": col_desc,
                    "schema": schema_name.lower() or "public",
                }
            )

    return table_rows, column_rows


def _extract_schema_items(ddl_text: str) -> tuple[list[dict], list[dict]]:
    table_comments, column_comments = _extract_comments(ddl_text)

    table_rows: list[dict] = []
    column_rows: list[dict] = []
    table_index: dict[tuple[str, str], int] = {}

    ddl_for_parse = TABLE_COMMENT_RE.sub("", ddl_text)
    ddl_for_parse = COLUMN_COMMENT_RE.sub("", ddl_for_parse)
    statements = []
    try:
        statements = parse(
            ddl_for_parse,
            read="postgres",
            error_level="ignore",
            unsupported_level="ignore",
        )
    except Exception:
        statements = []

    # Fallback: parse CREATE TABLE statements one-by-one if full-file parse fails.
    if not statements:
        for chunk in ddl_for_parse.split(";"):
            sql_chunk = chunk.strip()
            if not sql_chunk or "create table" not in sql_chunk.lower():
                continue
            try:
                statements.extend(
                    parse(
                        f"{sql_chunk};",
                        read="postgres",
                        error_level="ignore",
                        unsupported_level="ignore",
                    )
                )
            except Exception:
                continue
    for stmt in statements:
        if not isinstance(stmt, exp.Create):
            continue

        kind = (stmt.args.get("kind") or "").upper()
        if kind != "TABLE":
            continue

        schema_expr = stmt.this if isinstance(stmt.this, exp.Schema) else None
        table_expr = schema_expr.this if schema_expr is not None else stmt.this
        if not isinstance(table_expr, exp.Table):
            continue

        table_name = _name_of(table_expr.this)
        schema_name = _name_of(table_expr.db).lower()
        table_key = (schema_name, table_name.lower())

        if table_key not in table_index:
            table_index[table_key] = len(table_rows)
            table_desc = table_comments.get(table_key) or table_comments.get(("", table_name.lower()), "")
            table_rows.append(
                {
                    "table": table_name,
                    "description": table_desc,
                    "schema": schema_name or "public",
                }
            )

        if schema_expr is None:
            continue

        for item in schema_expr.expressions:
            if not isinstance(item, exp.ColumnDef):
                continue

            col_name = _name_of(item.this)
            col_type = item.args.get("kind")
            col_type_sql = col_type.sql(dialect="postgres") if col_type is not None else ""
            col_desc = column_comments.get((schema_name, table_name.lower(), col_name.lower()))
            if not col_desc:
                col_desc = column_comments.get(("", table_name.lower(), col_name.lower()), "")

            column_rows.append(
                {
                    "table": table_name,
                    "column": col_name,
                    "type": col_type_sql,
                    "description": col_desc,
                    "schema": schema_name or "public",
                }
            )

    if table_rows:
        return table_rows, column_rows

    return _extract_schema_items_fallback(ddl_for_parse, table_comments, column_comments)


def _build_payloads(table_rows: list[dict], column_rows: list[dict]) -> tuple[list[dict], list[str]]:
    payloads = []
    texts = []
    idx = 1

    for t in table_rows:
        payloads.append(
            {
                "id": idx,
                "type": "table",
                "name": t["table"],
                "desc": t.get("description", ""),
                "schema": t.get("schema", "public"),
            }
        )
        texts.append(f"table::{t['table']}::{t.get('description', '')}")
        idx += 1

    for c in column_rows:
        name = f"{c['table']}.{c['column']}"
        desc = c.get("description", "")
        if c.get("type"):
            desc = f"{desc}; type={c['type']}" if desc else f"type={c['type']}"
        payloads.append(
            {
                "id": idx,
                "type": "column",
                "name": name,
                "desc": desc,
                "schema": c.get("schema", "public"),
            }
        )
        texts.append(f"column::{name}::{desc}")
        idx += 1

    return payloads, texts


def _embed_in_batches(embedder: Embedder, texts: list[str], batch_size: int) -> list[list[float]]:
    vectors: list[list[float]] = []
    total = len(texts)
    for i in range(0, total, batch_size):
        chunk = texts[i : i + batch_size]
        vectors.extend(embedder.embed(chunk))
        done = min(i + batch_size, total)
        print(f"Embeddings: {done}/{total}")
    return vectors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ddl", required=True, help="path to SQL DDL file")
    args = parser.parse_args()

    with open(args.ddl, encoding="utf-8") as ddl_file:
        ddl_text = ddl_file.read()

    table_rows, column_rows = _extract_schema_items(ddl_text)
    if not table_rows:
        raise RuntimeError(f"No CREATE TABLE statements found in {args.ddl}")

    # Deduplicate columns by (schema, table, column) and keep first occurrence.
    seen_cols = set()
    deduped_columns = []
    for c in column_rows:
        key = (c.get("schema", "public").lower(), c["table"].lower(), c["column"].lower())
        if key in seen_cols:
            continue
        seen_cols.add(key)
        deduped_columns.append(c)

    payloads, texts = _build_payloads(table_rows, deduped_columns)
    print(
        f"Parsed {len(table_rows)} tables and {len(deduped_columns)} columns "
        f"({len(payloads)} index items). Starting embeddings..."
    )

    embedder = Embedder()
    qdrant = QdrantStore(QDRANT_URL)
    bm25 = BM25Store(MEILI_URL, MEILI_KEY)

    vectors = _embed_in_batches(embedder, texts, EMBED_BATCH_SIZE)
    qdrant.upsert([p["id"] for p in payloads], vectors, payloads)

    bm_docs = [{"id": p["id"], "type": p["type"], "name": p["name"], "desc": p.get("desc", "")} for p in payloads]
    bm25.upsert(bm_docs)

    per_schema = defaultdict(int)
    for t in table_rows:
        per_schema[t.get("schema", "public")] += 1

    schema_stats = ", ".join(f"{schema}:{count}" for schema, count in sorted(per_schema.items()))
    print(
        "Indexed "
        f"{len(table_rows)} tables and {len(deduped_columns)} columns "
        f"({len(payloads)} items total) from {args.ddl} "
        f"to Qdrant and Meili. Schemas: {schema_stats}"
    )


if __name__ == "__main__":
    main()
