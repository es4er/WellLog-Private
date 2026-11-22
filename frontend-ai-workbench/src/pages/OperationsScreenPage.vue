<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  Back,
  FullScreen,
  Refresh,
  Monitor,
  Warning,
  Sunny,
  Moon
} from '@element-plus/icons-vue'
import { useSession } from '../composables/useSession'
import { useOperationsScreen } from '../composables/useOperationsScreen'
import ScreenChart from '../components/operations/ScreenChart.vue'
import WarehouseTopology from '../components/operations/WarehouseTopology.vue'
import './operations-screen.css'

const route = useRoute()
const { activeRoleId, canAccessOperationsScreen } = useSession()
const allowed = computed(() => canAccessOperationsScreen(route.query.demoRole))
const demoRole = computed(() =>
  activeRoleId.value === 'admin' && route.query.demoRole === 'inventory' ? 'inventory' : ''
)
const workspaceTarget = (path) => demoRole.value
  ? { path, query: { demoRole: demoRole.value } }
  : { path }
const {
  snapshot,
  warehouseId,
  range,
  connection,
  statusLabel,
  error,
  refreshing,
  now,
  receivedAt,
  stale,
  refresh
} = useOperationsScreen(allowed, demoRole)
const root = ref(null)
const fullscreen = ref(false)
const notice = ref('')
const theme = ref(
  localStorage.getItem('wms.operations-screen.theme') === 'night'
    ? 'night'
    : 'day'
)
const chartFont = getComputedStyle(document.documentElement).fontFamily
watch(theme, (value) =>
  localStorage.setItem('wms.operations-screen.theme', value)
)
let noticeTimer
const number = (value, digits = 0) =>
  Number(value || 0).toLocaleString('zh-CN', { maximumFractionDigits: digits })
const summary = computed(() => snapshot.value?.summary || {})
const queueMax = computed(() =>
  Math.max(1, ...(snapshot.value?.workQueue || []).map((item) => item.value))
)
const clock = computed(() =>
  new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  }).format(now.value)
)
const calendar = computed(() =>
  new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    weekday: 'long'
  }).format(now.value)
)
const updated = computed(() =>
  receivedAt.value
    ? new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai',
        hour12: false,
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit'
      }).format(receivedAt.value)
    : '等待首次更新'
)
const period = computed(() =>
  snapshot.value
    ? `${snapshot.value.period.startDate.replaceAll('-', '.')} — ${snapshot.value.period.endDate.slice(5).replace('-', '.')}`
    : '正在读取业务周期'
)
const kpis = computed(() => [
  {
    label: '在库物料',
    value: summary.value.itemCount,
    unit: '种',
    tone: 'cyan',
    detail: `${number(summary.value.inventoryRecords)} 条在库记录`
  },
  {
    label: '库位占用率',
    value: summary.value.utilization,
    digits: 1,
    unit: '%',
    tone: 'green',
    detail: `${number(summary.value.occupiedLocations)} / ${number(summary.value.usableLocations)} 个可用库位`
  },
  {
    label: '待完成出库',
    value: summary.value.pendingOutbound,
    unit: '单',
    tone: 'blue',
    detail: `另有 ${number(summary.value.pendingInbound)} 单收货待入库`
  },
  {
    label: '待处理预警',
    value: summary.value.openAlerts,
    unit: '项',
    tone: 'gold',
    detail: `${number(summary.value.pendingInspection)} 项质检任务待处理`
  }
])

