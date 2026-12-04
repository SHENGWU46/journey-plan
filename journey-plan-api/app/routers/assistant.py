"""旅行助手 AI 问答接口（对接 agents 子项目）。

端点：
- POST   /assistant/ask           入参 {message}；返回 {reply}。
- GET    /assistant/conversation  返回 {messages: [{role, text}]}，当前用户的可展示历史。
- DELETE /assistant/conversation  重置会话：删快照 + 删索引，下次自动分配新 thread_id。

返回风格与现有 auth/plans/user 一致：成功直接返回业务对象，错误由 HTTPException 抛出具名 detail。
均要求 Bearer 鉴权（与其他 router 一致）。
AI 服务异常时返回 502 + detail，前端据此回退本地 mock。
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth import AuthHandler
from app.schemas.assistant import AssistantAskReq
from app.services.assistant_service import (
    _is_public_ip,
    ask_assistant,
    get_conversation,
    reset_conversation,
)

logger = logging.getLogger(__name__)

auth_handler = AuthHandler()
router = APIRouter(prefix="/assistant", tags=["assistant"])


def _extract_client_ip(request: Request) -> str:
    """从反向代理透传头或直连地址提取真实客户端 IP。

    部署顺序优先级：X-Forwarded-For（取第一个，真实客户端）> X-Real-IP > 直连地址。
    """
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    xri = request.headers.get("X-Real-IP")
    if xri:
        return xri.strip()
    if request.client is not None:
        return request.client.host
    return ""


@router.post("/ask")
async def ask(
    payload: AssistantAskReq,
    request: Request,
    user_id: int = Depends(auth_handler.auth_access_dependency),
):
    client_ip = _extract_client_ip(request)
    # 仅注入真实公网 IP；内网/回环地址（如本地开发 127.0.0.1）不传，由定位工具走兜底
    effective_ip = client_ip if _is_public_ip(client_ip) else ""
    try:
        # 只传本轮提问：历史上下文由 checkpointer 按 thread_id 自动带来，
        # payload.history 已废弃（保留字段仅为兼容未更新的前端）。
        reply = await ask_assistant(
            payload.message, client_ip=effective_ip, user_id=user_id
        )
    except Exception as e:
        # 记完整 traceback，而不是只把 str(e) 塞进 detail：
        # 上游（如 langchain 的旧 tongyi 适配层）常把真实错误包装得面目全非
        # （实例：DashScope 返回 404「Model not exist」却被抛成 KeyError: 'request'），
        # 没有 traceback 几乎无法定位。
        logger.exception("AI 服务调用失败 | user_id=%s | client_ip=%s", user_id, client_ip)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI 服务暂时不可用：{type(e).__name__}: {e}",
        ) from e
    if not reply:
        logger.warning("AI 未返回有效内容 | user_id=%s | client_ip=%s", user_id, client_ip)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI 未返回有效内容，请稍后再试",
        )
    return {"reply": reply}


@router.get("/conversation")
async def get_my_conversation(
    user_id: int = Depends(auth_handler.auth_access_dependency),
):
    """读取当前用户的可展示对话历史。

    数据来源是 LangGraph 的 checkpoint 快照：过滤掉 ReAct 的中间过程
    （工具调用与工具返回）、以及注入的 system 上下文，只留 user / ai 两种角色，
    前端可直接渲染。首次访问时会自动建立会话索引。
    """
    try:
        messages = await get_conversation(user_id)
    except Exception as e:
        logger.exception("读取会话历史失败 | user_id=%s", user_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"会话历史读取失败：{type(e).__name__}: {e}",
        ) from e
    return {"messages": messages}


@router.delete("/conversation")
async def reset_my_conversation(
    user_id: int = Depends(auth_handler.auth_access_dependency),
):
    """重置会话：删除该用户的 checkpoint 快照与会话索引。

    下次进入助手页或提问时会自动分配新的 thread_id，历史从空白开始。
    幂等：本来就没有会话时返回 {"reset": false}，不视为错误。
    """
    try:
        reset = await reset_conversation(user_id)
    except Exception as e:
        logger.exception("重置会话失败 | user_id=%s", user_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"会话重置失败：{type(e).__name__}: {e}",
        ) from e
    return {"reset": reset}
