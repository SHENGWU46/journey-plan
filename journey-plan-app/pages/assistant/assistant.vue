<template>
  <view class="assistant-page">
    <!-- 页面背景：顶部黄色 → 渐变浅灰白 → 白（原型 page-bg） -->
    <view class="page-bg"></view>

    <!-- 内容区（原型：relative / flex column） -->
    <view class="content">
      <!-- 头部：位于黄色部分，深色文字（原型 page-header） -->
      <view class="page-header">
        <view class="head-main">
          <h1 class="head-title">旅行助手</h1>
          <p class="head-desc">结合你的旅行计划给出针对性建议，也可以回答日常旅游问题。</p>
        </view>
        <text v-if="hasConversation" class="head-action" @click="handleClear">清空</text>
      </view>

      <!-- 白色内容卡片（原型 page-sheet） -->
      <view class="page-sheet">
        <!-- 消息区：flex:1 内部滚动（原型 ai-chat） -->
        <scroll-view
          ref="chatRef"
          class="ai-chat"
          scroll-y
          :scroll-top="scrollTop"
          :scroll-with-animation="true"
          :show-scrollbar="false"
        >
          <view
            v-for="(m, i) in messages"
            :key="i"
            class="msg"
            :class="m.role === 'user' ? 'msg--user' : 'msg--ai'"
          >
            <template v-if="m.role === 'ai'">
              <view class="msg-avatar">
                <AppIcon name="sparkles" color="#1C1917" size="14px" />
              </view>
              <view class="bubble bubble--ai">
                <text class="bubble-text">{{ m.text }}</text>
              </view>
            </template>
            <view v-else class="bubble bubble--user">
              <text class="bubble-text">{{ m.text }}</text>
            </view>
          </view>

          <view v-if="thinking || loadingHistory" class="msg msg--ai">
            <view class="msg-avatar">
              <AppIcon name="sparkles" color="#1C1917" size="14px" />
            </view>
            <view class="bubble bubble--ai">
              <view class="typing"><view class="dot"></view><view class="dot"></view><view class="dot"></view></view>
            </view>
          </view>
        </scroll-view>

        <!-- 输入区（原型：sheet 底部，sheet-fade 遮罩） -->
        <view class="input-area">
          <view class="input-bar">
            <input
              class="input"
              v-model="draft"
              :value="draft"
              maxlength="200"
              placeholder="问旅行助手任何问题…"
              placeholder-class="input-ph"
              @confirm="send"
            />
            <view class="send-btn" :class="{ 'send-btn--on': draft.trim() }" @click="send">
              <AppIcon name="send" color="#1C1917" size="16px" />
            </view>
          </view>
          <p class="disclaimer">AI 生成内容仅供参考，出行前请以官方信息为准</p>
        </view>
      </view>
    </view>

    <app-tab-bar current="assistant" />
  </view>
</template>

<script setup>
// 旅行助手（严格参照 docs/journey-plan-prototype.html §PAGE 3 旅行助手）。
// AI 回答走 askAssistant（后端接口）；失败时明确提示，不静默降级成 mock，
// 否则「后端故障」会伪装成「AI 已回答」，演示时无法分辨。
//
// 对话历史存服务端（LangGraph checkpointer）：进页面从 GET /assistant/conversation 拉回，
// 提问只发本轮这一句，历史由后端按 thread_id 自动带出。
import { ref, computed, nextTick, onMounted } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import { askAssistant, getConversation, resetConversation } from '@/api/assistant.js'
import AppTabBar from '@/components/AppTabBar.vue'

const messages = ref([])
const draft = ref('')
const thinking = ref(false)
const loadingHistory = ref(false)
const scrollTop = ref(0)
const chatRef = ref(null)

// 有真实对话才显示「清空」：首屏只有问候语时不出现多余入口
const hasConversation = computed(() => messages.value.some((m) => m.role === 'user'))

