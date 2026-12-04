<template>
  <!-- 车次票面：布局对齐 12306 官方卡片
       第一行 时间-车次-时间-价格，第二行 站名带「始/终」角标，第三行席别余票。
       弹窗列表项与总览页已选卡片共用同一套结构，避免两处各写一遍。
       MCP 拿不到的字段（静音车厢、经停展开、票价"起"字）一律省略。 -->
  <view class="ticket">
    <view class="tk-main">
      <view class="tk-cell">
        <text class="tk-time">{{ trip.depart_time }}</text>
        <view class="tk-sta">
          <text class="tk-badge">始</text>
          <text class="tk-sta-name">{{ trip.from_station }}</text>
        </view>
      </view>

      <view class="tk-cell tk-cell--mid">
        <text class="tk-no">{{ trip.train_no }}</text>
        <text class="tk-dur">{{ durText }}</text>
      </view>

      <view class="tk-cell">
        <text class="tk-time">{{ trip.arrive_time }}</text>
        <view class="tk-sta">
          <text class="tk-badge tk-badge--to">终</text>
          <text class="tk-sta-name">{{ trip.to_station }}</text>
        </view>
      </view>

      <view class="tk-cell tk-cell--price">
        <text v-if="trip.second_class_price != null" class="tk-price">
          <text class="tk-price-sym">¥</text>{{ priceText }}
        </text>
        <text v-else class="tk-price tk-price--none">—</text>
      </view>
    </view>

    <view v-if="seats.length" class="tk-seats">
      <view v-for="s in seats" :key="s.key" class="tk-seat">
        <text class="tk-seat-label">{{ s.label }}</text>
        <text class="tk-seat-val" :class="{ 'tk-seat-val--none': s.disabled }">{{ s.text }}</text>
      </view>
    </view>
  </view>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  // 一条车次：train_no / from_station / to_station / depart_time / arrive_time /
  // duration / second_class_price / seats
  trip: { type: Object, required: true }
})

// "08:42" → "8小时42分"（对齐 12306 写法）
const durText = computed(() => {
  const raw = String(props.trip.duration || '').trim()
  const m = /^(\d{1,2}):(\d{2})$/.exec(raw)
  if (!m) return raw
  const h = parseInt(m[1], 10)
  const mi = parseInt(m[2], 10)
  if (!h) return mi + '分'
  return mi ? h + '小时' + mi + '分' : h + '小时'
})

// 143.0 → "143"；有小数保留一位
const priceText = computed(() => {
  const n = Number(props.trip.second_class_price)
  if (!isFinite(n)) return '—'
  return Number.isInteger(n) ? String(n) : n.toFixed(1)
})

// 席别顺序与 12306 一致；余票原文可能是 "有" / "无" / 张数 / "候补"
const SEAT_DEFS = [
  { key: 'second_class', label: '二等' },
  { key: 'first_class', label: '一等' },
  { key: 'business', label: '商务' },
  { key: 'no_seat', label: '无座' }
]

const seats = computed(() => {
  const src = (props.trip && props.trip.seats) || {}
  const out = []
  SEAT_DEFS.forEach(def => {
    const raw = src[def.key]
    const val = raw == null ? '' : String(raw).trim()
    if (!val) return
    let text = val
    let disabled = false
    if (/^\d+$/.test(val)) {
      const n = parseInt(val, 10)
      text = n > 0 ? val + '张' : '无'
      disabled = n <= 0
    } else if (val === '无') {
      disabled = true
    }
    out.push({ key: def.key, label: def.label, text, disabled })
  })
  // 兜底：早于「seats 字段」保存的车次只有 availability（有票/候补/无票），
  // 没有分席别明细。此时用二等座的汇总状态补一行；"未知"说明连状态都没有，不显示。
  const avail = props.trip.availability
  if (!out.length && avail && avail !== '未知') {
    out.push({
      key: 'second_class',
      label: '二等',
      text: avail,
      disabled: avail === '无票'
    })
  }
  return out
})
</script>

<style lang="scss" scoped>
.ticket {
  width: 100%;
}
/* 列宽：需要放得下 5 字站名（如「成都龙泉驿」= 角标 + 130rpx 文字），
   150rpx 会挤到换行，故加到 190rpx；三块仍等宽等距。 */
$tk-col: 190rpx;

.tk-main {
  /* 出发 / 车次 / 到达三块**等宽**、间距固定且收紧，价格单独靠右。
     注意：不能用 grid 的 1fr 平分——卡片被拉宽时三块会被摊到很远；
     也不能给中间列 flex:1——会把后两列挤到一起（到达时间与票价粘连）。 */
  display: flex;
  align-items: flex-start;
  gap: 20rpx;
}
.tk-cell {
  display: flex;
  flex-direction: column;
  gap: 10rpx;
  flex: 0 0 $tk-col;
  min-width: 0;

  &--mid {
    align-items: center;
    padding-top: 6rpx;
  }
  &--price {
    flex: 0 0 auto;
    align-items: flex-end;
    margin-left: auto;
    padding-top: 4rpx;
  }
}
.tk-time {
  font-size: 46rpx;
  font-weight: 700;
  color: $jp-fg;
  line-height: 1.1;
  letter-spacing: -0.5rpx;
}
.tk-sta {
  display: flex;
  align-items: center;
  gap: 8rpx;
}
.tk-badge {
  font-size: 18rpx;
  line-height: 1;
  padding: 5rpx 6rpx;
  border-radius: 6rpx;
  background: $jp-deep;
  color: #ffffff;

  &--to {
    background: #3b6d11;
  }
}
.tk-sta-name {
  font-size: 26rpx;
  color: $jp-fg;
  /* 长站名（成都龙泉驿 / 深圳北等）不换行，超出用省略号 */
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
.tk-no {
  font-size: 26rpx;
  color: $jp-muted-fg;
}
.tk-dur {
  font-size: 22rpx;
  color: $jp-muted-fg;
}
.tk-price {
  font-size: 38rpx;
  font-weight: 700;
  color: $jp-deep;
  line-height: 1.1;

  &--none {
    color: $jp-muted-fg;
    font-weight: 400;
  }
}
.tk-price-sym {
  font-size: 26rpx;
  font-weight: 400;
}
.tk-seats {
  display: grid;
  /* 与上方「出发/车次/到达」同宽同距，让席别列与站名列上下对齐 */
  grid-template-columns: $tk-col $tk-col $tk-col 1fr;
  column-gap: 20rpx;
  align-items: center;
  margin-top: 20rpx;
  padding-top: 16rpx;
  border-top: 2rpx solid $jp-border;
}
.tk-seat {
  display: flex;
  align-items: baseline;
  gap: 6rpx;
}
.tk-seat-label {
  font-size: 22rpx;
  color: $jp-muted-fg;
}
.tk-seat-val {
  font-size: 24rpx;
  color: #3b6d11;

  &--none {
    color: $jp-muted-fg;
  }
}
</style>
