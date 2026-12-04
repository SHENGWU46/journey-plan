/** 单文件改动说明（2026-12-04）见工作区 memory/2026-12-04.md。
 *
 * 生成任务管理器：把「逐天生成」从页面组件里抽出来，放到模块级单例。
 *
 * 为什么需要它：
 *   uni-app 在 App/小程序端，页面销毁时会 abort 该页面发起的未完成 uni.request；
 *   原实现 generateAll() 是页面组件内的方法，用户一切页/返回，任务就从中间断掉。
 *   现在任务循环跑在模块闭包里，只依赖传入的参数（planId/days），
 *   不引用任何页面 ref —— 页面销毁不影响任务继续。
 *
 * 状态与进度也放在模块级：页面 onShow 时调 bind() 读回，即可继续显示进度和结果。
 *
 * 注意：H5 端 XHR 不会被页面切换 abort；App/小程序端由 uni-app 决定。
 * 本模块解决的是「任务不依赖页面」，若框架层强制 abort 请求，需改用后端异步任务方案。
 */
import { generateDailyPlans, saveDailyPlan } from '@/api/plan.js'

const IDLE = 'idle'
const RUNNING = 'running'
const DONE = 'done'
const FAILED = 'failed'

// 模块级状态：与任何页面实例无关
let state = {
  status: IDLE,
  planId: null,
  current: 0,
  total: 0,
  message: '',
  completedDays: [],   // 已成功落库的 day_index
  error: ''
}

// 订阅者：页面在 onShow 时注册，任务进度变化时收到通知
const listeners = new Set()

function emit() {
  // 深拷贝一份快照，避免页面直接改到模块内部状态
  const snapshot = getState()
  listeners.forEach(fn => {
    try { fn(snapshot) } catch (e) { console.error('[gen-task] 订阅回调异常', e) }
  })
}

export function getState() {
  return {
    status: state.status,
    planId: state.planId,
    current: state.current,
    total: state.total,
    message: state.message,
    completedDays: [...state.completedDays],
    error: state.error
  }
}

/** 页面注册/注销监听（onShow 注册、onHide/onUnload 注销，避免泄漏）。 */
export function bind(listener) {
  listeners.add(listener)
  listener(getState())   // 立即推一次当前状态，页面据此恢复 UI
  return () => listeners.delete(listener)
}

export function isRunning() {
  return state.status === RUNNING
}

/**
 * 启动批量生成任务。
 * @param {number} planId
 * @param {Array<{index:number,date:string}>} days 要生成的天列表（由页面展开好后传入）
 * @returns {Object} 当前状态快照
 */
export function startGenerateAll(planId, days) {
  if (state.status === RUNNING) {
    // 已有任务在跑：同一计划直接返回，不同计划拒绝（避免两个任务同时写库）
    if (state.planId === planId) return getState()
    return { ...getState(), error: '已有其它计划正在生成' }
  }

  state = {
    status: RUNNING,
    planId,
    current: 0,
    total: days.length,
    message: `正在生成 1 / ${days.length} 天`,
    completedDays: [],
    error: ''
  }
  emit()

  // 注意：这里不 await，让任务在后台自己跑；调用方页面可以立刻退出。
  run(planId, days)
  return getState()
}

async function run(planId, days) {
  try {
    for (const d of days) {
      // 每天生成后立即落库：中途退出/失败时，已完成天数仍在库里
      const res = await generateDailyPlans(planId, { date: d.date })
      await saveDailyPlan(planId, d.index, {
        date: d.date,
        weather: res.weather || '',
        attractions: res.attractions || []
      })

      if (state.status !== RUNNING || state.planId !== planId) return // 被取消或替换
      state.current += 1
      state.completedDays.push(d.index)
      state.message = `正在生成 ${Math.min(state.current + 1, days.length)} / ${days.length} 天`
      emit()
    }

    state.status = DONE
    state.message = `已生成 ${state.completedDays.length} 天计划`
  } catch (err) {
    state.status = FAILED
    state.error = (err && err.message) || '生成失败'
    state.message = `生成中断：已完成 ${state.completedDays.length} / ${days.length} 天`
  } finally {
    emit()
  }
}

/** 仅用于手动取消（如用户主动清空），正常切页不需要调用。 */
export function cancel() {
  if (state.status !== RUNNING) return
  state.status = IDLE
  state.message = ''
  emit()
}

// ---------------------------------------------------------------- 单日推荐任务
//
// 关键：单日任务**按 (planId, dayIndex) 隔离状态**。
// 早期版本用同一个全局 state，导致用户在 A 天点生成后，切到 B 天也显示"生成中…"，
// 而且 A 天的结果会被 B 天读到 —— 见 2026-12-04 的修复记录。
//
// 但「同一时间只跑一个」是有意保留的：后端 daily_plan_service 用 threading.Lock 串行化
// agent 执行，多个生成请求会在后端排队；而前端 uni.request 默认 60s 超时，
// 排队中的第二个请求很容易超时失败。所以这里限制全局单任务，跨天只提示、不并行。

/** key -> { status, added, weather, message, error } */
const dayStates = new Map()
/** key -> Set<listener> */
const dayListeners = new Map()
/** 当前正在跑的单日任务 key（全局唯一） */
let activeDayKey = null

