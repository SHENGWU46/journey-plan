<template>
  <view class="new-page">
    <!-- 头部 -->
    <view class="head">
      <view class="back" @click="onBack">
        <!-- Lucide 官方 chevron-left（lucide-static v1.41.0，ISC 许可），path 为官方原始数据 -->
        <AppIcon name="chevron-left" color="#1C1917" size="22px" />
      </view>
      <view class="head-main">
        <text class="step-hint">STEP {{ step + 1 }} / 2</text>
        <text class="head-title">{{ stepTitle }}</text>
      </view>
    </view>

    <!-- 步骤条 -->
    <StepIndicator :current="step" :total="2" />

    <scroll-view class="scroll" scroll-y>
    <!-- ============ STEP 1：计划信息（FR-WZ-01~05） ============ -->
    <view v-if="step === 0" class="step">
      <!-- 旅程名称 -->
      <view class="field">
        <text class="field-label">旅程名称</text>
        <view class="field-box">
          <AppIcon name="edit" color="#A16207" :size="32" />
          <input
            class="field-input"
            v-model="form.name"
            maxlength="20"
            placeholder="例如：京都秋日漫游"
            placeholder-style="color:#78716C"
            @input="errors.name = ''"
          />
        </view>
        <text v-if="errors.name" class="err">{{ errors.name }}</text>
        <text v-else class="hint">1-20 个字符，必填</text>
      </view>

      <!-- 出发地：查城际车次的起点，选填 -->
      <view class="field">
        <text class="field-label">出发地</text>
        <view class="field-box">
          <AppIcon name="pin" color="#A16207" :size="32" />
          <input
            class="field-input"
            v-model="form.origin"
            maxlength="40"
            placeholder="从哪里出发？例如：成都"
            placeholder-style="color:#78716C"
          />
        </view>
        <text class="hint">用于查询出发车次，可稍后填写</text>
      </view>

      <!-- 目的地 -->
      <view class="field">
        <text class="field-label">目的地</text>
        <view class="field-box">
          <AppIcon name="pin" color="#A16207" :size="32" />
          <input
            class="field-input"
            v-model="form.destination"
            maxlength="40"
            placeholder="想去哪里？"
            placeholder-style="color:#78716C"
            @input="errors.destination = ''"
          />
        </view>
        <text v-if="errors.destination" class="err">{{ errors.destination }}</text>
      </view>

      <!-- 往返日期 -->
      <view class="field">
        <text class="field-label">往返日期</text>
        <view class="field-row">
          <view class="field-box field-box--half">
            <AppIcon name="calendar" color="#78716C" :size="32" />
            <picker mode="date" :value="form.depart_date" @change="onDepart">
              <view class="picker" :class="{ 'picker--empty': !form.depart_date }">
                {{ form.depart_date || '出发日期' }}
              </view>
            </picker>
          </view>
          <view class="field-box field-box--half">
            <AppIcon name="calendar" color="#78716C" :size="32" />
            <picker mode="date" :value="form.return_date" @change="onReturn">
              <view class="picker" :class="{ 'picker--empty': !form.return_date }">
                {{ form.return_date || '返回日期' }}
              </view>
            </picker>
          </view>
        </view>
        <text v-if="errors.dates" class="err">{{ errors.dates }}</text>
        <text v-else-if="totalDays" class="hint">共 {{ totalDays }} 天</text>
      </view>

      <!-- 同行人数 -->
      <view class="field">
        <text class="field-label">同行人数</text>
        <view class="stepper">
          <view class="step-btn" @click="changePeople(-1)" aria-label="减少">
            <text class="step-btn-text">−</text>
          </view>
          <text class="step-num">{{ form.people_count }} 人</text>
          <view class="step-btn" @click="changePeople(1)" aria-label="增加">
            <text class="step-btn-text">+</text>
          </view>
        </view>
        <text v-if="errors.people" class="err">{{ errors.people }}</text>
      </view>

      <!-- 总预算 -->
      <view class="field">
        <text class="field-label">总预算（元）</text>
        <view class="field-box">
          <AppIcon name="currency" color="#A16207" :size="32" />
          <input
            class="field-input"
            v-model="form.total_budget"
            type="digit"
            maxlength="9"
            placeholder="预计总花费，如 15000"
            placeholder-style="color:#78716C"
          />
        </view>
      </view>

      <view class="spacer"></view>
      <view class="next-btn" @click="nextFromInfo">
        <text class="next-text">下一步：生成每日计划</text>
        <text class="next-arrow">›</text>
      </view>
    </view>

    <!-- ============ STEP 2：每日计划（本期占位，下一步实现） ============ -->
    <view v-else class="step">
      <view class="cover">
        <text class="cover-tag">JOURNEY PLAN · 总计划</text>
        <text class="cover-name">{{ form.name || '未命名旅程' }}</text>
        <view class="cover-grid">
          <view class="cover-cell">
            <text class="cover-cell-label">时间</text>
            <text class="cover-cell-value">{{ dateRange }}</text>
          </view>
          <view class="cover-cell">
            <text class="cover-cell-label">人数</text>
            <text class="cover-cell-value">{{ form.people_count }} 人</text>
          </view>
          <view class="cover-cell">
            <text class="cover-cell-label">天数</text>
            <text class="cover-cell-value">{{ totalDays || '-' }} 天</text>
          </view>
          <view class="cover-cell">
            <text class="cover-cell-label">预算</text>
            <text class="cover-cell-value">{{ form.total_budget ? form.total_budget + ' 元' : '未填' }}</text>
          </view>
        </view>
      </view>

      <!-- 往返交通：去程 / 返程各一张整行卡片，点击开弹窗选车次 -->
      <view class="trip-list">
        <view
          v-for="leg in ['outbound', 'inbound']"
          :key="leg"
          class="trip-card"
          :class="{ 'trip-card--picked': tripOf(leg) }"
          @click="openTripPicker(leg)"
        >
          <view class="trip-head">
            <text class="trip-label">{{ leg === 'outbound' ? '去程' : '返程' }}</text>
            <text class="trip-date">{{ leg === 'outbound' ? dateShort(form.depart_date) : dateShort(form.return_date) }}</text>
            <text v-if="tripOf(leg)" class="trip-change">更换 ›</text>
          </view>

          <!-- 已选：直接用车次票面（与弹窗列表同一套布局） -->
          <TripTicket v-if="tripOf(leg)" :trip="tripOf(leg)" />

          <!-- 未选：起终点 + 选择入口 -->
          <view v-else class="trip-empty">
            <view class="trip-empty-main">
              <text class="trip-route">
                {{ leg === 'outbound' ? (form.origin || '出发地') : (form.destination || '目的地') }}
                → {{ leg === 'outbound' ? (form.destination || '目的地') : (form.origin || '出发地') }}
              </text>
              <text class="trip-hint">点击选择车次 ›</text>
            </view>
            <view class="trip-icon">
              <AppIcon name="train" color="#A16207" :size="52" />
            </view>
          </view>
        </view>
      </view>

      <!-- 一键为全部天数生成推荐 -->
      <view class="ghost-btn" :class="{ 'ghost-btn--busy': generating }" @click="generateAll">
        <AppIcon name="sparkle" color="#1C1917" size="16px" />
        <text class="ghost-btn-text">{{ generating ? (genProgress || '正在生成…') : 'AI 一键推荐全部景点' }}</text>
      </view>

      <!-- 每日计划列表 -->
      <view class="days-head">
        <text class="days-title">每日计划</text>
        <text class="days-progress">{{ doneDayCount }} / {{ dayList.length }} 天已安排</text>
      </view>
      <view class="day-list">
        <view v-for="d in dayList" :key="d.index" class="day-card" @click="openDay(d)">
          <view class="day-main">
            <text class="day-title">第 {{ d.index }} 天 · {{ d.date.slice(5) }}</text>
            <text class="day-sub">{{ daySummary(d) }}</text>
          </view>
          <text class="day-badge" :class="{ 'day-badge--done': savedMap[d.index] && (savedMap[d.index].attractions || []).length > 0 }">
            {{ savedMap[d.index] && (savedMap[d.index].attractions || []).length > 0 ? '已安排' : '待推荐' }}
          </text>
        </view>
        <view v-if="!dayList.length" class="day-empty">
          <text class="day-empty-text">请先在 STEP 1 填写往返日期</text>
        </view>
      </view>

      <view class="spacer"></view>
      <view class="next-btn" @click="finishPlan">
        <text class="next-text">完成计划</text>
      </view>
    </view>
    </scroll-view>

    <!-- 车次选择弹窗（半屏） -->
    <view v-if="picker.visible" class="picker-mask" @click="closePicker">
      <view class="picker-sheet" @click.stop>
        <view class="picker-head">
          <view class="picker-head-left">
            <text class="picker-title">{{ picker.from }} → {{ picker.to }}</text>
            <text class="picker-sub">{{ picker.date }}{{ picker.items.length ? ' · ' + picker.items.length + ' 趟' : '' }}</text>
          </view>
          <text class="picker-close" @click="closePicker">关闭</text>
        </view>

        <scroll-view class="picker-body" :style="{ height: pickerBodyHeight }" scroll-y>
          <view v-if="picker.loading" class="picker-tip">正在查询车次…</view>
          <view v-else-if="picker.error" class="picker-tip picker-tip--err">{{ picker.error }}</view>
          <view v-else-if="!picker.items.length" class="picker-tip">当天没有查到直达车次</view>

          <view
            v-for="(t, i) in picker.items"
            :key="t.train_no + '-' + t.depart_time + '-' + i"
            class="train-card"
            @click="chooseTrip(t)"
          >
            <TripTicket :trip="t" />
          </view>
        </scroll-view>
      </view>
    </view>
  </view>