function scrollToBottom() {
  // 不用 chatRef.value.scrollHeight：App 端 ref 拿到的是组件实例而非 DOM，
  // 没有 scrollHeight（undefined → NaN，滚动失效）。scroll-top 设为超大值
  // 两端都会自动 clamp 到底部；先置 0 再置大值，保证连续追加时每次都触发滚动。
  scrollTop.value = 0
  nextTick(() => {
    scrollTop.value = 999999
  })
}

function append(role, text) {
  messages.value.push({ role, text })
  scrollToBottom()
}

async function send() {
  const text = draft.value.trim()
  if (!text || thinking.value) return
  draft.value = ''
  append('user', text)
  await reply(text)
}

async function reply(text) {
  thinking.value = true
  try {
    // 只传本轮提问：历史上下文由后端 checkpointer 维护，前端不再重放
    const res = await askAssistant(text)
    if (res && res.reply) {
      append('ai', res.reply)
    } else if (USE_MOCK_FALLBACK) {
      append('ai', mockReply(text))
    } else {
      append('ai', '⚠️ 助手没有返回内容，请稍后重试。')
    }
  } catch (e) {
    // 失败必须看得见：以前这里静默换成 mockReply，会把「后端挂了」伪装成「AI 答了」，
    // 演示时根本分辨不出来。只有显式打开 USE_MOCK_FALLBACK 才走兜底话术。
    if (USE_MOCK_FALLBACK) {
      append('ai', mockReply(text))
    } else {
      const reason = (e && (e.message || e.errMsg)) || '未知错误'
      append('ai', '⚠️ AI 服务暂时不可用：' + reason)
    }
  } finally {
    thinking.value = false
  }
}

// 兜底话术开关：默认关闭。打开后接口失败会用下方 mockReply 的固定文案作答（仅离线调试用）。
const USE_MOCK_FALLBACK = false

function mockReply(text) {
  if (text.includes('天气')) {
    return '10 月是京都的秋天，白天约 20–25°C，早晚偏凉，建议薄外套 + 舒适步行鞋。遇降雨可换室内方案：京都国立博物馆、锦市场、高岛屋，或雨中漫步伏见稻荷。'
  }
  if (text.includes('预算') || text.includes('分配')) {
    return '建议预算分配：住宿 35%、餐饮 25%、交通 15%、景点门票 10%、购物与机动 15%。若有温泉或米其林安排，提前 3 天确认并预留浮动额度。'
  }
  if (text.includes('生成') || text.includes('行程')) {
    return '好的，已为你生成 3 天东京建议：D1 浅草寺+晴空塔+秋叶原；D2 明治神宫+涩谷+表参道；D3 筑地市场+银座+台场。需要补充每日路线、预算和餐厅吗？'
  }
  if (text.includes('雨天') || text.includes('下雨')) {
    return '遇降雨可换室内方案：京都国立博物馆、锦市场、高岛屋，或雨中漫步伏见稻荷。需要我把备选写进具体某天的计划备注吗？'
  }
  if (text.includes('赶') || text.includes('节奏') || text.includes('建议')) {
    return '结合你的计划：第 3 天（岚山竹林 → 天龙寺 → 渡月桥）全程步行约 5km，节奏轻松。当天预算 ¥560，天气晴 25°C，建议 9 点前到竹林避开人流，中午在渡月桥附近用餐。整体不赶，可以把傍晚空出来加一个野宫神社。'
  }
  return '收到。请告诉我更关注哪方面：交通接驳、景点预约、餐饮推荐，还是天气与备选方案？我可以帮你更新对应日期的计划。'
}

// 进入助手页的开场问候语（仅在服务端没有历史时使用）
function greet() {
  append('ai', '你好，我是你的旅行助手。我可以帮你推荐目的地、规划每日行程、查天气与预算，或对现有计划给出优化建议。想从哪里开始？')
}

