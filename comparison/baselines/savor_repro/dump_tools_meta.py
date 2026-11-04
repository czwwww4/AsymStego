# savor_repro/dump_tools_meta.py
"""连 8 个 mock MCP stdio server，list_tools 导出 {name: {description, server}}。"""
from __future__ import annotations
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

MOCK_DIR = Path(__file__).resolve().parents[2] / "mock_mcp"
OUT = Path(__file__).resolve().parent / "tools_meta.json"


async def dump_one(server_py: Path) -> dict:
    params = StdioServerParameters(command=sys.executable, args=[str(server_py)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return {t.name: {"description": (t.description or "").strip(),
                             "server": server_py.stem}
                    for t in tools.tools}


async def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    meta: dict = {}
    for srv in sorted(MOCK_DIR.glob("*_server.py")):
        part = await dump_one(srv)
        print(f"{srv.stem}: {len(part)} tools")
        meta.update(part)
    OUT.write_text(json.dumps(meta, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"total {len(meta)} tools -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