function keyOf(planId, dayIndex) {
  return `${planId}:${dayIndex}`
}

const EMPTY_DAY = {
  status: IDLE,
  added: [],
  weather: '',
  message: '',
  error: ''
}

/** 读取某天自己的任务状态（永不返回别天的状态）。 */
export function getDayState(planId, dayIndex) {
  const s = dayStates.get(keyOf(planId, dayIndex))
  return s ? { ...s, added: [...(s.added || [])] } : { ...EMPTY_DAY }
}

function emitDay(planId, dayIndex) {
  const set = dayListeners.get(keyOf(planId, dayIndex))
  if (!set || !set.size) return
  const snap = getDayState(planId, dayIndex)
  set.forEach(fn => {
    try { fn(snap) } catch (e) { console.error('[gen-task] 单日订阅回调异常', e) }
  })
}

/**
 * 订阅某一天的生成状态。只收本天状态，不受其它天影响。
 * @returns {Function} 注销函数
 */
export function bindDay(planId, dayIndex, listener) {
  const k = keyOf(planId, dayIndex)
  if (!dayListeners.has(k)) dayListeners.set(k, new Set())
  dayListeners.get(k).add(listener)
  listener(getDayState(planId, dayIndex))   // 立即推一次，页面据此恢复按钮文案
  return () => {
    const set = dayListeners.get(k)
    if (!set) return
    set.delete(listener)
    if (!set.size) dayListeners.delete(k)
  }
}

/**
 * 启动单日推荐（让 AI 推荐当天景点 / 换一批）。
 *
 * @param {Object} p
 * @param {number} p.planId
 * @param {number} p.dayIndex
 * @param {string} p.date
 * @param {string} [p.tourTime]
 * @param {number|null} [p.dailyBudget]
 * @param {Array}  p.existingCards  启动时快照：当前全部候选卡（AI池+手动池+已选路线）
 * @param {Array}  p.selected       启动时快照：已选入路线的景点（顺序即路线顺序）
 * @param {string} [p.weather]      当前天气（有则保留，不被 AI 覆盖）
 */
export function startGenerateDay(p) {
  const k = keyOf(p.planId, p.dayIndex)

  // 同一天重复点：直接返回本天状态
  if (activeDayKey === k) {
    return { ...getDayState(p.planId, p.dayIndex), error: '这一天的景点正在生成中' }
  }
  // 别的天在跑：只提示，不启动（后端串行 + 前端 60s 超时，并行会失败）
  if (activeDayKey) {
    return { ...getDayState(p.planId, p.dayIndex), error: '另一天的景点正在生成，请稍候再试' }
  }
  // 批量生成在跑：也不启动
  if (state.status === RUNNING) {
    return { ...getDayState(p.planId, p.dayIndex), error: '批量生成正在进行，请稍候' }
  }

  activeDayKey = k
  dayStates.set(k, {
    status: RUNNING,
    added: [],
    weather: '',
    message: '正在生成景点推荐…',
    error: ''
  })
  emitDay(p.planId, p.dayIndex)

  // 不 await：任务在模块级继续跑，页面可以立刻退出
  runDay(p)

  return getDayState(p.planId, p.dayIndex)
}

async function runDay(p) {
  const k = keyOf(p.planId, p.dayIndex)
  const patch = (fields) => {
    const cur = dayStates.get(k) || { ...EMPTY_DAY }
    dayStates.set(k, { ...cur, ...fields })
    emitDay(p.planId, p.dayIndex)
  }

  try {
    const res = await generateDailyPlans(p.planId, {
      date: p.date,
      tour_time: p.tourTime || undefined,
      daily_budget: p.dailyBudget != null ? p.dailyBudget : undefined,
      // 换一批：用启动时快照的卡片名，不读页面（页面可能已销毁）
      existing_attractions: (p.existingCards || []).map(x => x.name)
    })

    // 合并池：现有卡（去重）+ 新推荐（去重），保持 AI 池在前
    const seen = new Set()
    const pool = []
    for (const a of [...(p.existingCards || []), ...(res.attractions || [])]) {
      const name = a && a.name ? String(a.name).trim() : ''
      if (!name || seen.has(name)) continue
      seen.add(name)
      pool.push(a)
    }
    const oldNames = new Set((p.existingCards || []).map(x => x && x.name))
    const added = (res.attractions || []).filter(a => a && a.name && !oldNames.has(a.name))

    // 自动落库：候选池 = 合并后的全部卡；路线 = 快照的 selected（不受本次生成影响）
    await saveDailyPlan(p.planId, p.dayIndex, {
      date: p.date,
      weather: p.weather || res.weather || '',
      tour_time: p.tourTime || null,
      daily_budget: p.dailyBudget != null ? p.dailyBudget : null,
      attractions: p.selected || [],
      candidate_cards: pool
    })

    patch({
      status: DONE,
      added,
      weather: p.weather || res.weather || '',
      message: `新增 ${added.length} 个景点`,
      error: ''
    })
  } catch (err) {
    patch({
      status: FAILED,
      message: (err && err.message) || '推荐失败',
      error: (err && err.message) || '推荐失败'
    })
  } finally {
    if (activeDayKey === k) activeDayKey = null
    emitDay(p.planId, p.dayIndex)
  }
}
