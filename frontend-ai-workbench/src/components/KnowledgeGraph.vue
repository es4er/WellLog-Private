<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { GraphChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { Download, Refresh, Search, ZoomIn, ZoomOut } from '@element-plus/icons-vue'
import { knowledgeApi } from '../api/knowledge'
import { pathById, highlightSetsForPath, nodeGeometry, visibleNodes } from '../utils/graphEvidence'

use([GraphChart, TooltipComponent, CanvasRenderer])
const props = defineProps({ roleCode: String, roleLabel: String, libraries: Array, downloading: Boolean, highlightPath: Object, evidencePaths: Array })
const emit = defineEmits(['download', 'ask-about-node', 'exit-evidence'])
const scope = ref('all')
const query = ref('')
const documentId = ref('')
const documentChoices = ref([])
const businessOnly = ref(false)
const loading = ref(false)
const error = ref('')
const graph = ref(null)
const canvas = ref(null)
const selected = ref(null)
const highlighted = ref(null)
const highlightError = ref('')
const selectedPathId = ref(null)
const sourceLimit = ref(8)
const GRAPH_SERIES_ID = 'knowledge-graph-main'
const viewZoom = ref(null)
const viewCenter = ref(null)
let chart, observer, request, pollTimer, disposed = false, stamp = '', dragCandidate = null, dragOrigin = null, dragMoved = false, suppressClick = false
const colors = { 资料: '#b39a68', 物料: '#31755c', 批次: '#3a86a4', 库位: '#b37e37', 单据: '#7775aa',
  业务概念: '#5f8f76', 岗位: '#9a7f99', 库存指标: '#af715a', 异常原因: '#bf6660', 状态: '#7c8a8c',
  仓库: '#54765c', 库区: '#8b9961', 资料分类: '#849aab' }
const scopes = computed(() => [...(props.libraries || ['personal']), 'all'])
// 入口模式：只有从对话回答带入 highlightPath 时才进入回答证据模式。
// 普通图谱入口 highlightPath 为空，高亮状态保持 null，展示逻辑完全不变。
const evidenceMode = computed(() => Boolean(props.highlightPath?.pathId))
// 可选路径来自当前回答实际引用的路径；始终按 pathId 精确选取一条，绝不跨路径合并。
const pathOptions = computed(() => {
  const list = (props.evidencePaths || []).filter(path => path?.pathId)
  return list.length ? list : (props.highlightPath?.pathId ? [props.highlightPath] : [])
})
const activePath = computed(() => pathById(pathOptions.value, selectedPathId.value) || props.highlightPath)
const label = value => value === 'all' ? '全部授权资料' : value === 'system' ? '公共资料' : value === 'personal' ? '个人资料' : `岗位资料 · ${props.roleLabel}`
const edges = computed(() => (graph.value?.edges || []).filter(edge => !businessOnly.value || edge.kind === 'fact'))
const nodes = computed(() => visibleNodes(graph.value?.nodes, edges.value, businessOnly.value))
const nodeMap = computed(() => new Map((graph.value?.nodes || []).map(node => [node.id, node])))
const selectedNode = computed(() => selected.value?.kind === 'node' ? nodeMap.value.get(selected.value.id) : null)
const selectedEdge = computed(() => selected.value?.kind === 'edge' ? edges.value.find(edge => edge.id === selected.value.id) : null)
const related = computed(() => selectedNode.value ? edges.value.filter(edge => edge.source === selectedNode.value.id || edge.target === selectedNode.value.id) : [])
const evidence = computed(() => {
  const ids = new Set((selectedEdge.value ? [selectedEdge.value] : related.value).flatMap(edge => edge.sourceIds))
  return (graph.value?.sources || []).filter(source => ids.has(source.id))
})
const shownTypes = computed(() => [...new Set(nodes.value.map(node => node.type))])
const entityCount = computed(() => nodes.value.filter(node => node.kind === 'entity').length)
const factCount = computed(() => edges.value.filter(edge => edge.kind === 'fact').length)
const quickNodes = computed(() => [...nodes.value].sort((a, b) => (a.kind === 'document') - (b.kind === 'document') || b.degree - a.degree).slice(0, 12))
const initialZoom = () => nodes.value.length > 65 ? 0.48 : nodes.value.length > 30 ? 0.68 : 0.9
const short = (text, length = 12) => text.length > length ? text.slice(0, length) + '…' : text
const escape = value => String(value).replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]))

