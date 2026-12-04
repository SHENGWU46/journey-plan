// 旅行助手接口（对接后端 /assistant/*，由 agents 子项目驱动）。
//
// 会话上下文由后端 checkpointer 按 thread_id 维护：/ask 只需传本轮 message。
// 不要再把 history 重放上去——那会让 messages 在会话 state 里重复堆叠。
import { apiDel, apiGet, apiPost } from './request.js'

/**
 * 向旅行助手提问。
 * 后端契约：POST /assistant/ask { message } → { reply }
 * @param {string} message 本轮提问
 * @returns {Promise<{reply: string}>}
 */
export function askAssistant(message) {
  return apiPost('/assistant/ask', { message })
}

/**
 * 拉取当前用户的服务端对话历史。
 * 后端契约：GET /assistant/conversation → { messages: [{ role: 'user'|'ai', text }] }
 * 已过滤工具调用与内部 system 上下文，可直接渲染；无历史时返回空数组。
 * @returns {Promise<{messages: Array<{role:string, text:string}>}>}
 */
export function getConversation() {
  return apiGet('/assistant/conversation')
}

/**
 * 重置会话：后端删除 checkpoint 快照与会话索引，下次进入自动分配新 thread。
 * 后端契约：DELETE /assistant/conversation → { reset: boolean }
 * @returns {Promise<{reset: boolean}>}
 */
export function resetConversation() {
  return apiDel('/assistant/conversation')
}
