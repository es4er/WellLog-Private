<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { apiGet } from '../../api'
import { useSession } from '../../composables/useSession'

const router = useRouter()
const { activeRole } = useSession()
const allowed = computed(() => activeRole.value.id === 'admin')

if (!allowed.value) {
  router.replace('/module/' + encodeURIComponent('人脸看板'))
}

const loading = ref(true)
const error = ref('')
const status = ref(null)
const stats = ref(null)
const chartEl = ref(null)
let chart

const coverage = computed(() => {
  if (!stats.value || !stats.value.totalUsers) return 0
  return Math.round((stats.value.enrolledUsers / stats.value.totalUsers) * 100)
})

function statusText() {
  if (!status.value) return '未知'
  if (!status.value.enabled) return '未启用'
  return status.value.available ? '可用' : '暂不可用'
}

function statusClass() {
  if (!status.value) return ''
  if (!status.value.enabled) return 'info'
  return status.value.available ? 'ok' : 'danger'
}

function renderChart() {
  if (!chartEl.value) return
  if (!chart) chart = echarts.init(chartEl.value)
  const trend = stats.value?.failureTrend ?? []
  chart.setOption({
    grid: { left: 40, right: 20, top: 30, bottom: 30 },
    tooltip: { trigger: 'axis' },
    xAxis: {
      type: 'category',
      data: trend.map((d) => d.date.slice(5)),
      axisLine: { lineStyle: { color: '#d5e0d9' } },
      axisLabel: { color: '#7a8981' }
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      splitLine: { lineStyle: { color: '#eef2ef' } },
      axisLabel: { color: '#7a8981' }
    },
    series: [{
      name: '失败次数',
      type: 'line',
      smooth: true,
      data: trend.map((d) => d.count),
      symbol: 'circle',
      symbolSize: 7,
      lineStyle: { width: 2, color: '#587766' },
      itemStyle: { color: '#587766' },
      areaStyle: { color: 'rgba(88, 119, 102, 0.12)' }
    }]
  })
}

function onResize() {
  chart?.resize()
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [s, st] = await Promise.all([
      apiGet('/user/face/status'),
      apiGet('/user/face/stats')
    ])
    status.value = s
    stats.value = st
  } catch (cause) {
    error.value = cause?.message || '加载人脸运行数据失败'
  } finally {
    loading.value = false
  }
  await nextTick()
  renderChart()
}

onMounted(() => {
  load()
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <section v-if="allowed" class="admin-page">
    <header class="admin-header">
      <div>
        <h1>人脸运行看板</h1>
        <p>登记覆盖率、待重录与失败趋势等汇总指标。</p>
      </div>
      <div class="admin-header-meta">
        <button type="button" class="admin-btn" :disabled="loading" @click="load">刷新</button>
      </div>
    </header>

    <p v-if="error" class="login-error">{{ error }}</p>
    <p v-if="loading" class="admin-loading">正在加载…</p>

    <template v-else>
      <div class="admin-stat-strip">
        <div class="admin-stat-item" :class="statusClass()">
          <strong>{{ statusText() }}</strong>
          <small>服务状态</small>
        </div>
        <div class="admin-stat-item ok">
          <strong>{{ coverage }}%</strong>
          <small>登记覆盖率（{{ stats?.enrolledUsers ?? 0 }}/{{ stats?.totalUsers ?? 0 }}）</small>
          <div class="coverage-bar"><i :style="{ width: coverage + '%' }"></i></div>
        </div>
        <div class="admin-stat-item warn">
          <strong>{{ stats?.pendingReEnroll ?? 0 }}</strong>
          <small>待重录</small>
        </div>
        <div class="admin-stat-item danger">
          <strong>{{ stats?.recentFailures ?? 0 }}</strong>
          <small>近 7 天失败</small>
        </div>
      </div>

      <div class="face-monitor-grid">
        <div class="admin-panel">
          <div class="admin-panel-head">
            <h2>近 7 天失败趋势</h2>
          </div>
          <div ref="chartEl" class="face-trend-chart" aria-label="近 7 天失败趋势折线图"></div>
        </div>

        <div class="admin-panel">
          <div class="admin-panel-head">
            <h2>待重录要求</h2>
            <small v-if="status?.checkedAt">最近检查 {{ status.checkedAt.replace('T', ' ').substring(0, 19) }}</small>
          </div>
          <table class="admin-table">
            <thead>
              <tr><th>用户</th><th>账号</th><th>原因</th></tr>
            </thead>
            <tbody>
              <tr v-for="p in (stats?.pendingList ?? [])" :key="p.userId">
                <td>{{ p.userName || '-' }}</td>
                <td>{{ p.userCode || '-' }}</td>
                <td>{{ p.reason || '-' }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!(stats?.pendingList ?? []).length" class="admin-empty">暂无待重录要求。</p>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.coverage-bar {
  height: 6px;
  margin-top: 8px;
  border-radius: 999px;
  background: #e9efe9;
  overflow: hidden;
}

.coverage-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: #587766;
  transition: width 0.4s ease;
}

.face-monitor-grid {
  display: grid;
  grid-template-columns: 1.3fr 1fr;
  gap: 14px;
}

.face-trend-chart {
  width: 100%;
  height: 300px;
}

.admin-loading {
  color: #7a8981;
  font-size: 14px;
  padding: 20px 0;
}

@media (max-width: 900px) {
  .face-monitor-grid {
    grid-template-columns: 1fr;
  }
}
</style>