</template>

<script setup>
// 新建旅程（原型 §制定计划）：STEP 1 计划信息（名称/目的地/往返日期/同行人数） → STEP 2 每日计划。
// 本期实现到 STEP 1（含完整校验与进入 STEP 2 的入口）；STEP 2 暂为占位封面。
// 数据流：新建时先 POST /plans 创建草稿拿 planId，其余字段通过 PATCH /plans/{id} 提交；
//        从「继续编辑」进入时 planId 已存在，改用 GET /plans/{id} 拉取详情回填表单。
// 注意：onLoad 是 uni-app 页面生命周期，必须从 @dcloudio/uni-app 导入，
// 不能从 'vue' 导入（Vue 无此导出，会导致本页模块加载失败、页面打不开）。
import { ref, reactive, computed } from 'vue'
import AppIcon from '@/components/AppIcon.vue'
import TripTicket from '@/components/TripTicket.vue'
import { onLoad, onShow, onHide, onUnload } from '@dcloudio/uni-app'
import StepIndicator from '@/components/StepIndicator.vue'
import { createPlan, updatePlan, getPlan, getDailyPlans, getPlanTrains } from '@/api/plan.js'
import {
  startGenerateAll,
  getState as getTaskState,
  bind as bindTask
} from '@/utils/generation-task.js'