function choose(kind, id) { selected.value = { kind, id }; sourceLimit.value = 8 }

function captureView() {
  if (!chart) return
  try {
    const series = chart.getOption()?.series?.[0]
    if (!series) return
    if (Number.isFinite(series.zoom)) viewZoom.value = series.zoom
    if (Array.isArray(series.center)) viewCenter.value = series.center
  } catch {
    // 视图状态暂不可用；沿用上一次记录，不影响图表更新。
  }
}

function finishNodeDrag() {
  if (!dragCandidate) return
  dragCandidate = null
  if (dragMoved) {
    // 节点已由 ECharts draggable 实时移动；位置由 ECharts preservedPoints 自动保留，不重建图表。
    suppressClick = true
  }
  dragMoved = false
}

function bindGraphEvents() {
  const zr = chart.getZr()
  // 节点识别用 chart 事件（只有节点/边带 dataIndex）。
  chart.on('mousedown', params => {
    const id = params?.data?.id
    if (params?.dataType === 'node' || (id && nodeMap.value.has(id))) {
      dragCandidate = { id }
      dragOrigin = { x: params?.event?.offsetX, y: params?.event?.offsetY }
      dragMoved = false
    }
  })
  zr.on('mousedown', () => { suppressClick = false })
  // 用 zrender mousemove 累计位移，避免依赖 mouseup 的坐标（鼠标可能移出画布）。
  zr.on('mousemove', event => {
    if (!dragCandidate) return
    if (!Number.isFinite(event?.offsetX) || !Number.isFinite(event?.offsetY)) return
    const from = dragOrigin
    if (!from) return
    if (Math.hypot(event.offsetX - from.x, event.offsetY - from.y) > 4) dragMoved = true
  })
  zr.on('mouseup', finishNodeDrag)
  // 平移/缩放由 ECharts 原生 roam 处理，事件到达时立即保存视图状态。
  chart.on('graphRoam', captureView)
}

function focusHighlight() {
  if (!chart || !highlighted.value || !canvas.value) return
  try {
    nodes.value.forEach((node, index) => {
      if (highlighted.value.nodeIds.has(node.id)) {
        chart.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: index })
      }
    })
    edges.value.forEach((edge, index) => {
      if (highlighted.value.edgeIds.has(edge.id)) {
        chart.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: index, dataType: 'edge' })
      }
    })
    // 路径高亮只改变样式，不再强制缩放用户当前视图。
  } catch {
    // 旧版 ECharts 不支持边高亮 action 时，静态 lineStyle 仍然生效。
  }
}

function clearHighlight() {
  highlighted.value = null
  selected.value = null
  render()
}

// 高亮集合严格由当前选中路径的 nodeIds / edgeIds 决定。
// available* 集合只做“是否存在且已授权”的交集过滤，缺失元素直接丢弃，不用其它路径补齐。
function applyActiveHighlight() {
  if (!evidenceMode.value) { clearHighlight(); return }
  const availableNodeIds = new Set(nodeMap.value.keys())
  // 路径的 edgeIds 来自业务关系（fact），不能把 fact 排除掉，否则所有路径边都会被误判为缺失。
  const availableEdgeIds = new Set((edges.value || []).map(edge => edge.id))
  const sets = highlightSetsForPath(activePath.value, availableNodeIds, availableEdgeIds)
  highlighted.value = sets
  const availableEdges = edges.value.filter(edge => sets.edgeIds.has(edge.id))
  const availableNodes = [...sets.nodeIds]
  selected.value = availableEdges.length > 0
    ? { kind: 'edge', id: availableEdges[0].id }
    : availableNodes.length > 0
      ? { kind: 'node', id: availableNodes[0] }
      : null
  render()
  nextTick(() => focusHighlight())
}

