<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { GraphChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { Download, Refresh, Search, ZoomIn, ZoomOut } from '@element-plus/icons-vue'
import { knowledgeApi } from '../api/knowledge'

use([GraphChart, TooltipComponent, CanvasRenderer])
const props = defineProps({ roleCode: String, roleLabel: String, libraries: Array, downloading: Boolean })
const emit = defineEmits(['download'])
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
const sourceLimit = ref(8)
let chart, observer, request, pollTimer, disposed = false, stamp = ''
const colors = { 资料: '#b39a68', 物料: '#31755c', 批次: '#3a86a4', 库位: '#b37e37', 单据: '#7775aa',
  业务概念: '#5f8f76', 岗位: '#9a7f99', 库存指标: '#af715a', 异常原因: '#bf6660', 状态: '#7c8a8c',
  仓库: '#54765c', 库区: '#8b9961', 资料分类: '#849aab' }
const scopes = computed(() => [...(props.libraries || ['personal']), 'all'])
const label = value => value === 'all' ? '全部授权资料' : value === 'system' ? '公共资料' : value === 'personal' ? '个人资料' : `岗位资料 · ${props.roleLabel}`
const edges = computed(() => (graph.value?.edges || []).filter(edge => !businessOnly.value || edge.kind === 'fact'))
const nodes = computed(() => {
  if (!businessOnly.value) return graph.value?.nodes || []
  const connected = new Set(edges.value.flatMap(edge => [edge.source, edge.target]))
  return (graph.value?.nodes || []).filter(node => connected.has(node.id))
})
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
const short = (text, length = 12) => text.length > length ? text.slice(0, length) + '…' : text
const escape = value => String(value).replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]))

