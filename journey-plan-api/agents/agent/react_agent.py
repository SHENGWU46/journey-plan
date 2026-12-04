"""旅行问答 ReAct 智能体。

推理链路为 async（``astream``）：``search_attraction`` 内部要走 MCP 的异步会话，
``get_my_itinerary`` 要读请求级 ContextVar，同步链路都拿不到，因此工具与中间件
一律用 async 版本。

**会话持久化（checkpointer）**
``create_agent`` 返回的是编译后的 LangGraph StateGraph，绑定 checkpointer 后即可按
``thread_id`` 自动累积与恢复上下文。所以调用方只传**新增的那一条 user 消息**，
不要再把全量历史重放进来——重放会让 messages 重复累积，越聊越长。

checkpointer 用官方 ``AsyncSqliteSaver``，独立于业务 MySQL 库单存一个文件
（官方只提供 sqlite / postgres 两种实现，MySQL 无官方支持）。

初始化拆成两步的原因：``AsyncSqliteSaver.from_conn_string`` 返回的是 async context
manager，必须在事件循环里打开；而本类由 ``run_in_executor`` 在同步线程中构造。
故 ``__init__`` 只做同步准备（加载向量库），``ainit`` 负责 checkpointer 与图编译。
"""

import os

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from agents.model.factory import chat_model
from agents.rag.vector_store import VectorStoreService

# 所有工具统一从 agent_tools 导入：@tool 声明与 description 都集中在那一个模块，
# 各工具的实现分散在 attraction_tools / itinerary_tools 里（与本项目既有形式一致）。
from agents.tools.agent_tools import (
    rag_summarize,
    get_weather,
    get_user_location,
    search_attraction,
    get_my_itinerary,
)
from agents.tools.middleware import monitor_tool_async, log_before_model_async
from agents.utils.logger_handler import logger
from agents.utils.prompt_loader import load_system_prompts

# 默认 checkpoint 文件：<项目根>/data/checkpoints.db（本地开发用）。
# 线上必须用环境变量 CHECKPOINT_DB_PATH 指到代码目录之外（如 /opt/journey-data/）：
# 本项目按 tar.gz 覆盖部署，文件放在代码目录里会随更新一起丢失。
_DEFAULT_CHECKPOINT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "checkpoints.db",
)


def _checkpoint_path() -> str:
    return os.environ.get("CHECKPOINT_DB_PATH") or _DEFAULT_CHECKPOINT_PATH


def _is_process_message(message) -> bool:
    """是否为 ReAct 的中间过程消息（不该暴露给用户）。

    - ``ToolMessage``：工具返回值
    - 带 ``tool_calls`` 的 ``AIMessage``：模型「我要调哪个工具」的思考步骤
    最终回答是不带 tool_calls 的 AIMessage。
    """
    if isinstance(message, ToolMessage):
        return True
    return isinstance(message, AIMessage) and bool(getattr(message, "tool_calls", None))


def to_readable(messages) -> list[dict]:
    """把图状态里的 messages 转成前端可直接渲染的 ``[{role, text}]``。

    role 沿用前端既有契约「user」/「ai」（见 ``app/schemas/assistant.py`` 的
    ChatMessage）。SystemMessage（如注入的客户端 IP 上下文）与中间过程消息一律跳过。
    """
    out: list[dict] = []
    for message in messages:
        if _is_process_message(message):
            continue
        if isinstance(message, HumanMessage):
            role = "user"
        elif isinstance(message, AIMessage):
            role = "ai"
        else:
            continue
        content = message.content
        text = content if isinstance(content, str) else str(content)
        if text.strip():
            out.append({"role": role, "text": text})
    return out