const step = ref(0) // 0 = STEP1 计划信息, 1 = STEP2 每日计划总览
const planId = ref(null)

const errors = reactive({ name: '', destination: '', dates: '', people: '' })

const form = reactive({
  name: '',
  origin: '',          // 出发地：查城际车次需要，可稍后补填
  destination: '',
  depart_date: '',
  return_date: '',
  people_count: 2,
  total_budget: ''
})

const MAX_DAYS = 14
const MIN_PEOPLE = 1
const MAX_PEOPLE = 10

const stepTitle = computed(() => ['计划信息', '每日计划'][step.value])

// 天数自动计算（往返均选且返回≥出发时有效）
const totalDays = computed(() => {
  if (!form.depart_date || !form.return_date) return 0
  const a = new Date(form.depart_date)
  const b = new Date(form.return_date)
  if (isNaN(a) || isNaN(b) || b < a) return 0
  return Math.round((b - a) / 86400000) + 1
})

const dateRange = computed(() => {
  if (!form.depart_date || !form.return_date) return '—'
  return form.depart_date.slice(5) + ' – ' + form.return_date.slice(5)
})

// ---------------- 每日计划（STEP 2 总览） ----------------
const savedDays = ref([])
// 生成进度来自模块级任务，不再由本页持有（切页不打断生成）
const generating = ref(false)
const genProgress = ref('')
let unbindTask = null   // 任务订阅的注销函数

// ---------------- 往返车次 ----------------
// 选中的车次落库在 plans.outbound_trip / inbound_trip（后端存 JSON 文本）
const outboundTrip = ref(null)
const inboundTrip = ref(null)
const picker = reactive({
  visible: false,
  leg: 'outbound',
  loading: false,
  error: '',
  items: [],
  from: '',
  to: '',
  date: ''
})

