#!/usr/bin/env python3
"""Embed schema/sqlite.sql into one module per server.

Packaging a loose .sql file across wheels and npm tarballs is fragile, so the
servers import the schema from a generated source file instead.
"""
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sql = (root / "schema" / "sqlite.sql").read_text(encoding="utf-8")
assert "`" not in sql and "${" not in sql and '"""' not in sql and "\\" not in sql

py = root / "python/mcp/src/lionsearch_mcp/_schema.py"
py.parent.mkdir(parents=True, exist_ok=True)
py.write_text(
    '"""GENERATED from schema/sqlite.sql by scripts/embed_schema.py. Do not edit."""\n\n'
    f'SCHEMA_SQL = """{sql}"""\n',
    encoding="utf-8",
)

ts = root / "typescript/mcp/src/schema.ts"
ts.parent.mkdir(parents=True, exist_ok=True)
ts.write_text(
    "// GENERATED from schema/sqlite.sql by scripts/embed_schema.py. Do not edit.\n\n"
    f"export const SCHEMA_SQL = `{sql}`;\n",
    encoding="utf-8",
)

tools = json.dumps(json.loads((root / "schema" / "tools.json").read_text(encoding="utf-8")),
                   indent=2, ensure_ascii=False)
(root / "python/mcp/src/lionsearch_mcp/_tools.py").write_text(
    '"""GENERATED from schema/tools.json by scripts/embed_schema.py. Do not edit."""\n\n'
    "import json\n\n"
    f"TOOLS_JSON = r\"\"\"{tools}\"\"\"\n\n"
    "TOOLS = json.loads(TOOLS_JSON)\n",
    encoding="utf-8",
)
(root / "typescript/mcp/src/tools-def.ts").write_text(
    "// GENERATED from schema/tools.json by scripts/embed_schema.py. Do not edit.\n\n"
    f"export const TOOLS: ToolDef[] = {tools} as ToolDef[];\n\n"
    "export interface ToolDef {\n  name: string;\n  description: string;\n"
    "  inputSchema: Record<string, unknown>;\n}\n",
    encoding="utf-8",
)