function choose(kind, id) { selected.value = { kind, id }; sourceLimit.value = 8 }
function render(reset = false) {
  if (!canvas.value || disposed) return
  if (!chart || reset) {
    chart?.dispose()
    observer?.disconnect()
    chart = init(canvas.value)
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(canvas.value)
    chart.on('click', params => choose(params.dataType === 'edge' ? 'edge' : 'node', params.data.id))
  }
  const family = getComputedStyle(canvas.value).fontFamily
  chart.setOption({
    animation: false,
    tooltip: { confine: true, formatter: params => params.dataType === 'edge'
      ? `${escape(nodeMap.value.get(params.data.source)?.label || '')}<br/>${escape(params.data.relationLabel)} → ${escape(nodeMap.value.get(params.data.target)?.label || '')}`
      : `${escape(params.data.type)}<br/><strong>${escape(params.data.title)}</strong>`, textStyle: { fontFamily: family } },
    series: [{ type: 'graph', layout: 'force', roam: true, draggable: true,
      zoom: nodes.value.length > 65 ? 0.48 : nodes.value.length > 30 ? 0.68 : 0.9,
      top: 55, bottom: 70, left: 25, right: 25,
      scaleLimit: { min: 0.2, max: 3.5 }, edgeSymbol: ['none', 'arrow'], edgeSymbolSize: [0, 5],
      force: { repulsion: 230, gravity: 0.08, edgeLength: [75, 135], layoutAnimation: false },
      emphasis: { focus: 'adjacency', label: { show: true }, lineStyle: { width: 3, opacity: 1 } },
      label: { show: true, position: 'bottom', color: '#334b40', fontSize: 11, fontFamily: family,
        formatter: params => short(params.data.title, params.data.type === '资料' ? 9 : 14) },
      data: nodes.value.map(({ label: title, ...node }) => ({ ...node, name: node.id, title,
        label: { show: node.kind !== 'document' },
        symbol: node.kind === 'document' ? 'roundRect' : 'circle',
        symbolSize: node.kind === 'document' ? [26, 21] : Math.min(43, 20 + Math.sqrt(node.degree || 1) * 3),
        itemStyle: { color: colors[node.type] || '#79988a', borderColor: '#fff', borderWidth: 2 } })),
      links: edges.value.map(edge => ({ ...edge,
        relationLabel: edge.label,
        label: { show: edge.kind === 'fact', formatter: edge.label, fontSize: 10, color: '#697d72', fontFamily: family },
        lineStyle: { color: edge.kind === 'fact' ? '#719686' : '#c3cfc8', opacity: edge.kind === 'fact' ? 0.78 : 0.32,
          width: edge.kind === 'fact' ? 1.5 : 0.7, curveness: 0.08 } }))
    }]
  }, { notMerge: true })
}
function zoom(ratio) {
  chart?.dispatchAction({ type: 'graphRoam', zoom: ratio,
    originX: canvas.value.clientWidth / 2, originY: canvas.value.clientHeight / 2 })
}
async function load(quiet = false) {
  clearTimeout(pollTimer)
  request?.abort()
  const current = new AbortController()
  request = current
  loading.value = true
  error.value = ''
  if (!quiet) { selected.value = null; stamp = '' }
  try {
    const result = await knowledgeApi.graph({ library: scope.value, roleCode: props.roleCode,
      q: query.value.trim(), documentId: documentId.value, limit: 160 }, current.signal)
    if (current.signal.aborted || disposed) return
    const nextStamp = JSON.stringify([result.lastSyncedAt, result.status, result.nodes.map(node => node.id), result.edges.map(edge => edge.id)])
    graph.value = result
    if (!documentId.value) documentChoices.value = result.documents
    if (stamp !== nextStamp) { stamp = nextStamp; await nextTick(); render() }
    pollTimer = setTimeout(() => load(true), result.status === 'syncing' ? 2500 : 15000)
  } catch (cause) {
    if (current.signal.aborted || disposed) return
    graph.value = null
    selected.value = null
    error.value = cause.message
    chart?.clear()
  } finally {
    if (request === current && !disposed) loading.value = false
  }
}
function changeScope() { documentId.value = ''; documentChoices.value = []; load() }
watch(() => props.roleCode, () => { graph.value = null; documentId.value = ''; documentChoices.value = []; chart?.clear(); load() })
watch(businessOnly, () => { selected.value = null; render() })
onMounted(() => load())
onBeforeUnmount(() => { disposed = true; request?.abort(); clearTimeout(pollTimer); observer?.disconnect(); chart?.dispose() })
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
    <p v-if="error" class="graph-error" role="alert">{{ error }}<button type="button" @click="load()">重新连接</button></p>
    <p v-if="graph?.status === 'syncing'" class="graph-notice" role="status">资料正在同步，已展示当前生效版本的图谱。</p>
    <div class="graph-workspace">
      <div class="graph-stage">
        <div ref="canvas" class="graph-canvas" role="img" aria-label="可拖动、缩放的资料知识关系图，点击节点或连线查看原文依据" />
        <div v-if="loading && !graph" class="graph-empty" role="status">正在加载知识图谱…</div>
        <div v-else-if="!loading && !nodes.length && !error" class="graph-empty">{{ query ? '没有匹配的实体，请调整关键词。' : businessOnly ? '当前范围尚无明确的业务关系，可取消筛选查看资料关联。' : '当前范围暂无可展示的图谱，资料同步完成后自动更新。' }}</div>
        <div class="graph-view-tools"><button type="button" aria-label="放大知识图谱" @click="zoom(1.2)"><ZoomIn /></button><button type="button" aria-label="缩小知识图谱" @click="zoom(0.8)"><ZoomOut /></button><button type="button" @click="render(true)">重置视图</button></div>
        <div class="graph-legend"><span v-for="type in shownTypes" :key="type"><i :style="{ background: colors[type] || '#79988a' }" />{{ type }}</span></div>
        <p class="graph-help">滚轮缩放 · 拖动空白处平移 · 拖动节点调整布局</p>
      </div>
      <aside class="graph-inspector" aria-label="图谱关系与原文">
        <template v-if="selectedNode || selectedEdge">
          <button type="button" class="graph-back" @click="selected = null">← 返回实体列表</button>
          <small>{{ selectedNode?.type || '业务关联' }}</small><h3>{{ selectedNode?.label || selectedEdge?.label }}</h3>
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
.graph-workspace { display: grid; grid-template-columns: minmax(0,1fr) 300px; border-top: 1px solid var(--line); }
.graph-stage { min-width: 0; position: relative; background-color: #f7faf7; background-image: radial-gradient(#d8e3db 1px,transparent 1px); background-size: 22px 22px; }
.graph-canvas { height: 650px; width: 100%; font-family: inherit; } .graph-empty { position: absolute; inset: 40% 20px auto; text-align: center; color: var(--muted); font-size: 13px; pointer-events: none; }
.graph-view-tools { position: absolute; display: flex; gap: 6px; top: 14px; left: 14px; } .graph-legend { display: flex; flex-wrap: wrap; gap: 7px 12px; position: absolute; bottom: 39px; left: 18px; right: 18px; font-size: 11px; pointer-events: none; }
.graph-legend span { display: inline-flex; align-items: center; gap: 5px; } i { display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; } .graph-help { position: absolute; bottom: 13px; left: 18px; font-size: 11px; color: #7d8e82; pointer-events: none; }
.graph-inspector { border-left: 1px solid var(--line); padding: 19px 17px; max-height: 650px; overflow-y: auto; } .graph-inspector > small { display: block; color: var(--accent); margin-bottom: 7px; font-size: 12px; }
.graph-back { font-size: 12px; border: 0; padding: 0; margin-bottom: 16px; }
.graph-node-picker { display: grid; gap: 7px; margin-top: 20px; } .graph-quick { display: grid; gap: 8px; margin-top: 18px; } .graph-quick button { display: flex; align-items: center; gap: 8px; text-align: left; overflow-wrap: anywhere; color: var(--ink); font-size: 12px; }
.graph-relations { display: grid; gap: 5px; max-height: 200px; overflow-y: auto; } .graph-relations button { text-align: left; font-size: 12px; overflow-wrap: anywhere; color: var(--ink); } .graph-relations b { font-weight: 500; color: var(--accent); margin-right: 4px; }
.graph-source { margin: 10px 0; padding: 12px; border: 1px solid var(--line); border-radius: 8px; background: #f7faf7; } .graph-source strong { display: block; font-size: 12px; overflow-wrap: anywhere; } .graph-source small { display: block; color: var(--muted); font-size: 11px; line-height: 1.6; margin-top: 5px; } blockquote { font-size: 12px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; margin: 9px 0; max-height: 230px; overflow-y: auto; } .graph-source button { padding: 4px 0; border: 0; font-size: 12px; background: transparent; }
.graph-notice,.graph-error { padding: 10px 20px; font-size: 13px; line-height: 1.7; background: #f4f7ec; color: #72804d; } .graph-error { color: #a2574d; background: #fbf1ee; } .graph-error button { margin-left: 12px; } .relationship-path { overflow-wrap: anywhere; }
@media(max-width:1100px) { .graph-workspace { grid-template-columns: minmax(0,1fr) 260px; } .graph-canvas { height: 580px; } }
@media(max-width:850px) { .graph-workspace { grid-template-columns: 1fr; } .graph-inspector { max-height: 500px; border-left: 0; border-top: 1px solid var(--line); } .graph-heading { align-items: start; flex-direction: column; } .graph-canvas { height: 480px; } }
</style>