function tripOf(leg) {
  return leg === 'outbound' ? outboundTrip.value : inboundTrip.value
}

function dateShort(value) {
  return value ? String(value).slice(5) : ''
}

// 弹窗列表高度按条数自适应：2 条车次时用 58vh 会留一大片空白，
// 但 scroll-view 又必须给确定高度才能滚（见下方 .picker-body 注释）。
// 实测单张车次卡约 17vh（高度由 rpx 决定，换屏也会跟着变），故 8 + n*17，封顶 58vh。
const pickerBodyHeight = computed(() => {
  const n = picker.items.length
  if (!n) return '26vh'          // 加载中 / 空态 / 错误
  const vh = Math.min(58, Math.max(30, 8 + n * 17))
  return vh + 'vh'
})

async function openTripPicker(leg) {
  if (planId.value == null) {
    uni.showToast({ title: '请先完成计划信息', icon: 'none' })
    return
  }
  if (!form.origin.trim() || !form.destination.trim()) {
    uni.showToast({ title: '请先填写出发地和目的地', icon: 'none' })
    return
  }
  const date = leg === 'outbound' ? form.depart_date : form.return_date
  if (!date) {
    uni.showToast({ title: '请先选择往返日期', icon: 'none' })
    return
  }

  picker.leg = leg
  picker.visible = true
  picker.loading = true
  picker.error = ''
  picker.items = []
  picker.from = leg === 'outbound' ? form.origin.trim() : form.destination.trim()
  picker.to = leg === 'outbound' ? form.destination.trim() : form.origin.trim()
  picker.date = date

  try {
    const res = await getPlanTrains(planId.value, leg)
    picker.items = res.items || []
    if (res.from_station) picker.from = res.from_station
    if (res.to_station) picker.to = res.to_station
  } catch (err) {
    picker.error = (err && err.message) || '车次查询失败'
  } finally {
    picker.loading = false
  }
}

function closePicker() {
  picker.visible = false
}

async function chooseTrip(t) {
  const leg = picker.leg
  const payload = leg === 'outbound' ? { outbound_trip: t } : { inbound_trip: t }
  try {
    const saved = await updatePlan(planId.value, payload)
    // 用后端回读的对象，保证与库内一致
    if (leg === 'outbound') outboundTrip.value = (saved && saved.outbound_trip) || t
    else inboundTrip.value = (saved && saved.inbound_trip) || t
    closePicker()
    uni.showToast({ title: '已选择 ' + t.train_no, icon: 'success' })
  } catch (err) {
    uni.showToast({ title: (err && err.message) || '保存失败', icon: 'none' })
  }
}

function applyTaskState(s) {
  generating.value = s.status === 'running'
  genProgress.value = s.status === 'running' ? (s.message || '') : ''
  // 任务完成/失败时刷新已保存天数（页面若已销毁，onShow 回来也会再刷一次）
  if (s.status === 'done' || s.status === 'failed') loadDays()
}

// 由往返日期展开出每天（第 1 天起），日期串用于调用 agent 接口
const dayList = computed(() => {
  if (!form.depart_date || !form.return_date || totalDays.value <= 0) return []
  const start = new Date(form.depart_date + 'T00:00:00')
  const list = []
  for (let i = 0; i < totalDays.value; i++) {
    const d = new Date(start.getTime() + i * 86400000)
    const mm = String(d.getMonth() + 1).padStart(2, '0')
    const dd = String(d.getDate()).padStart(2, '0')
    list.push({ index: i + 1, date: `${d.getFullYear()}-${mm}-${dd}` })
  }
  return list
})

// day_index → 已保存的单日计划，便于卡片读取状态
const savedMap = computed(() => {
  const m = {}
  savedDays.value.forEach(d => { m[d.day_index] = d })
  return m
})
const doneDayCount = computed(
  () => savedDays.value.filter(d => (d.attractions || []).length > 0).length
)

function daySummary(d) {
  const s = savedMap.value[d.index]
  if (!s) return '点击安排当天的景点与路线'
  const n = (s.attractions || []).length
  const w = s.weather || ''
  if (n) return w ? `${w} · 已选 ${n} 个景点` : `已选 ${n} 个景点`
  return w || '已保存'
}

