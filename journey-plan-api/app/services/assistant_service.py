"""旅行助手 AI 服务：封装 agents 子项目中的 ReactAgent。

- agents 子项目直接读取环境变量 AMAP_KEY（高德）与 DASHSCOPE_API_KEY（通义千问）；
  项目 .env 中变量名为 AMAP_API_KEY，这里做桥接，避免改动 agents 代码本身。
- ReactAgent 首次构建会加载 RAG 向量库（联网 embedding），约数秒，故懒加载并缓存单例；
  该构建是阻塞调用，放到线程池执行，避免卡住事件循环。checkpointer 只能异步初始化，
  故再补一步 ``ainit``。
- 推理链路本身已是 async（``ReactAgent.execute_stream``），直接 await，不再占用线程池。

**会话上下文由 checkpointer 维护**：调用方只传本轮这一条 user 消息，
历史由 LangGraph 按 thread_id 自动带来。前端不必再全量重发 history。
"""

import asyncio
import ipaddress
import os

from dotenv import load_dotenv

# 1) 确保 .env 已注入环境（agents 直接读 os.environ）
load_dotenv()
# 2) 桥接变量名：.env 中是 AMAP_API_KEY，agents 读的是 AMAP_KEY
os.environ.setdefault("AMAP_KEY", os.environ.get("AMAP_API_KEY", ""))

from agents.agent.react_agent import ReactAgent  # noqa: E402
from agents.tools import itinerary_tools  # noqa: E402

from app.models import AsyncSessionFactory  # noqa: E402
from app.repository import chat_thread_repo  # noqa: E402
from app.repository.itinerary_repo import load_user_itineraries_by_factory  # noqa: E402

_agent_instance: ReactAgent | None = None
_agent_lock = asyncio.Lock()


async def _get_agent() -> ReactAgent:
    global _agent_instance
    if _agent_instance is None:
        async with _agent_lock:
            if _agent_instance is None:
                loop = asyncio.get_running_loop()
                agent = await loop.run_in_executor(None, ReactAgent)
                # checkpointer 需要事件循环，只能在这里补；幂等，重复调用无副作用
                await agent.ainit()
                _agent_instance = agent
    return _agent_instance


def _is_public_ip(ip: str) -> bool:
    """仅当为可用的公网 IPv4/IPv6 时才认为可注入，排除私网/回环/保留地址。"""
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
    )


def _client_ip_context(client_ip: str) -> dict:
    return {
        "role": "system",
        "content": (
            f"[系统上下文] 用户的真实公网IP地址为：{client_ip}。"
            "当用户询问当前位置、天气、周边景点或出行信息且未明确指定城市时，"
            f"调用 get_user_location 工具必须把 ip 参数设为 {client_ip} 以准确定位。"
        ),
    }


async def _run_agent(user_text: str, thread_id: str, client_ip: str = "") -> str:
    """执行智能体，返回完整回复文本。

    client_ip 为用户真实公网 IP：经校验为可用公网地址时才作为系统上下文注入，
    引导智能体在需要定位时把 ip 参数传给 get_user_location 以准确定位；
    私网/回环/空地址一律不注入，由定位工具走兜底。

    **IP 上下文只在会话第一轮注入**：绑定 checkpointer 后，input 会被并入会话 state，
    若每轮都插一条 system 消息，它会在历史里不断累积——既挤占上下文窗口，
    又会让 ``load_history`` 需要额外过滤。第二轮起 IP 已随首轮快照留在上下文里。
    """
    agent = await _get_agent()
    config = {"configurable": {"thread_id": thread_id}}

    input_messages: list[dict] = [{"role": "user", "content": user_text}]
    if client_ip and _is_public_ip(client_ip) and not await agent.has_history(thread_id):
        input_messages.insert(0, _client_ip_context(client_ip))

    parts = []
    async for chunk in agent.execute_stream(input_messages, config=config):
        if chunk:
            parts.append(chunk)
    return "".join(parts).strip()


async def ask_assistant(user_text: str, client_ip: str = "", user_id: int = 0) -> str:
    """问答入口。

    user_id 仅用于让 `get_my_itinerary` 工具查到「本人」的行程：
    写进 ContextVar 后由工具内部读取，**不作为工具参数暴露给模型**，
    否则"帮我查 user_id=5 的行程"这类话术就能越权。
    这里同时注册行程加载器（agents 层不反向依赖 app 的数据库层）。

    thread_id 由服务端按 user_id 查得，不接受任何外部传入——否则可越权读他人会话。
    """
    async with AsyncSessionFactory() as session:
        thread_id = await chat_thread_repo.get_or_create(session, user_id)

    itinerary_tools.set_itinerary_loader(load_user_itineraries_by_factory)

    token = itinerary_tools.set_current_user(user_id)
    try:
        reply = await _run_agent(user_text, thread_id, client_ip)
    finally:
        itinerary_tools.reset_current_user(token)

    if reply:
        # 刷新最后活跃时间：聊天只写 checkpoint，不会改动 chat_thread 这一行，
        # 因此 onupdate / ON UPDATE CURRENT_TIMESTAMP 都不会触发。
        async with AsyncSessionFactory() as session:
            await chat_thread_repo.touch(session, thread_id)
    return reply


async def get_conversation(user_id: int) -> list[dict]:
    """读取当前用户的可展示对话历史（从 checkpoint 快照解析）。"""
    async with AsyncSessionFactory() as session:
        thread_id = await chat_thread_repo.get_or_create(session, user_id)

    agent = await _get_agent()
    return await agent.load_history(thread_id)


async def reset_conversation(user_id: int) -> bool:
    """重置会话：删掉 checkpoint 快照与会话索引，下次进入自动分配新 thread_id。

    返回是否真的清了一个已存在的会话（幂等：无会话时返回 False）。

    **顺序必须「先快照、后索引」**：快照删除可能失败，放在前面时一旦失败，
    索引仍在、状态保持原样，用户重试即可；若反过来先删索引，快照删除失败后
    那批数据就再也无法被定位到（孤儿），只能靠定期扫描回收。
    """
    async with AsyncSessionFactory() as session:
        thread_id = await chat_thread_repo.get_by_user(session, user_id)
    if thread_id is None:
        return False

    agent = await _get_agent()
    await agent.reset_thread(thread_id)

    async with AsyncSessionFactory() as session:
        await chat_thread_repo.delete_by_user(session, user_id)
    return True