const palette = computed(() =>
  theme.value === 'day'
    ? {
        text: '#6c7d75',
        foreground: '#2a3a33',
        legend: '#6c7d75',
        grid: '#edf2ef',
        axis: '#e2eae5',
        tooltip: '#ffffff',
        tooltipBorder: '#d4e2d8',
        inbound: '#4b7a5f',
        outbound: '#7b94a5',
        rankBackground: '#f0f5f2',
        ranks: ['#4b7a5f', '#6e927b', '#8ba896', '#a5b9ac', '#cddbd3'],
        ring: ['#4b7a5f', '#cddbd3', '#9caaa3'],
        ringBorder: '#ffffff'
      }
    : {
        text: '#8ca7bd',
        foreground: '#d5ecf7',
        legend: '#a8bfd0',
        grid: '#162c3d',
        axis: '#223a4c',
        tooltip: '#102536',
        tooltipBorder: '#315368',
        inbound: '#58e5cd',
        outbound: '#659eff',
        rankBackground: '#112b3c',
        ranks: ['#54d7ce', '#5cbdde', '#6e9cf4', '#8e9bdf', '#9eaace'],
        ring: ['#50ddcc', '#2b5880', '#4d4b66'],
        ringBorder: '#0c1a29'
      }
)
const chartBase = computed(() => ({
  animationDurationUpdate: 450,
  textStyle: {
    fontFamily: chartFont,
    color: palette.value.text
  },
  tooltip: {
    trigger: 'axis',
    renderMode: 'richText',
    confine: true,
    backgroundColor: palette.value.tooltip,
    borderColor: palette.value.tooltipBorder,
    textStyle: { color: palette.value.foreground, fontSize: 14 }
  },
  grid: { left: 14, right: 17, bottom: 10, top: 30, containLabel: true }
}))
const trendOption = computed(() => ({
  ...chartBase.value,
  legend: {
    top: 0,
    right: 9,
    itemWidth: 16,
    itemHeight: 3,
    textStyle: { color: palette.value.legend, fontSize: 12 },
    data: ['入库', '出库']
  },
  xAxis: {
    type: 'category',
    boundaryGap: false,
    data: (snapshot.value?.trend || []).map((p) => p.date.slice(5)),
    axisLine: { lineStyle: { color: palette.value.axis } },
    axisTick: { show: false },
    axisLabel: { color: palette.value.text, fontSize: 12, hideOverlap: true }
  },
  yAxis: {
    type: 'value',
    minInterval: 1,
    axisLabel: { color: palette.value.text, fontSize: 12 },
    splitLine: { lineStyle: { color: palette.value.grid, type: 'dashed' } }
  },
  series: ['inbound', 'outbound'].map((key, index) => ({
    name: index ? '出库' : '入库',
    type: 'line',
    smooth: 0.25,
    symbol: 'circle',
    symbolSize: 5,
    showSymbol: false,
    data: (snapshot.value?.trend || []).map((p) => p[key]),
    itemStyle: {
      color: index ? palette.value.outbound : palette.value.inbound
    },
    lineStyle: { width: 2.5 },
    areaStyle: {
      opacity: 0.15,
      color: {
        type: 'linear',
        x: 0,
        y: 0,
        x2: 0,
        y2: 1,
        colorStops: [
          {
            offset: 0,
            color: index ? palette.value.outbound : palette.value.inbound
          },
          { offset: 1, color: 'transparent' }
        ]
      }
    }
  }))
}))
const activityOption = computed(() => ({
  ...chartBase.value,
  grid: { left: 10, right: 32, top: 7, bottom: 0, containLabel: true },
  tooltip: { ...chartBase.value.tooltip, trigger: 'item' },
  xAxis: { type: 'value', show: false, minInterval: 1 },
  yAxis: {
    type: 'category',
    inverse: true,
    data: (snapshot.value?.topItems || []).map((p) => p.name),
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: {
      color: palette.value.foreground,
      fontSize: 14,
      width: 112,
      overflow: 'truncate'
    }
  },
  series: [
    {
      name: '流水笔数',
      type: 'bar',
      barWidth: 10,
      showBackground: true,
      backgroundStyle: { color: palette.value.rankBackground, borderRadius: 5 },
      data: (snapshot.value?.topItems || []).map((p, i) => ({
        value: p.movements,
        itemStyle: {
          color: palette.value.ranks[i],
          borderRadius: 5
        }
      })),
      label: {
        show: true,
        position: 'right',
        color: palette.value.foreground,
        fontSize: 14
      },
      emphasis: { itemStyle: { shadowBlur: 9, shadowColor: '#4ec8ce55' } }
    }
  ]
}))
const capacityOption = computed(() => ({
  ...chartBase.value,
  tooltip: { ...chartBase.value.tooltip, trigger: 'item' },
  series: [
    {
      name: '库位状态',
      type: 'pie',
      center: ['50%', '50%'],
      radius: ['52%', '68%'],
      emphasis: { scale: false },
      avoidLabelOverlap: false,
      labelLine: { show: false },
      label: {
        show: true,
        position: 'center',
        formatter: `${number(summary.value.utilization, 1)}{unit|%}\n{caption|库位占用率}`,
        color: palette.value.foreground,
        fontFamily: chartFont,
        fontSize: 20,
        fontWeight: 500,
        lineHeight: 23,
        rich: {
          unit: {
            color: palette.value.text,
            fontSize: 10,
            padding: [3, 0, 0, 2]
          },
          caption: { color: palette.value.text, fontSize: 10, lineHeight: 18 }
        }
      },
      itemStyle: {
        borderColor: palette.value.ringBorder,
        borderWidth: 3,
        borderRadius: 4
      },
      data: [
        {
          name: '有库存',
          value: summary.value.occupiedLocations || 0,
          itemStyle: { color: palette.value.ring[0] }
        },
        {
          name: '空闲',
          value: Math.max(
            0,
            (summary.value.usableLocations || 0) -
              (summary.value.occupiedLocations || 0)
          ),
          itemStyle: { color: palette.value.ring[1] }
        },
        {
          name: '停用',
          value: summary.value.blockedLocations || 0,
          itemStyle: { color: palette.value.ring[2] }
        }
      ]
    }
  ]
}))
const capacityLegend = computed(() => [
  { label: '有库存', value: summary.value.occupiedLocations, tone: 'cyan' },
  {
    label: '空闲',
    value: Math.max(
      0,
      (summary.value.usableLocations || 0) -
        (summary.value.occupiedLocations || 0)
    ),
    tone: 'blue'
  },
  { label: '停用', value: summary.value.blockedLocations, tone: 'purple' }
])
const movementTypes = {
  INBOUND: ['入库', 'cyan'],
  OUTBOUND: ['出库', 'blue'],
  MOVE: ['移库', 'purple'],
  FREEZE: ['冻结', 'gold'],
  UNFREEZE: ['解冻', 'green'],
  ADJUST: ['调整', 'gold'],
  DOWN_SHELF: ['下架', 'muted']
}
const movementType = (type) => movementTypes[type] || [type, 'muted']
const alertType = (type) =>
  ({
    LOW: '低库存',
    HIGH: '库存过高',
    EXPIRED: '临期风险',
    SAFETY: '安全库存'
  })[type] || type