async function loadDays() {
  if (planId.value == null) return
  try {
    const res = await getDailyPlans(planId.value)
    savedDays.value = res.items || []
  } catch (err) {
    console.error('[plan-new] 加载每日计划失败', err)
  }
}

function openDay(d) {
  uni.navigateTo({
    url: `/pages/day-plan/day-plan?planId=${planId.value}&day=${d.index}&date=${d.date}`
  })
}

// 一键为全部天数生成推荐：逐天调用 agent 接口并直接落库，
// 之后仍可进入单日详情页增删景点（生成结果作为当天的初始路线）。
function generateAll() {
  if (planId.value == null) {
    uni.showToast({ title: '请先完成计划信息', icon: 'none' })
    return
  }
  if (!dayList.value.length) {
    uni.showToast({ title: '请先填写往返日期', icon: 'none' })
    return
  }
  // 启动模块级任务：任务在页面外继续跑，本页只订阅进度。
  const s = startGenerateAll(planId.value, dayList.value.map(d => ({ index: d.index, date: d.date })))
  if (s.error) {
    uni.showToast({ title: s.error, icon: 'none' })
    return
  }
  applyTaskState(s)
}

onLoad((opts) => {
  if (opts && opts.id) {
    // 继续编辑草稿：记住 id 后拉取详情回填表单（后端 GET /plans/{id} 已实现）
    planId.value = Number(opts.id)
    loadDraft(planId.value)
  }
})

onShow(() => {
  // 从单日详情页/其它页面返回：刷新总览 + 重新订阅生成任务进度。
  // 关键：只注销旧订阅、重新绑定，绝不取消任务——任务在模块级继续跑。
  if (unbindTask) { unbindTask(); unbindTask = null }
  unbindTask = bindTask((s) => {
    // 只接收本计划的任务状态，避免其它计划的残留状态串到本页
    if (s.planId != null && planId.value != null && s.planId !== planId.value) return
    applyTaskState(s)
  })
  if (step.value === 1 && planId.value != null) loadDays()
})

onHide(() => {
  // 切走页面：只注销 UI 订阅，不碰任务本身
  if (unbindTask) { unbindTask(); unbindTask = null }
})

onUnload(() => {
  // 页面销毁：同样只注销订阅。任务继续在后台完成并落库。
  if (unbindTask) { unbindTask(); unbindTask = null }
})

// 草稿回填：GET /plans/{id} → 表单字段。
// 后端 PlanOut 约定（app/schemas/plan.py）：
//   destination/depart_date/return_date/people_count 草稿时为 null；
//   total_budget 为 int 且草稿默认 0，0 与「未填」等价，故回填为空串；
//   日期序列化为 YYYY-MM-DD，正好是 date picker 需要的格式。
// 若第一步信息已填（有往返日期），直接进入 STEP2 每日计划总览，
// 让日期卡片立即可见可点（否则默认落在 STEP1，易被误以为「每日计划进不去」）。
async function loadDraft(id) {
  try {
    const p = await getPlan(id)
    form.name = p.name || ''
    form.origin = p.origin || ''
    form.destination = p.destination || ''
    form.depart_date = p.depart_date || ''
    form.return_date = p.return_date || ''
    form.people_count = p.people_count != null ? p.people_count : 2
    form.total_budget = p.total_budget ? String(p.total_budget) : ''
    // 已选车次回填（后端 PlanOut 已把 JSON 文本反序列化成对象）
    outboundTrip.value = p.outbound_trip || null
    inboundTrip.value = p.inbound_trip || null

    if (form.depart_date && form.return_date && totalDays.value > 0) {
      step.value = 1
      loadDays()
    }
  } catch (err) {
    // 提示由 request.js 统一弹出（含后端 detail，如「计划不存在」），此处仅兜底记录
    console.error('[plan-new] 加载草稿失败', id, err)
  }
}

function onDepart(e) {
  form.depart_date = e.detail.value
  errors.dates = ''
}
function onReturn(e) {
  form.return_date = e.detail.value
  errors.dates = ''
}

function changePeople(delta) {
  form.people_count = Math.min(MAX_PEOPLE, Math.max(MIN_PEOPLE, form.people_count + delta))
}

