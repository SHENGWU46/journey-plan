"""MCP 客户端封装：连接高德地图 MCP，带超时、重试与熔断。

为什么不用 langchain-mcp-adapters（实测结论，勿轻易改回）：
1. 兼容性：adapters 0.3.1 依赖 ``mcp.shared.context.RequestContext``，该符号在 mcp 2.x 已移除，
   装 mcp 2.3.0 会直接 ImportError，必须把 mcp 锁在 1.x。
2. 隐性坑：连接配置里带 ``timeout`` 键会让它的工具调用抛 ``httpx.ConnectError: All connection
   attempts failed``（建连正常、调用必失败），去掉才恢复。
3. 而且本项目只对外暴露一个 ``search_attraction`` 工具，不需要"把 MCP 工具转成 LangChain 工具"这层能力。

为什么每次调用都重新建连（不做长连接会话）：
``streamablehttp_client`` 内部用 anyio 的 TaskGroup，其 cancel scope 要求 **进入与退出在同一个 task**。
一次 HTTP 请求内的建连→调用→关闭天然在同一 task 里，安全；而把会话挂在模块级跨请求复用，就会在不同
task 里关闭，触发 ``RuntimeError: Attempted to exit cancel scope in a different task``（已实测复现）。
代价是未命中缓存时单次约 1.5s（实测），可用上层 TTL 缓存抵消。
"""
from __future__ import annotations

import asyncio
import os
from typing import Any, Awaitable, Callable, TypeVar

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from agents.utils.logger_handler import logger

T = TypeVar("T")

# 高德 MCP 同时提供 /sse 与 /mcp：实测 mcp 1.30 的 SSE 客户端在"收到 endpoint 事件后回连 POST"
# 这一步会 ConnectError，streamable-http 稳定可用，故统一走 streamable-http。
AMAP_MCP_URL_DEFAULT = "https://mcp.amap.com/mcp"

# 故障熔断时长：连不上就别每个请求都等一次超时
BREAK_SECONDS = 10 * 60


def amap_mcp_url() -> str:
    """高德 MCP 端点。key 复用 AMAP_API_KEY（与项目已有的高德 REST 接口同一个 key）。"""
    explicit = os.environ.get("AMAP_MCP_URL", "").strip()
    if explicit:
        return explicit
    key = os.environ.get("AMAP_API_KEY", "").strip()
    return f"{AMAP_MCP_URL_DEFAULT}?key={key}" if key else ""


def train_mcp_command() -> tuple[str, list[str]]:
    """12306 MCP 启动命令（**当前未使用**，保留备查）。

    结论：``mcp-server-12306`` 只支持 stdio，而把 stdio 客户端嵌进 uvicorn 实测不可用
    （同一进程只有第一次调用成功，之后子进程起不来）。车次查询已改为直接调用该包的
    service 层（见 ``agents/mcp/train.py``），不再经过 MCP 协议。
    """
    cmd = os.environ.get("TRAIN_MCP_COMMAND", "").strip() or "uvx"
    args_env = os.environ.get("TRAIN_MCP_ARGS", "").strip()
    args = args_env.split() if args_env else ["mcp-server-12306"]
    return cmd, args


class MCPUnavailable(RuntimeError):
    """MCP 会话建立或调用失败（已重试、已熔断）。"""