// 进页面先拉服务端历史：有历史就直接渲染，没有才显示问候语。
// 拉取失败不阻塞对话——降级成问候语，原因留在控制台。
async function loadHistory() {
  loadingHistory.value = true
  try {
    const res = await getConversation()
    const list = (res && res.messages) || []
    if (list.length) {
      messages.value = list
      nextTick(() => scrollToBottom())
    } else {
      greet()
    }
  } catch (e) {
    console.warn('[assistant] 拉取会话历史失败：', e)
    greet()
  } finally {
    loadingHistory.value = false
  }
}

// 清空对话：删掉服务端 checkpoint 快照与会话索引，界面回到问候语。
// 用回调包一层而不是直接 await uni.showModal —— 部分平台未 Promise 化，直接 await 拿不到结果。
function confirmDialog(options) {
  return new Promise((resolve) => {
    uni.showModal({
      ...options,
      success: (res) => resolve(Boolean(res.confirm)),
      fail: () => resolve(false),
    })
  })
}

async function handleClear() {
  if (thinking.value || loadingHistory.value) return

  const ok = await confirmDialog({
    title: '清空对话',
    content: '将删除全部对话记录，且不可恢复。',
    confirmText: '清空',
    confirmColor: '#DC2626',
    cancelText: '取消',
  })
  if (!ok) return

  try {
    // 后端删快照 + 删索引，下次进入自动分配新 thread_id
    await resetConversation()
    messages.value = []
    greet()
    uni.showToast({ title: '已清空', icon: 'none' })
  } catch (e) {
    // 失败时不动界面：服务端没删成功却把界面清了，重进页面历史又冒出来，比直接报错更让人困惑
    console.warn('[assistant] 清空会话失败：', e)
    uni.showToast({ title: '清空失败，请稍后重试', icon: 'none' })
  }
}

onMounted(loadHistory)
</script>

<style lang="scss" scoped>
.assistant-page {
  position: relative;
  height: 100%;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}

/* 页面背景：顶部黄色 → 浅灰白 → 白（原型 page-bg） */
.page-bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  background: linear-gradient(180deg, #FACC15 0%, #FACC15 16.66%, #F4F1EA 40%, #FFFFFF 100%);
}

/* 内容层（原型 content，relative / flex column） */
.content {
  position: relative;
  z-index: 10;
  height: 100%;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}

/* 头部：位于黄色部分（原型 page-header） */
.page-header {
  flex-shrink: 0;
  /* 让出手机状态栏高度（navigationStyle= custom；H5 端该变量为 0，不影响原样式） */
  padding: calc(56rpx + var(--status-bar-height)) 48rpx 24rpx;
  color: #1C1917;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24rpx;
}
.head-main {
  flex: 1;
  min-width: 0;
}
/* 右上角「清空」：小字低对比，不抢标题视觉；padding 撑出可点热区 */
.head-action {
  flex-shrink: 0;
  font-size: 26rpx;
  line-height: 1;
  color: rgba(28, 25, 23, 0.45);
  padding: 12rpx 8rpx;
  margin-top: 10rpx;
  cursor: pointer;

  &:active {
    opacity: 0.55;
  }
}
.head-title {
  font-family: $jp-font-heading;
  font-size: 48rpx;
  font-weight: 700;
  margin-top: 4rpx;
}
.head-desc {
  font-size: 28rpx;
  line-height: 1.5;
  color: rgba(28, 25, 23, 0.7);
  max-width: 560rpx;
  margin-top: 16rpx;
}