// STEP1 校验（FR-WZ-01~05）
function validate() {
  errors.name = ''
  errors.destination = ''
  errors.dates = ''
  errors.people = ''
  let ok = true

  const name = form.name.trim()
  if (name.length < 1 || name.length > 20) {
    errors.name = '名称需 1-20 个字符'
    ok = false
  }
  if (!form.destination.trim()) {
    errors.destination = '请填写目的地'
    ok = false
  }
  if (!form.depart_date || !form.return_date) {
    errors.dates = '请选择往返日期'
    ok = false
  } else if (new Date(form.return_date) < new Date(form.depart_date)) {
    errors.dates = '返回日期需不早于出发日期'
    ok = false
  } else if (totalDays.value > MAX_DAYS) {
    errors.dates = `暂支持最长 ${MAX_DAYS} 天行程`
    ok = false
  }
  if (form.people_count < MIN_PEOPLE) {
    errors.people = `人数至少 ${MIN_PEOPLE} 人`
    ok = false
  }
  return ok
}

async function nextFromInfo() {
  if (!validate()) return
  try {
    if (planId.value == null) {
      const created = await createPlan({ name: form.name.trim() })
      planId.value = created.id
    }
    if (planId.value != null) {
      // 失败不再静默吞掉：数据存不进去时，草稿回填出来就是空的，必须让用户看见原因
      await updatePlan(planId.value, {
        name: form.name.trim(),
        origin: form.origin.trim(),
        destination: form.destination.trim(),
        depart_date: form.depart_date,
        return_date: form.return_date,
        people_count: Number(form.people_count),
        total_budget: form.total_budget ? Number(form.total_budget) : null,
        total_days: totalDays.value
      }).catch(err => {
        console.error('[plan-new] 保存计划信息失败', err)
        uni.showToast({ title: (err && err.message) || '信息保存失败', icon: 'none' })
      })
    }
    step.value = 1
    loadDays()
  } catch (err) {
    uni.showToast({ title: (err && err.message) || '创建失败', icon: 'none' })
  }
}

// 完成计划：PATCH completed=true，成功后返回列表页（plans 页 onShow 会自动刷新列表）。
// 后端 PlanPatch 支持 completed 字段（app/schemas/plan.py）。
async function finishPlan() {
  if (planId.value == null) {
    uni.showToast({ title: '计划尚未创建', icon: 'none' })
    return
  }
  try {
    await updatePlan(planId.value, { completed: true })
    uni.showToast({ title: '计划已完成', icon: 'success' })
    setTimeout(() => uni.reLaunch({ url: '/pages/plans/plans' }), 500)
  } catch (err) {
    uni.showToast({ title: (err && err.message) || '完成失败', icon: 'none' })
  }
}

function onBack() {
  if (step.value === 0) {
    uni.navigateBack({ fail() { uni.reLaunch({ url: '/pages/plans/plans' }) } })
  } else {
    step.value -= 1
  }
}
</script>

<style lang="scss" scoped>
.new-page {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: $jp-bg;
  padding: 32rpx;
  /* 原用 env(safe-area-inset-top)，在 Android 上恒为 0；改用 uni-app 内置变量（App 端为真实状态栏高度） */
  padding-top: calc(32rpx + var(--status-bar-height));
  box-sizing: border-box;

  & * {
    box-sizing: border-box;
  }
}

.scroll {
  flex: 1 1 auto;
  min-height: 0;
}