function selectPath(pathId) {
  if (!pathId || pathId === selectedPathId.value) return
  selectedPathId.value = pathId
  applyActiveHighlight()
}

  watch(() => props.highlightPath, async path => {
  highlightError.value = ''
  highlighted.value = null
  if (!path) {
    selectedPathId.value = null
    clearHighlight()
    return
  }
  documentId.value = ''
  query.value = ''
  businessOnly.value = false
  const wantedLibrary = path.library || 'all'
  if (wantedLibrary !== scope.value) scope.value = wantedLibrary
  await load(true)
  await nextTick()

  selectedPathId.value = path.pathId || pathOptions.value[0]?.pathId || null
  const availablePaths = pathOptions.value
  if (!availablePaths.length) {
    highlightError.value = '当前回答没有可定位的证据路径。'
    clearHighlight()
    return
  }
  applyActiveHighlight()
})
function render(reset = false) {
  if (!canvas.value || disposed) return
  if (reset) {
    viewZoom.value = initialZoom()
    viewCenter.value = null
  } else {
    // 普通更新前记录用户当前的缩放和平移，setOption 后需要原样恢复。
    captureView()
  }
  if (!chart || reset) {
    chart?.dispose()
    observer?.disconnect()
    chart = init(canvas.value)
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(canvas.value)
    chart.on('click', params => {
      if (suppressClick) { suppressClick = false; return }
      if (!params?.data?.id) return
      choose(params.dataType === 'edge' ? 'edge' : 'node', params.data.id)
    })
    bindGraphEvents()
  }
  const family = getComputedStyle(canvas.value).fontFamily
  const hi = highlighted.value
  const zoomValue = viewZoom.value ?? initialZoom()
  chart.setOption({
    animation: false,
    tooltip: { confine: true, formatter: params => params.dataType === 'edge'
      ? `${escape(nodeMap.value.get(params.data.source)?.label || '')}<br/>${escape(params.data.relationLabel)} → ${escape(nodeMap.value.get(params.data.target)?.label || '')}`
      : `${escape(params.data.type)}<br/><strong>${escape(params.data.title)}</strong>`, textStyle: { fontFamily: family } },
    series: [{
      id: GRAPH_SERIES_ID, type: 'graph', layout: 'force', roam: true, draggable: true,
      // ECharts 默认 0.6 会让节点/节点文字按 0.6*zoom+0.4 缩放，与边标签的完整 zoom 比例不一致。
      // 设为 1 后节点、节点标签、边标签与图形统一按同一倍率缩放。
      nodeScaleRatio: 1,
      zoom: zoomValue,
      center: viewCenter.value ?? null,
      top: 55, bottom: 70, left: 25, right: 25,
      scaleLimit: { min: 0.2, max: 3.5 }, edgeSymbol: ['none', 'arrow'], edgeSymbolSize: [0, 5],
      // layoutAnimation 必须为 true（ECharts 默认）：设为 false 时，GraphView 的 drag 处理器会
      // 同步递归执行力导向 step，updateLayout() 用旧布局把 zrender drift 刚移动的节点复位，
      // 随后再把旧坐标写回，导致节点拖动完全没有反应。异步迭代才不会覆盖原生拖动结果。
      force: { repulsion: 420, gravity: 0.06, edgeLength: [95, 175], friction: 0.65, layoutAnimation: true },
      // 不使用 labelLayout.moveOverlap：它会把标签改成 global 像素坐标，roam pan / 节点拖动时
      // ECharts 不重算 labelLayout，导致标签停留在旧屏幕位置并与节点分离，还会盖住节点拦截拖动。
      // 节点/边标签保持原生附着定位，随节点、缩放和平移自动同步。
      // 普通图谱入口保留原有 adjacency 高亮效果；回答证据模式改为 self，
      // 避免 ECharts 把路径节点的相邻节点（例如同批次关联的个人记录6）一起 emphasized。
      emphasis: { focus: evidenceMode.value ? 'self' : 'adjacency', label: { show: true }, lineStyle: { width: 3, opacity: 1 } },
      label: { show: true, position: 'bottom', distance: 8, color: '#334b40', fontSize: 11, fontFamily: family,
        formatter: params => short(params.data.title, params.data.type === '资料' ? 9 : 14) },
      data: nodes.value.map(({ label: title, ...node }) => {
        const active = Boolean(hi?.nodeIds.has(node.id))
        // 不要写 x/y：ECharts 的 view 坐标系会按节点 x/y 包围盒分别计算 scaleX / scaleY，
        // 宽高比一旦与画布不一致就会把正圆节点拉成椭圆（“变扁”）。
        // 位置保留交给 ECharts 原生 preservedPoints（见下方 setOption 的 merge 模式），
        // 它直接写 layout 而不写 x/y，因此坐标系始终均匀缩放。
        // 同时不写 fixed:true，避免 ECharts 5.6.0 的 drag 处理器被力导向复位。
        const geometry = nodeGeometry(node)
        return { ...node, name: node.id, title, draggable: true,
          label: { show: node.kind !== 'document' },
          symbol: geometry.symbol,
          symbolSize: geometry.symbolSize,
          itemStyle: { color: colors[node.type] || '#79988a',
            borderColor: active ? '#c94f3d' : '#fff', borderWidth: active ? 4 : 2,
            shadowBlur: active ? 12 : 0, shadowColor: 'rgba(201,79,61,0.4)',
            // 仅在回答证据模式下弱化非路径节点，普通图谱入口 hi 为 null，样式与原来完全一致。
            opacity: hi && !active ? 0.3 : 1 } }
      }),
      links: edges.value.map(edge => {
        const active = Boolean(hi?.edgeIds.has(edge.id))
        return { ...edge,
          relationLabel: edge.label,
          label: { show: edge.kind === 'fact', formatter: edge.label, fontSize: 10, color: '#697d72', fontFamily: family },
          lineStyle: { color: active ? '#c94f3d' : edge.kind === 'fact' ? '#719686' : '#c3cfc8',
            opacity: hi && !active ? 0.18 : edge.kind === 'fact' ? 0.78 : 0.32,
            width: active ? 4 : edge.kind === 'fact' ? 1.5 : 0.7, curveness: 0.08 } }
      })
    }]
  })
  // 用 merge 模式（保留 series id）让 ECharts 的 series model 存活，
  // 从而复用它内部的 preservedPoints 在新数据上恢复节点位置，避免过滤/重绘后布局重置。
}
function applyZoom(next) {
  if (!chart) return
  const zoom = Math.max(0.2, Math.min(3.5, Number(next.toFixed(2))))
  viewZoom.value = zoom
  chart.setOption({ series: [{ id: GRAPH_SERIES_ID, zoom }] })
}
function zoom(ratio) {
  const current = viewZoom.value ?? chart?.getOption()?.series?.[0]?.zoom ?? initialZoom()
  applyZoom(current * ratio)
}
function resetView() {
  viewZoom.value = initialZoom()
  viewCenter.value = null
  if (!chart) return
  chart.setOption({ series: [{ id: GRAPH_SERIES_ID, zoom: viewZoom.value, center: null }] })
}
async function load(quiet = false) {
  clearTimeout(pollTimer)
  request?.abort()
  const current = new AbortController()
  request = current
  loading.value = true
  error.value = ''
  highlightError.value = ''
  if (!quiet) { selected.value = null; highlighted.value = null; stamp = '' }
  try {
    const result = await knowledgeApi.graph({ library: scope.value, roleCode: props.roleCode,
      q: query.value.trim(), documentId: documentId.value, limit: 160 }, current.signal)
    if (current.signal.aborted || disposed) return
    const nextStamp = JSON.stringify([result.lastSyncedAt, result.status, result.nodes.map(node => node.id), result.edges.map(edge => edge.id)])
    graph.value = result
    if (!documentId.value) documentChoices.value = result.documents
    if (stamp !== nextStamp) {
      stamp = nextStamp
      // 数据刷新时保留用户当前缩放/平移与已固定的节点布局，避免视图无故跳回。
      await nextTick()
      render()
    }
    pollTimer = setTimeout(() => load(true), result.status === 'syncing' ? 2500 : 15000)
  } catch (cause) {
    if (current.signal.aborted || disposed) return
    graph.value = null
    selected.value = null
    highlighted.value = null
    error.value = cause.message
    chart?.clear()
  } finally {
    if (request === current && !disposed) loading.value = false
  }
}
function changeScope() { documentId.value = ''; documentChoices.value = []; load() }
watch(() => props.roleCode, () => { graph.value = null; documentId.value = ''; documentChoices.value = []; chart?.clear(); load() })
watch(businessOnly, () => { selected.value = null; render() })
onMounted(() => {
  // 鼠标移出画布后释放时 zrender 收不到 mouseup，用 window 事件兜底结束拖拽。
  window.addEventListener('mouseup', finishNodeDrag)
  load()
})
onBeforeUnmount(() => {
  disposed = true
  request?.abort()
  clearTimeout(pollTimer)
  observer?.disconnect()
  chart?.dispose()
  window.removeEventListener('mouseup', finishNodeDrag)
  dragCandidate = null
  dragOrigin = null
  dragMoved = false
  suppressClick = false
})
</script>