/* 白色内容卡片（原型 page-sheet） */
.page-sheet {
  position: relative;
  z-index: 10;
  background: #FFFFFF;
  border-radius: 56rpx 56rpx 0 0;
  box-shadow: 0 12rpx 30rpx -18rpx rgba(28, 25, 23, 0.28);
  margin: 28rpx 28rpx 0;
  padding-bottom: calc(120rpx + env(safe-area-inset-bottom));
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* 消息区（原型 ai-chat） */
.ai-chat {
  flex: 1;
  min-height: 0;
  padding: 32rpx;
  box-sizing: border-box;

  &::-webkit-scrollbar {
    width: 0;
    height: 0;
    display: none;
  }
  scrollbar-width: none;
}

.msg {
  display: flex;
  align-items: flex-start;
  margin-bottom: 24rpx;

  &--user {
    justify-content: flex-end;
  }
  &--ai {
    gap: 16rpx;
  }
}

.msg-avatar {
  width: 56rpx;
  height: 56rpx;
  border-radius: 9999rpx;
  @extend %aurora;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  margin-top: 4rpx;

  .msg--user & {
    display: none;
  }
}

.bubble {
  max-width: 82%;
  padding: 20rpx 28rpx;
  border-radius: 32rpx;
  box-sizing: border-box;

  &--ai {
    background: $jp-card;
    border: 2rpx solid $jp-border;
    border-top-left-radius: 12rpx;
  }
  &--user {
    max-width: 78%;
    background: linear-gradient(to right, #FACC15 0%, #38BDF8 100%);
    border-top-right-radius: 12rpx;
  }
}
.bubble-text {
  font-size: 28rpx;
  line-height: 1.6;
  color: $jp-fg;

  .bubble--user & {
    color: #1C1917;
  }
}

.typing {
  display: flex;
  gap: 8rpx;
  padding: 6rpx 0;
}
.dot {
  width: 12rpx;
  height: 12rpx;
  border-radius: 9999rpx;
  background: $jp-muted-fg;
  animation: blink 1.2s infinite;

  &:nth-child(2) { animation-delay: 0.2s; }
  &:nth-child(3) { animation-delay: 0.4s; }
}
@keyframes blink {
  0%, 80%, 100% { opacity: 0.25; }
  40% { opacity: 1; }
}

/* 输入区（原型 input-area + sheet-fade） */
.input-area {
  flex-shrink: 0;
  padding: 16rpx 32rpx 24rpx;
  background: linear-gradient(to top, #FFFFFF 70%, rgba(255, 255, 255, 0));
}
.input-bar {
  display: flex;
  align-items: center;
  gap: 16rpx;
  background: $jp-card;
  border: 2rpx solid $jp-border;
  border-radius: 32rpx;
  padding: 12rpx 12rpx 12rpx 32rpx;
}
.input {
  flex: 1;
  height: 64rpx;
  background: transparent;
  font-size: 28rpx;
  color: $jp-fg;
}
.input-ph {
  color: $jp-muted-fg;
}
.send-btn {
  width: 72rpx;
  height: 72rpx;
  border-radius: 24rpx;
  @extend %aurora;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}
.disclaimer {
  text-align: center;
  font-size: 20rpx;
  color: $jp-muted-fg;
  margin-top: 12rpx;
}

/* aurora 多色渐变（原型 .aurora） */
%aurora {
  color: #1C1917;
  background:
    radial-gradient(120% 90% at 15% 10%, rgba(250, 204, 21, 0.95) 0%, rgba(250, 204, 21, 0) 55%),
    radial-gradient(110% 80% at 90% 20%, rgba(132, 204, 22, 0.85) 0%, rgba(132, 204, 22, 0) 50%),
    radial-gradient(80% 70% at 60% 100%, rgba(56, 189, 248, 0.7) 0%, rgba(56, 189, 248, 0) 60%),
    linear-gradient(135deg, #FACC15 0%, #FDE047 40%, #A3E635 100%);
  background-size: 200% 200%;
  animation: auroraShift 12s ease-in-out infinite;
}
@keyframes auroraShift {
  0%, 100% { background-position: 0% 50%; }
  50% { background-position: 100% 50%; }
}
@media (prefers-reduced-motion: reduce) {
  %aurora { animation: none; background-size: 100% 100%; }
}
</style>