class MCPToolClient:
    """单个 MCP Server 的客户端（每调用一次会话）。

    - 每次调用在同一个 task 内完成建连 → initialize → 调用 → 关闭；
    - 失败自动重试一次；仍失败则熔断 ``BREAK_SECONDS``，期间直接跳过，不再等超时。
    """

    def __init__(
        self,
        name: str,
        url: str,
        *,
        call_timeout: float = 10.0,
        http_timeout: float = 8.0,
        retries: int = 1,
    ):
        self.name = name
        self.url = url
        self.call_timeout = call_timeout
        self.http_timeout = http_timeout
        self.retries = retries
        self._broken_until = 0.0
        self._last_error = ""

    # ---------- 状态 ----------

    @property
    def configured(self) -> bool:
        return bool(self.url)

    @property
    def broken(self) -> bool:
        return asyncio.get_event_loop().time() < self._broken_until

    @property
    def last_error(self) -> str:
        return self._last_error

    def _break(self, err: str) -> None:
        self._broken_until = asyncio.get_event_loop().time() + BREAK_SECONDS
        self._last_error = err
        logger.warning(f"[MCP:{self.name}] 熔断 {BREAK_SECONDS}s，原因：{err}")

    # ---------- 对外 ----------

    async def with_session(self, fn: Callable[[ClientSession], Awaitable[T]]) -> T:
        """在单个会话内执行 ``fn(session)``，``fn`` 可以连续调用多个工具。

        关键收益：一次建连（HTTP 约 0.6~1.5s，stdio 子进程约 1s）可复用给多个工具调用，
        避免"每个工具调用重新握手"。失败时重试一次，仍失败则熔断。
        """

        async def runner():
            async with streamablehttp_client(self.url, timeout=self.http_timeout) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await fn(session)

        last = ""
        for attempt in range(self.retries + 1):
            try:
                # 用 anyio.fail_after 而非 asyncio.wait_for：
                # wait_for 会把 runner 放进新建的 Task，而 stdio_client / streamablehttp_client
                # 内部的 anyio cancel scope 要求"进入与退出在同一个 task"，
                # 跨 task 退出会抛 `ExceptionGroup: unhandled errors in a TaskGroup`
                # （stdio 模式下必现，已实测）。fail_after 是同步上下文管理器，
                # 只在当前 task 内设截止时间，不会换 task。
                with anyio.fail_after(self.call_timeout):
                    return await runner()
            except Exception as e:  # noqa: BLE001
                last = f"{type(e).__name__}: {e}"
                logger.warning(f"[MCP:{self.name}] 第 {attempt + 1} 次会话失败：{last}")
                if attempt >= self.retries:
                    self._break(last)
        raise MCPUnavailable(last)

    async def call(self, tool: str, args: dict) -> tuple[bool, str]:
        """单工具调用（失败不抛异常）。"""
        if not self.configured:
            return False, "未配置端点"
        if self.broken:
            return False, f"端点熔断中（{self._last_error}）"

        async def fn(session: ClientSession):
            return await session.call_tool(tool, args)

        try:
            result = await self.with_session(fn)
        except MCPUnavailable as e:
            return False, f"调用失败：{e}"

        texts = [getattr(item, "text", "") for item in (result.content or [])]
        payload = "\n".join(t for t in texts if t)
        if result.isError:
            logger.warning(f"[MCP:{self.name}] {tool} 返回 isError：{payload[:200]}")
            return False, payload or "工具返回错误"
        return True, payload

    async def list_tools(self) -> tuple[bool, list[dict[str, Any]], str]:
        """列出工具（含 inputSchema），用于排查端点能力。"""
        if not self.configured:
            return False, [], "未配置端点"
        if self.broken:
            return False, [], f"端点熔断中（{self._last_error}）"

        async def fn(session: ClientSession):
            return await session.list_tools()

        try:
            listed = await self.with_session(fn)
        except MCPUnavailable as e:
            return False, [], str(e)

        tools = [
            {"name": t.name, "description": (t.description or ""), "inputSchema": t.inputSchema or {}}
            for t in listed.tools
        ]
        return True, tools, ""


# ---------- 模块级单例（无状态，仅承载熔断标记与配置） ----------

_amap: MCPToolClient | None = None


def get_amap_client() -> MCPToolClient:
    global _amap
    if _amap is None:
        _amap = MCPToolClient("amap", amap_mcp_url(), call_timeout=12.0, http_timeout=8.0)
    return _amap