<template>
  <section class="graph-panel" aria-label="知识图谱">
    <header class="graph-heading">
      <div><h2>资料关系图谱</h2><p>将资料中的业务概念和记录连在一起，每条关系均可核对原文。</p></div>
      <span class="graph-badge">Neo4j <template v-if="graph">· {{ graph.stats.syncedDocuments }} / {{ graph.stats.documents }} 份已同步</template></span>
    </header>
    <form class="graph-toolbar" @submit.prevent="load()">
      <label>资料范围<select v-model="scope" aria-label="图谱资料范围" @change="changeScope"><option v-for="value in scopes" :key="value" :value="value">{{ label(value) }}</option></select></label>
      <label>来源文件<select v-model="documentId" aria-label="图谱来源文件" @change="load()"><option value="">全部资料</option><option v-for="document in documentChoices" :key="document.id" :value="document.id">{{ document.fileName }}</option></select></label>
      <label class="graph-search"><span class="sr-only">搜索图谱</span><input v-model="query" type="search" aria-label="搜索图谱" maxlength="100" placeholder="搜索物料、批次、库位或文件名" /><button type="submit" :disabled="loading"><Search aria-hidden="true" />搜索</button></label>
      <button type="button" class="icon-button" aria-label="刷新知识图谱" :disabled="loading" @click="load()"><Refresh aria-hidden="true" /></button>
    </form>
    <div v-if="graph" class="graph-summary">
      <span><strong>{{ entityCount }}</strong> 个实体</span><span><strong>{{ edges.length }}</strong> 条关联</span><span><strong>{{ factCount }}</strong> 条业务关系</span>
      <label class="business-filter"><input v-model="businessOnly" type="checkbox" />仅看业务关系</label>
    </div>
    <div v-if="evidenceMode" class="graph-evidence-bar" role="status">
      <span class="graph-evidence-label">回答证据路径</span>
      <button v-for="(path, index) in pathOptions" :key="path.pathId" type="button"
        class="graph-path-tab" :class="{ selected: path.pathId === selectedPathId }"
        :aria-pressed="path.pathId === selectedPathId" @click="selectPath(path.pathId)">路径 {{ index + 1 }}</button>
      <button type="button" class="graph-exit-evidence" @click="emit('exit-evidence')">返回完整图谱</button>
    </div>
    <p v-if="error" class="graph-error" role="alert">{{ error }}<button type="button" @click="load()">重新连接</button></p>
    <p v-if="highlightError" class="graph-notice graph-highlight-error" role="alert">{{ highlightError }}</p>
    <p v-if="graph?.status === 'syncing'" class="graph-notice" role="status">资料正在同步，已展示当前生效版本的图谱。</p>
    <div class="graph-workspace">
      <div class="graph-stage">
        <div ref="canvas" class="graph-canvas" role="img" aria-label="可拖动、缩放的资料知识关系图，点击节点或连线查看原文依据" />
        <div v-if="loading && !graph" class="graph-empty" role="status">正在加载知识图谱…</div>
        <div v-else-if="!loading && !nodes.length && !error" class="graph-empty">{{ query ? '没有匹配的实体，请调整关键词。' : businessOnly ? '当前范围尚无明确的业务关系，可取消筛选查看资料关联。' : '当前范围暂无可展示的图谱，资料同步完成后自动更新。' }}</div>
        <div class="graph-view-tools">
          <button type="button" aria-label="放大知识图谱" @click.stop="zoom(1.2)"><ZoomIn /></button>
          <button type="button" aria-label="缩小知识图谱" @click.stop="zoom(0.8)"><ZoomOut /></button>
          <button type="button" aria-label="重置知识图谱视图" @click.stop="resetView()">重置视图</button>
        </div>
        <div class="graph-legend"><span v-for="type in shownTypes" :key="type"><i :style="{ background: colors[type] || '#79988a' }" />{{ type }}</span></div>
        <p class="graph-help">滚轮缩放 · 拖动空白处平移 · 拖动节点调整布局</p>
      </div>
      <aside class="graph-inspector" aria-label="图谱关系与原文">
        <template v-if="selectedNode || selectedEdge">
          <button type="button" class="graph-back" @click="selected = null">← 返回实体列表</button>
          <small>{{ selectedNode?.type || '业务关联' }}</small><h3>{{ selectedNode?.label || selectedEdge?.label }}</h3>
          <button v-if="selectedNode && selectedNode.kind === 'entity'" type="button" class="graph-ask-button"
            @click="emit('ask-about-node', { id: selectedNode.id, label: selectedNode.label, type: selectedNode.type, library: scope, roleCode: props.roleCode || undefined })">
            围绕此对象提问
          </button>
          <p v-if="selectedEdge" class="relationship-path">{{ nodeMap.get(selectedEdge.source)?.label }} → {{ nodeMap.get(selectedEdge.target)?.label }}</p>
          <template v-if="selectedNode"><h4>{{ related.length }} 条相邻关系</h4><div class="graph-relations"><button v-for="edge in related" :key="edge.id" type="button" @click="choose('edge', edge.id)"><b>{{ edge.label }}</b> {{ nodeMap.get(edge.source === selectedNode.id ? edge.target : edge.source)?.label }}</button></div></template>
          <h4>原文依据 · {{ evidence.length }} 处</h4>
          <article v-for="source in evidence.slice(0, sourceLimit)" :key="source.id" class="graph-source"><strong>{{ source.fileName }}</strong><small>v{{ source.version }} · {{ source.location }}</small><blockquote>{{ source.excerpt }}</blockquote><button type="button" :disabled="downloading" @click="emit('download', source)"><Download aria-hidden="true" />下载原文</button></article>
          <button v-if="evidence.length > sourceLimit" type="button" class="more-sources" @click="sourceLimit += 8">查看更多原文</button>
        </template>
        <template v-else><h3>探索关系与来源</h3><p>点击任意节点或连线，查看关联对象及资料原文。</p><label class="graph-node-picker">选择实体<select aria-label="选择图谱实体" @change="choose('node', $event.target.value)"><option value="">请选择</option><option v-for="node in nodes" :key="node.id" :value="node.id">{{ node.type }} · {{ node.label }}</option></select></label><div class="graph-quick"><button v-for="node in quickNodes" :key="node.id" type="button" @click="choose('node', node.id)"><i :style="{ background: colors[node.type] }" />{{ node.label }}</button></div></template>
      </aside>
    </div>
    <p v-if="graph?.truncated" class="graph-notice">当前展示部分关联。可通过关键词、资料范围或来源文件缩小图谱。</p>
  </section>
