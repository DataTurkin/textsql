from sqlglot import parse_one, exp

DENY = {"INSERT","UPDATE","DELETE","DROP","TRUNCATE","COPY"}

class SqlGuard:
    def __init__(self, allowed_schemas: list[str], force_limit: int = 1000):
        self.allowed = set(s.lower() for s in allowed_schemas)
        self.force_limit = force_limit

    def validate_and_rewrite(self, sql: str) -> str:
        if ";" in sql:
            raise ValueError("Multiple statements not allowed")
        tree = parse_one(sql, read="postgres")
        if not isinstance(tree, exp.Select):
            raise ValueError("Only SELECT is allowed")
        upper = sql.upper()
        if any(k in upper for k in DENY):
            raise ValueError("Keyword not allowed")
        for table in tree.find_all(exp.Table):
            if table.this and table.db:
                if table.db.this.lower() not in self.allowed:
                    raise ValueError(f"Schema not allowed: {table.db}")
        if not tree.args.get("limit"):
            tree.set("limit", exp.Limit(this=exp.Literal.number(self.force_limit)))
        return tree.sql(dialect="postgres")