.head {
  display: flex;
  align-items: center;
  margin-bottom: 28rpx;
}
.back {
  width: 48rpx;
  height: 48rpx;
  margin-right: 16rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.head-main {
  display: flex;
  flex-direction: column;
}
.step-hint {
  font-size: 22rpx;
  font-weight: 600;
  letter-spacing: 2rpx;
  color: $jp-muted-fg;
}
.head-title {
  font-family: $jp-font-heading;
  font-size: 38rpx;
  font-weight: 700;
  color: $jp-fg;
  margin-top: 4rpx;
}

.step {
  margin-top: 32rpx;
}
.field {
  margin-bottom: 28rpx;
}
.field-row {
  display: flex;
  gap: 20rpx;
}
.field-label {
  display: block;
  font-size: 26rpx;
  font-weight: 600;
  color: $jp-muted-fg;
  margin-bottom: 12rpx;
}
.field-box {
  display: flex;
  align-items: center;
  gap: 16rpx;
  height: 88rpx;
  padding: 0 24rpx;
  background: $jp-card;
  border: 2rpx solid $jp-border;
  border-radius: $jp-radius-sm;
  transition: border-color .18s ease;

  &:focus-within {
    border-color: $jp-primary;
  }
  &--half {
    flex: 1;
  }
}
.field-input {
  flex: 1;
  min-width: 0;
  background: transparent;
  font-size: 28rpx;
  color: $jp-fg;
}
.picker {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  font-size: 28rpx;
  color: $jp-fg;

  &--empty {
    color: $jp-muted-fg;
  }
}

.hint {
  display: block;
  font-size: 22rpx;
  color: $jp-muted-fg;
  margin-top: 12rpx;
}
.err {
  display: block;
  font-size: 22rpx;
  color: $jp-danger;
  margin-top: 12rpx;
}

/* 人数步进器 */
.stepper {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 88rpx;
  padding: 0 8rpx;
  background: $jp-card;
  border: 2rpx solid $jp-border;
  border-radius: $jp-radius-sm;
}
.step-btn {
  width: 64rpx;
  height: 64rpx;
  border-radius: 9999rpx;
  background: $jp-muted;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.step-btn-text {
  font-size: 36rpx;
  font-weight: 700;
  color: $jp-deep;
  line-height: 1;
}
.step-num {
  font-size: 28rpx;
  font-weight: 700;
  color: $jp-fg;
}

/* STEP2 封面预览（占位） */
.cover {
  border-radius: $jp-radius;
  padding: 40rpx 32rpx;
  background: $jp-gradient-lemon;
}
.cover-tag {
  font-size: 20rpx;
  letter-spacing: 3rpx;
  color: rgba(28, 25, 23, 0.6);
}
.cover-name {
  display: block;
  font-family: $jp-font-heading;
  font-size: 36rpx;
  font-weight: 700;
  color: $jp-fg;
  margin-top: 8rpx;
}
.cover-grid {
  display: flex;
  gap: 16rpx;
  margin-top: 28rpx;
}
.cover-cell {
  flex: 1;
  background: rgba(0, 0, 0, 0.08);
  border-radius: 16rpx;
  padding: 16rpx 12rpx;
  text-align: center;
}
.cover-cell-label {
  display: block;
  font-size: 20rpx;
  color: rgba(28, 25, 23, 0.6);
}
.cover-cell-value {
  display: block;
  font-size: 24rpx;
  font-weight: 700;
  color: $jp-fg;
  margin-top: 6rpx;
}

/* STEP2 单日操作区 */
.ghost-btn {
  margin-top: 28rpx;
  height: 84rpx;
  border: 2rpx dashed $jp-border;
  border-radius: $jp-radius-pill;
  background: $jp-card;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10rpx;
  cursor: pointer;

  &--busy {
    opacity: 0.7;
  }
}
.ghost-btn-text {
  font-size: 27rpx;
  font-weight: 600;
  color: $jp-fg;
}

.days-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 36rpx;
  margin-bottom: 16rpx;
}
.days-title {
  font-family: $jp-font-heading;
  font-size: 30rpx;
  font-weight: 700;
  color: $jp-fg;
}
.days-progress {
  font-size: 23rpx;
  color: $jp-muted-fg;
}

.day-list {
  display: flex;
  flex-direction: column;
  gap: 16rpx;
}
.day-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 26rpx 28rpx;
  background: $jp-card;
  border: 2rpx solid $jp-border;
  border-radius: $jp-radius;
  cursor: pointer;

  &:active {
    border-color: $jp-deep;
  }
}
.day-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
}
.day-title {
  font-size: 28rpx;
  font-weight: 700;
  color: $jp-fg;
}
.day-sub {
  font-size: 22rpx;
  color: $jp-muted-fg;
  margin-top: 8rpx;
}
.day-badge {
  flex-shrink: 0;
  margin-left: 16rpx;
  font-size: 21rpx;
  font-weight: 600;
  padding: 6rpx 16rpx;
  border-radius: 9999rpx;
  background: transparent;
  border: 2rpx solid $jp-border;
  color: $jp-muted-fg;

  &--done {
    background: $jp-muted;
    border-color: $jp-muted;
    color: $jp-deep;
  }
}
.day-empty {
  padding: 40rpx;
  text-align: center;
}
.day-empty-text {
  font-size: 24rpx;
  color: $jp-muted-fg;
}