</template>

<style scoped>
.graph-panel { background: #fff; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.graph-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 20px; border-bottom: 1px solid var(--line); }
h2,h3,h4,p { margin: 0; } h2 { font-size: 18px; } h3 { font-size: 16px; overflow-wrap: anywhere; } h4 { font-size: 13px; margin: 18px 0 10px; }
.graph-heading p,.graph-inspector > p { color: var(--muted); font-size: 13px; line-height: 1.7; margin-top: 7px; }
.graph-badge { padding: 7px 10px; border-radius: 6px; color: var(--accent); background: #edf5ef; font-size: 12px; white-space: nowrap; }
.graph-toolbar { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; padding: 16px 20px; }
label { font-size: 12px; color: var(--muted); } .graph-toolbar > label:not(.graph-search) { display: grid; gap: 6px; min-width: 160px; max-width: 240px; }
select,input,button { font: inherit; } select,input[type=search] { max-width: 100%; min-width: 0; border: 1px solid var(--line); border-radius: 7px; padding: 9px 10px; color: var(--ink); background: #fff; }
button { cursor: pointer; border: 1px solid var(--line); border-radius: 7px; padding: 8px 10px; background: #fff; color: var(--accent); } button:disabled { opacity: .5; cursor: wait; } button:hover:not(:disabled) { background: #eff6f1; } svg { width: 15px; height: 15px; vertical-align: middle; }
.graph-search { display: flex; flex: 1; min-width: 240px; gap: 7px; } .graph-search input { flex: 1; } .graph-search button { display: flex; align-items: center; gap: 5px; }
.graph-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 10px 22px; padding: 0 20px 15px; font-size: 13px; color: var(--muted); } .graph-summary strong { color: var(--accent); font-size: 18px; margin-right: 3px; } .business-filter { margin-left: auto; display: flex; align-items: center; gap: 5px; color: var(--ink); }
.graph-evidence-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 10px 20px; background: #fff7f2; border-bottom: 1px solid #ead9cc; font-size: 12px; }
.graph-evidence-label { color: #a8563c; font-weight: 600; margin-right: 4px; }
.graph-path-tab { padding: 5px 10px; font-size: 12px; }
.graph-path-tab.selected { background: #c94f3d; border-color: #c94f3d; color: #fff; }
.graph-exit-evidence { margin-left: auto; padding: 5px 10px; font-size: 12px; }
.graph-workspace { display: grid; grid-template-columns: minmax(0,1fr) 300px; border-top: 1px solid var(--line); }
.graph-stage { min-width: 0; position: relative; display: flex; flex-direction: column; background-color: #f7faf7; background-image: radial-gradient(#d8e3db 1px,transparent 1px); background-size: 22px 22px; }
.graph-canvas { flex: 0 0 auto; height: 650px; width: 100%; font-family: inherit; } .graph-empty { position: absolute; inset: 40% 20px auto; text-align: center; color: var(--muted); font-size: 13px; pointer-events: none; }
.graph-view-tools { position: absolute; z-index: 3; pointer-events: auto; display: flex; gap: 6px; top: 14px; left: 14px; } .graph-legend { display: flex; flex-wrap: wrap; gap: 7px 12px; margin: 0 18px 6px; font-size: 11px; pointer-events: none; }
.graph-legend span { display: inline-flex; align-items: center; gap: 5px; } i { display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; } .graph-help { margin: 0 18px 12px; font-size: 11px; color: #7d8e82; pointer-events: none; }
.graph-inspector { border-left: 1px solid var(--line); padding: 19px 17px; max-height: 650px; overflow-y: auto; } .graph-inspector > small { display: block; color: var(--accent); margin-bottom: 7px; font-size: 12px; }
.graph-back { font-size: 12px; border: 0; padding: 0; margin-bottom: 16px; }
.graph-node-picker { display: grid; gap: 7px; margin-top: 20px; } .graph-quick { display: grid; gap: 8px; margin-top: 18px; } .graph-quick button { display: flex; align-items: center; gap: 8px; text-align: left; overflow-wrap: anywhere; color: var(--ink); font-size: 12px; }
.graph-relations { display: grid; gap: 5px; max-height: 200px; overflow-y: auto; } .graph-relations button { text-align: left; font-size: 12px; overflow-wrap: anywhere; color: var(--ink); } .graph-relations b { font-weight: 500; color: var(--accent); margin-right: 4px; }
.graph-source { margin: 10px 0; padding: 12px; border: 1px solid var(--line); border-radius: 8px; background: #f7faf7; } .graph-source strong { display: block; font-size: 12px; overflow-wrap: anywhere; } .graph-source small { display: block; color: var(--muted); font-size: 11px; line-height: 1.6; margin-top: 5px; } blockquote { font-size: 12px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; margin: 9px 0; max-height: 230px; overflow-y: auto; } .graph-source button { padding: 4px 0; border: 0; font-size: 12px; background: transparent; }
.graph-notice,.graph-error { padding: 10px 20px; font-size: 13px; line-height: 1.7; background: #f4f7ec; color: #72804d; } .graph-error { color: #a2574d; background: #fbf1ee; } .graph-error button { margin-left: 12px; } .relationship-path { overflow-wrap: anywhere; }
.graph-ask-button { display: block; width: 100%; margin: 6px 0 14px; padding: 8px 10px; border: 1px solid var(--accent); border-radius: 7px; background: #edf5ef; color: var(--accent); font-size: 12px; font-weight: 700; }
.graph-highlight-error { background: #fbf2d9; color: #6e561f; }
@media(max-width:1100px) { .graph-workspace { grid-template-columns: minmax(0,1fr) 260px; } .graph-canvas { height: 580px; } }
@media(max-width:850px) { .graph-workspace { grid-template-columns: 1fr; } .graph-inspector { max-height: 500px; border-left: 0; border-top: 1px solid var(--line); } .graph-heading { align-items: start; flex-direction: column; } .graph-canvas { height: 480px; } }
</style>
