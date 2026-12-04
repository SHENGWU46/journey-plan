"""MCP 连通性自检：部署到服务器后先跑这个，确认景点查询链路可用。

用法（在项目根目录）：
    python scripts/smoke_mcp.py

判读：
- 列出 15 个工具 + 成功查到「九寨沟」即视为正常。
- 不通时先确认服务器能出网，再确认 AMAP_API_KEY 已注入且该 key 开通了「Web 服务」权限。
"""
from __future__ import annotations

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from agents.mcp.client import get_amap_client  # noqa: E402
from agents.tools.attraction_tools import search_attraction_impl  # noqa: E402


async def main() -> int:
    client = get_amap_client()
    print(f"[高德] 端点：{client.url.replace(os.environ.get('AMAP_API_KEY', 'x'), '***')}")

    t = time.perf_counter()
    ok, tools, err = await client.list_tools()
    cost = time.perf_counter() - t
    if not ok:
        print(f"[高德] ✗ 不可用（{cost:.1f}s）：{err}")
        print("        → 检查：服务器出网 / AMAP_API_KEY / key 是否开通「Web 服务」")
        return 1
    print(f"[高德] ✓ {len(tools)} 个工具（{cost:.1f}s）")

    t = time.perf_counter()
    out = await search_attraction_impl("九寨沟", "阿坝")
    cost = time.perf_counter() - t
    hit = "【高德地图】" in out
    print(f"[高德] {'✓' if hit else '✗'} 景点查询（{cost:.1f}s）")
    print("        " + out.splitlines()[0][:80])
    return 0 if hit else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