class ReactAgent:
    """旅行问答 ReAct 智能体。"""

    def __init__(self):
        # 启动时加载知识库，MD5去重，已加载的自动跳过。
        # 注意：这里会发起联网 embedding，属阻塞调用，构造实例请放到线程里（见 assistant_service）。
        VectorStoreService().load_document()

        self._tools = [
            rag_summarize,
            get_weather,
            get_user_location,
            search_attraction,
            get_my_itinerary,
        ]
        self._checkpointer: AsyncSqliteSaver | None = None
        self._saver_cm = None
        self.agent = None

    async def ainit(self) -> None:
        """打开 checkpoint 库、建表、编译挂上 checkpointer 的图。幂等。"""
        if self.agent is not None:
            return

        path = _checkpoint_path()
        directory = os.path.dirname(path)
        if directory:
            # from_conn_string 不会自动建目录，缺目录报 unable to open database file
            os.makedirs(directory, exist_ok=True)

        self._saver_cm = AsyncSqliteSaver.from_conn_string(path)
        self._checkpointer = await self._saver_cm.__aenter__()
        await self._checkpointer.setup()  # 建表，幂等
        await self._enable_wal()

        self.agent = create_agent(
            model=chat_model,
            system_prompt=load_system_prompts(),
            tools=self._tools,
            middleware=[monitor_tool_async, log_before_model_async],
            checkpointer=self._checkpointer,
        )
        logger.info("[会话持久化] checkpoint 库已就绪：%s", path)

    async def _enable_wal(self) -> None:
        """开启 WAL 日志模式，让读操作不被频繁落盘的写阻塞。

        WAL 只解决「读不被写阻塞」，**不解决「写并发」**——全库仍只允许一个写入者。
        开启失败不致命（退回默认 rollback journal，仅变慢），故只记 warning。
        """
        try:
            await self._checkpointer.conn.commit()  # PRAGMA 不能处于事务中
            cursor = await self._checkpointer.conn.execute("PRAGMA journal_mode=WAL")
            mode = await cursor.fetchone()
            await cursor.close()
            logger.info("[会话持久化] journal_mode=%s", mode)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[会话持久化] 开启 WAL 失败，退回默认日志模式：%s", exc)

    def _config(self, thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    async def has_history(self, thread_id: str) -> bool:
        """该会话是否已有历史消息。用于判断要不要注入一次性上下文。"""
        if self.agent is None:
            raise RuntimeError("ReactAgent 未初始化，请先 await agent.ainit()")
        snapshot = await self.agent.aget_state(self._config(thread_id))
        return bool(snapshot.values.get("messages"))

    async def load_history(self, thread_id: str) -> list[dict]:
        """按 thread_id 读出可展示的对话历史。

        取 ``aget_state``（最新快照）而不是 ``aget_state_history``（全部快照）：
        一次提问会产生多条 checkpoint，只有最新那条的 messages 才是完整对话。
        """
        if self.agent is None:
            raise RuntimeError("ReactAgent 未初始化，请先 await agent.ainit()")
        snapshot = await self.agent.aget_state(self._config(thread_id))
        return to_readable(snapshot.values.get("messages", []))

    async def reset_thread(self, thread_id: str) -> None:
        """删除该会话的全部 checkpoint。

        走 saver 的官方方法而非手写 DELETE：checkpoint 相关表随版本可能增删
        （checkpoints / checkpoint_writes / checkpoint_blobs），
        ``adelete_thread`` 由库自己维护删除范围。
        """
        if self._checkpointer is None:
            raise RuntimeError("ReactAgent 未初始化，请先 await agent.ainit()")
        await self._checkpointer.adelete_thread(thread_id)

    async def execute_stream(self, messages: list[dict], config: dict | None = None):
        """流式执行。绑定 checkpointer 后 config 必须带 thread_id，否则 LangGraph 报错。"""
        if self.agent is None:
            raise RuntimeError("ReactAgent 未初始化，请先 await agent.ainit()")
        input_dict = {"messages": messages}
        async for chunk in self.agent.astream(
            input_dict, config=config, stream_mode="values"
        ):
            latest_message = chunk["messages"][-1]
            # 仅输出最终回答：必须是 AI 消息且不含工具调用。
            # 过滤掉 ReAct 中间思考（带 tool_calls 的 AIMessage）与工具返回结果（ToolMessage），
            # 避免把「检索知识库」「查景点」等内部过程暴露给用户。
            if not isinstance(latest_message, AIMessage) or _is_process_message(
                latest_message
            ):
                continue
            content = latest_message.content
            text = content if isinstance(content, str) else str(content)
            if text.strip():
                yield text.strip() + "\n"

    async def aclose(self) -> None:
        """关闭 checkpoint 连接。进程退出时调用，可选。"""
        if self._saver_cm is not None:
            await self._saver_cm.__aexit__(None, None, None)
            self._saver_cm = None
            self._checkpointer = None
            self.agent = None