const rowTime = (time) => (time ? time.replace('T', ' ').slice(5, 16) : '—')

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement === root.value) await document.exitFullscreen()
    else await root.value.requestFullscreen()
    fullscreen.value = document.fullscreenElement === root.value
  } catch {
    notice.value = '当前窗口未能进入全屏，可使用浏览器全屏功能'
    clearTimeout(noticeTimer)
    noticeTimer = setTimeout(() => {
      notice.value = ''
    }, 4000)
  }
}
function onFullscreen() {
  fullscreen.value = document.fullscreenElement === root.value
}
document.addEventListener('fullscreenchange', onFullscreen)
onBeforeUnmount(() => {
  document.removeEventListener('fullscreenchange', onFullscreen)
  clearTimeout(noticeTimer)
})
</script>

<template>
  <section
    ref="root"
    class="operations-screen"
    :class="{
      'ops-is-fullscreen': fullscreen,
      'ops-theme-day': theme === 'day'
    }"
  >
    <header class="ops-header">
      <div class="ops-title">
        <h1>仓储运营大屏</h1>
      </div>
      <div class="ops-clock">
        <strong>{{ clock }}</strong><span>{{ calendar }}</span>
      </div>
    </header>

    <template v-if="allowed">
      <div class="ops-toolbar">
        <div class="ops-context">
          <RouterLink :to="workspaceTarget('/analytics')">数据分析</RouterLink
          ><span class="ops-divider">/</span><b>仓储运营大屏</b
          ><span
            class="ops-live"
            :class="{ live: connection === 'live' && !stale }"
            ><i></i>{{ stale ? '数据更新延迟' : statusLabel }}</span
          >
        </div>
        <div class="ops-controls">
          <label class="ops-warehouse-select"
            ><span class="ops-sr-only">选择仓库</span
            ><select v-model="warehouseId" aria-label="选择仓库">
              <option value="">全部仓库</option>
              <option
                v-for="wh in snapshot?.warehouses || []"
                :key="wh.id"
                :value="String(wh.id)"
              >
                {{ wh.name }}
              </option>
            </select></label
          >
          <div class="ops-range" aria-label="趋势统计周期">
            <button
              v-for="item in [
                { value: 'latest', label: '最近业务' },
                { value: '7d', label: '近7天' },
                { value: '30d', label: '近30天' }
              ]"
              :key="item.value"
              :class="{ active: range === item.value }"
              :aria-pressed="range === item.value"
              @click="range = item.value"
            >
              {{ item.label }}
            </button>
          </div>
          <div class="ops-theme-switch" role="group" aria-label="大屏配色">
            <button
              :class="{ active: theme === 'day' }"
              :aria-pressed="theme === 'day'"
              @click="theme = 'day'"
            >
              <Sunny />日间
            </button>
            <button
              :class="{ active: theme === 'night' }"
              :aria-pressed="theme === 'night'"
              @click="theme = 'night'"
            >
              <Moon />夜间
            </button>
          </div>
          <button
            class="ops-icon-button"
            :disabled="refreshing"
            title="刷新数据"
            aria-label="刷新数据"
            @click="refresh"
          >
            <Refresh :class="{ spinning: refreshing }" />
          </button>
          <button
            class="ops-icon-button"
            :title="fullscreen ? '退出全屏' : '进入全屏'"
            :aria-label="fullscreen ? '退出全屏' : '进入全屏'"
            @click="toggleFullscreen"
          >
            <FullScreen />
          </button>
          <RouterLink class="ops-return" :to="workspaceTarget('/workbench')"
            ><Back />返回工作台</RouterLink
          >
        </div>
      </div>

      <div v-if="error || notice" class="ops-notice" role="status">
        <Warning />{{ notice || error
        }}<button v-if="error" @click="refresh">重试</button>
      </div>

      <section class="ops-kpis" aria-label="关键运营指标">
        <article
          v-for="metric in kpis"
          :key="metric.label"
          class="ops-kpi"
          :class="`tone-${metric.tone}`"
        >
          <div class="ops-kpi-main">
            <div class="ops-kpi-label">{{ metric.label }}</div>
            <div class="ops-kpi-value">
              <strong>{{
                snapshot ? number(metric.value, metric.digits) : '—'
              }}</strong><span>{{ metric.unit }}</span>
            </div>
          </div>
          <p>{{ snapshot ? metric.detail : '正在读取真实业务数据' }}</p>
        </article>
      </section>

      <div class="ops-content" :class="{ 'ops-loading': !snapshot }">
        <div class="ops-column ops-left-column">
          <section class="ops-panel ops-trend-panel">
            <div class="ops-panel-heading">
              <h2>出入库流水趋势</h2>
              <span>单位：笔</span>
            </div>
            <div class="ops-period">
              <span v-if="snapshot?.period.historical" class="ops-history-tag"
                >历史业务窗口</span
              >{{ period }}
            </div>
            <ScreenChart
              :option="trendOption"
              label="选定周期内每天的入库和出库流水笔数折线图"
            />
            <div class="ops-trend-totals">
              <div>
                <i class="cyan"></i><span>入库</span
                ><b>{{ number(summary.inboundMovements) }}</b
                ><small>笔</small>
              </div>
              <div>
                <i class="blue"></i><span>出库</span
                ><b>{{ number(summary.outboundMovements) }}</b
                ><small>笔</small>
              </div>
            </div>
          </section>
          <section class="ops-panel ops-activity-panel">
            <div class="ops-panel-heading">
              <h2>物料业务活跃度</h2>
              <span>TOP 5</span>
            </div>
            <div class="ops-panel-subtitle">按所选周期内的库存流水笔数排序</div>
            <ScreenChart
              v-if="snapshot?.topItems.length"
              :option="activityOption"
              label="业务最活跃的五种物料，按库存流水笔数排序"
            />
            <div v-else class="ops-empty">
              {{ snapshot ? '该周期暂无物料流水' : '正在读取物料数据' }}
            </div>
            <div class="ops-panel-footnote">
              数量保留原计量单位，跨物料以流水笔数比较
            </div>
          </section>
        </div>

        <div class="ops-column ops-center-column">
          <section class="ops-panel ops-map-panel">
            <div class="ops-panel-heading">
              <h2>
                <span class="ops-heading-square"></span
                >{{ snapshot?.warehouseName || '仓库' }} · 库区运行地图
              </h2>
              <span>{{ snapshot?.zones.length || 0 }} 个库区</span>
            </div>
            <WarehouseTopology :zones="snapshot?.zones || []" />
          </section>
          <section class="ops-panel ops-movements-panel">
            <div class="ops-panel-heading">
              <h2>最新库存动态</h2>
              <span class="ops-tiny-live">持续同步</span>
            </div>
            <div class="ops-movement-table">
              <table>
                <thead>
                  <tr>
                    <th>业务 / 时间</th>
                    <th>物料</th>
                    <th>库位</th>
                    <th class="align-right">变动数量</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in snapshot?.movements || []" :key="row.id">
                    <td>
                      <span
                        class="ops-type-tag"
                        :class="`tone-${movementType(row.type)[1]}`"
                        >{{ movementType(row.type)[0] }}</span><span
                        class="ops-row-time"
                        >{{ rowTime(row.operatedAt) }}</span
                      >
                    </td>
                    <td class="ops-item-cell">
                      <b :title="row.itemName">{{ row.itemName }}</b><span>{{
                        row.itemCode
                      }}</span>
                    </td>
                    <td class="ops-location-code">
                      {{ row.locationCode || '—' }}
                    </td>
                    <td
                      class="align-right ops-quantity"
                      :class="
                        Number(row.quantity) < 0 ? 'negative' : 'positive'
                      "
                    >
                      {{ Number(row.quantity) > 0 ? '+' : ''
                      }}{{ number(row.quantity, 3)
                      }}<small>{{ row.unit }}</small>
                    </td>
                  </tr>
                </tbody>
              </table>
              <div v-if="!snapshot?.movements.length" class="ops-empty">
                {{ snapshot ? '当前仓库暂无库存动态' : '正在连接库存流水' }}
              </div>
            </div>
          </section>
        </div>

        <div class="ops-column ops-right-column">
          <section class="ops-panel ops-capacity-panel">
            <div class="ops-panel-heading">
              <h2>库位使用概览</h2>
              <span>当前状态</span>
            </div>
            <div class="ops-capacity-body">
              <ScreenChart
                :option="capacityOption"
                label="有库存、空闲和停用库位的数量分布环形图"
              />
              <div class="ops-capacity-legend">
                <div v-for="item in capacityLegend" :key="item.label">
                  <i :class="item.tone"></i><span>{{ item.label }}</span
                  ><b>{{ number(item.value) }}</b>
                </div>
              </div>
            </div>
          </section>
          <section class="ops-panel ops-queue-panel">
            <div class="ops-panel-heading">
              <h2>仓储作业队列</h2>
              <span>当前待办</span>
            </div>
            <div class="ops-queue">
              <div
                v-for="item in snapshot?.workQueue || []"
                :key="item.key"
                class="ops-queue-row"
              >
                <span>{{ item.label }}</span>
                <div class="ops-queue-track">
                  <i
                    :class="`tone-${item.tone}`"
                    :style="{ width: `${(item.value / queueMax) * 100}%` }"
                  ></i>
                </div>
                <b>{{ number(item.value) }}</b>
              </div>
              <div v-if="!snapshot" class="ops-empty">正在读取待办作业</div>
            </div>
          </section>
          <section class="ops-panel ops-alerts-panel">
            <div class="ops-panel-heading">
              <h2><Warning />库存风险监测</h2>
              <span class="ops-alert-count"
                >{{ number(summary.openAlerts) }} 项待处理</span
              >
            </div>
            <div class="ops-alert-list">
              <article v-for="alert in snapshot?.alerts || []" :key="alert.id">
                <span class="ops-alert-symbol">!</span>
                <div>
                  <b :title="alert.itemName">{{ alert.itemName }}</b><span
                    >{{ alert.itemCode }}<i>·</i
                    >{{ rowTime(alert.createdAt) }}</span
                  >
                </div>
                <em>{{ alertType(alert.type) }}</em>
              </article>
              <div v-if="!snapshot?.alerts.length" class="ops-empty">
                {{ snapshot ? '当前没有待处理库存预警' : '正在读取预警数据' }}
              </div>
            </div>
          </section>
        </div>
      </div>
      <footer class="ops-footer">
        <span><i></i>WellLog · 仓储运行数据中心</span
        ><span
          >真实业务数据 · 每 5 秒推送更新<span class="ops-footer-divider"
            >|</span
          >最近更新 {{ updated }}</span
        ><span class="ops-footer-source">WMS / MySQL</span>
      </footer>
    </template>
    <section v-else class="ops-access-denied">
      <Monitor />
      <h2>当前账号没有运营大屏查看权限</h2>
      <p>请使用库存管理员账号，或在管理员的库存管理员演示中心打开。</p>
      <RouterLink to="/workbench">返回工作台</RouterLink>
    </section>
  </section>
</template>