/* 底部按钮 */
.spacer {
  height: 48rpx;
}
.next-btn {
  height: 96rpx;
  background: $jp-gradient-lemon;
  border-radius: $jp-radius-pill;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8rpx;
  cursor: pointer;

  &:active {
    opacity: 0.92;
  }
}
.next-text {
  font-size: 30rpx;
  font-weight: 700;
  color: $jp-fg;
}
.next-arrow {
  font-size: 34rpx;
  font-weight: 700;
  color: $jp-fg;
}

/* ---------------- 往返交通卡片 ---------------- */
.trip-list {
  display: flex;
  flex-direction: column;
  gap: 20rpx;
  /* 与上方计划概览卡（.cover）拉开距离，否则两张卡贴在一起 */
  margin-top: 32rpx;
  margin-bottom: 8rpx;
}
.trip-card {
  display: flex;
  flex-direction: column;
  gap: 18rpx;
  padding: 26rpx 30rpx 24rpx;
  background: $jp-card;
  border: 2rpx solid $jp-border;
  border-radius: $jp-radius;
  box-sizing: border-box;

  &--picked {
    border-color: $jp-primary;
  }
}
.trip-head {
  display: flex;
  align-items: baseline;
  gap: 12rpx;
}
.trip-label {
  font-size: 30rpx;
  font-weight: 700;
  color: $jp-fg;
}
.trip-date {
  font-size: 24rpx;
  color: $jp-muted-fg;
}
.trip-change {
  margin-left: auto;
  font-size: 24rpx;
  color: $jp-deep;
}
.trip-empty {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 96rpx;
}
.trip-empty-main {
  display: flex;
  flex-direction: column;
  gap: 10rpx;
}
.trip-route {
  font-size: 26rpx;
  color: $jp-muted-fg;
}
.trip-hint {
  font-size: 24rpx;
  color: $jp-deep;
}
.trip-icon {
  width: 88rpx;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  opacity: 0.5;
}

/* ---------------- 车次选择弹窗 ---------------- */
.picker-mask {
  position: fixed;
  left: 0;
  right: 0;
  top: 0;
  bottom: 0;
  background: rgba(28, 25, 23, 0.45);
  z-index: 90;
  display: flex;
  align-items: flex-end;
}
.picker-sheet {
  width: 100%;
  /* 不固定总高：由 header + body 的固定高度决定。
     若在这里写 height/max-height 再让 body 用 flex:1，
     scroll-view 拿不到确定高度，滚轮/触摸都滚不动（实测）。 */
  background: $jp-bg;
  border-radius: $jp-radius $jp-radius 0 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding-bottom: env(safe-area-inset-bottom);
}
.picker-head {
  flex-shrink: 0;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  padding: 28rpx 32rpx 20rpx;
  border-bottom: 2rpx solid $jp-border;
}
.picker-head-left {
  display: flex;
  flex-direction: column;
  gap: 6rpx;
}
.picker-title {
  font-size: 30rpx;
  font-weight: 700;
  color: $jp-fg;
}
.picker-sub {
  font-size: 24rpx;
  color: $jp-muted-fg;
}
.picker-close {
  font-size: 26rpx;
  color: $jp-muted-fg;
  padding: 4rpx 0 4rpx 20rpx;
}
.picker-body {
  /* 高度由模板上的 :style 动态给（pickerBodyHeight），
     这里不能再写死 height，否则和内联样式打架。
     scroll-view 必须有确定高度才能滚动：不要改成 flex:1 撑。 */
  padding: 20rpx 24rpx 32rpx;
  box-sizing: border-box;
}
.picker-tip {
  padding: 60rpx 0;
  text-align: center;
  font-size: 26rpx;
  color: $jp-muted-fg;

  &--err {
    color: $jp-danger;
    padding: 40rpx 24rpx;
    line-height: 1.6;
  }
}

/* 弹窗里的车次列表项容器（票面内容由 TripTicket 组件负责） */
.train-card {
  background: $jp-card;
  border: 2rpx solid $jp-border;
  border-radius: $jp-radius-sm;
  padding: 24rpx 24rpx 18rpx;
  margin-bottom: 16rpx;
}

</style>
