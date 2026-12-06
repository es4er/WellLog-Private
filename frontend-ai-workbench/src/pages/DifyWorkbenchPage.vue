<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { buildHeaders, forceReLogin } from '../api'
import { API_BASE } from '../api'
import './dify-workbench.css'

const catalog = ref(null)
const loadError = ref('')
const search = ref('')
const activeId = ref('overview')
const selectedId = ref('supervisor')
const zoom = ref(0.8)
const viewport = ref(null)
const settings = ref(null)
const settingsError = ref('')
const busy = ref(false)
const requestError = ref('')
const prepared = ref(null)
const result = ref(null)
const question = ref('综合分析当前业务情况，列出需要人工核实的风险和来源。')
const showConfig = ref(false)
const controllers = new Set()
let disposed = false
let observer

const workflows = computed(() => catalog.value?.workflows || [])
const filtered = computed(() => workflows.value.filter(flow => flow.name.includes(search.value.trim())))
const activeFlow = computed(() => workflows.value.find(flow => flow.id === activeId.value))
const overview = computed(() => activeId.value === 'overview')
const selectedFlow = computed(() => workflows.value.find(flow => flow.id === (overview.value ? selectedId.value : activeId.value)))
const selectedNode = computed(() => graph.value.nodes.find(node => node.id === selectedId.value))
const graph = computed(() => {
  if (overview.value) return {
    nodes: workflows.value.map((flow, index) => ({ id: flow.id, title: flow.name.replace('WellLog ', ''),
      kind: index === 0 ? 'supervisor' : 'expert', kindLabel: index === 0 ? '总协调' : '业务专家',
      x: index === 0 ? 30 : 420, y: index === 0 ? 360 : 30 + (index - 1) * 140,
      description: index === 0 ? '规则路由 · 汇合六个专家分支' : `${flow.nodes.length} 个节点 · 证据分析与引用校验` })),
    edges: workflows.value.slice(1).map(flow => ({ id: flow.id, source: 'supervisor', target: flow.id, branch: '' }))
  }
  const nodes = activeFlow.value?.nodes || []
  const minX = Math.min(0, ...nodes.map(n => n.x))
  const minY = Math.min(0, ...nodes.map(n => n.y))
  return { nodes: nodes.map(n => ({ ...n, x: n.x - minX + 30, y: n.y - minY + 30 })), edges: activeFlow.value?.edges || [] }
})
const bounds = computed(() => ({ width: Math.max(750, ...graph.value.nodes.map(n => n.x + 290)),
  height: Math.max(420, ...graph.value.nodes.map(n => n.y + 150)) }))
const relations = computed(() => graph.value.edges.filter(edge => edge.source === selectedId.value || edge.target === selectedId.value))
const canPrepare = computed(() => settings.value && (activeId.value === 'supervisor' || overview.value
  ? settings.value.allowedExperts.length > 0 : settings.value.allowedExperts.includes(activeId.value)))
const sourceStates = { ready: '证据就绪', empty: '暂无记录', too_large: '记录过大，未采用', unavailable: '来源暂不可用' }
const answerStates = { answered: '已返回回答', insufficient_evidence: '证据不足', needs_clarification: '需要补充', invalid_evidence: '证据无效', upstream_error: '来源异常' }
const expertNames = computed(() => Object.fromEntries(workflows.value.map(w => [w.id, w.name.replace('WellLog ', '').replace('专家', '')])))

function nodeTitle(id) { return graph.value.nodes.find(n => n.id === id)?.title || id }
function edgePath(edge) {
  const from = graph.value.nodes.find(n => n.id === edge.source)
  const to = graph.value.nodes.find(n => n.id === edge.target)
  if (!from || !to) return ''
  const x = from.x + 244, y = from.y + 50, tx = to.x, ty = to.y + 50
  const bend = Math.max(45, Math.abs(tx - x) / 2)
  return `M${x},${y} C${x + bend},${y} ${tx - bend},${ty} ${tx},${ty}`
}
function fit(readable = false) {
  if (!viewport.value) return
  zoom.value = Math.max(readable && !overview.value ? 0.55 : 0.12, Math.min(1, (viewport.value.clientWidth - 36) / bounds.value.width,
    (viewport.value.clientHeight - 36) / bounds.value.height))
  viewport.value.scrollTo(0, 0)
}
function changeZoom(delta) { zoom.value = Math.max(0.12, Math.min(1.6, zoom.value + delta)) }
async function openFlow(id) {
  if (busy.value) return
  activeId.value = id
  selectedId.value = id === 'overview' ? 'supervisor' : workflows.value.find(w => w.id === id)?.nodes[0]?.id
  showConfig.value = false
  await nextTick()
  fit(true)
}
async function request(path, body) {
  const controller = new AbortController()
  controllers.add(controller)
  try {
    const response = await fetch(`${API_BASE}/agent/dify${path}`, {
      method: body ? 'POST' : 'GET', headers: buildHeaders(body ? { 'Content-Type': 'application/json' } : {}),
      body: body ? JSON.stringify(body) : undefined, signal: controller.signal
    })
    if (response.status === 401) forceReLogin()
    const data = await response.json()
    if (!response.ok || data.code !== 200) throw new Error(data.message || '工作台服务暂不可用')
    return data.data
  } catch (error) {
    if (error instanceof TypeError) throw new Error('无法连接 Java 后端，请确认 8088 端口的服务已经启动')
    throw error
  } finally { controllers.delete(controller) }
}
async function loadSettings() {
  settingsError.value = ''
  try { settings.value = await request('/settings') }
  catch (error) { if (!disposed) settingsError.value = error.message }
}
async function collect(run = false) {
  if (busy.value || !canPrepare.value) return
  busy.value = true
  requestError.value = ''
  result.value = null
  prepared.value = null
  try {
    const data = await request(run ? '/run' : '/prepare', {
      workflow: overview.value ? 'supervisor' : activeId.value, question: question.value
    })
    if (run) { result.value = data; prepared.value = data.evidence }
    else prepared.value = data
  } catch (error) { if (!disposed) requestError.value = error.message }
  finally { busy.value = false }
}
watch([question, activeId], () => { prepared.value = null; result.value = null; requestError.value = '' })

onMounted(async () => {
  try {
    const response = await fetch('/dify-workflows/catalog.json')
    if (!response.ok) throw new Error('流程目录读取失败，请刷新页面。')
    catalog.value = await response.json()
    await nextTick()
    observer = new ResizeObserver(() => fit(true))
    if (viewport.value) observer.observe(viewport.value)
    fit()
  } catch (error) { loadError.value = error.message }
  if (!disposed) await loadSettings()
})
onBeforeUnmount(() => { disposed = true; observer?.disconnect(); controllers.forEach(c => c.abort()) })
</script>

<template>
  <main class="dify-page">
    <header class="dify-heading">
      <div><p class="dify-eyebrow">WELLLOG · 工作台编排</p><h1>Dify 工作流</h1>
        <p>查看总协调与六个业务专家的流程、证据来源和处理规则。</p></div>
      <a class="dify-button" href="/dify-workflows/welllog-workbench-drafts.zip" download>下载全部 DSL</a>
    </header>
    <div class="dify-notice" role="note">
      <strong>编排草稿</strong>
      <span>当前显示仓库中的流程定义。云端保存记录截至 {{ catalog?.cloudRecordDate || '—' }}，未记录发布或执行。
        总协调包含全部六个专家分支；独立出库、任务流程保留在本地。</span>
    </div>
    <p v-if="loadError" class="dify-error" role="alert">{{ loadError }}</p>
    <p v-else-if="!catalog" class="dify-muted">正在读取流程目录…</p>

    <section v-if="catalog" class="dify-studio" aria-label="工作流编排查看器">
      <aside class="dify-directory">
        <h2>工作流目录 <small>{{ workflows.length }}</small></h2>
        <input v-model="search" type="search" placeholder="搜索工作流" aria-label="搜索工作流" />
        <button class="dify-directory-item" :class="{ active: overview }" :disabled="busy" @click="openFlow('overview')">
          <strong>协作总览</strong><span>总协调 → 六个业务专家</span>
        </button>
        <button v-for="flow in filtered" :key="flow.id" class="dify-directory-item"
          :class="{ active: activeId === flow.id }" :disabled="busy" @click="openFlow(flow.id)">
          <strong>{{ flow.name.replace('WellLog ', '') }}</strong>
          <span>{{ flow.nodes.length }} 个节点 · {{ flow.url ? '云端草稿有记录' : '本地 DSL' }}</span>
        </button>
        <p v-if="!filtered.length" class="dify-muted">没有匹配的工作流。</p>
        <p class="dify-directory-note">总览展示业务分工。实际编排采用规则路由和内联专家分支。</p>
      </aside>

      <section class="dify-canvas-section">
        <header class="dify-canvas-heading"><div><h2>{{ overview ? '协作总览' : activeFlow?.name }}</h2>
          <span>{{ overview ? '业务关系示意 · 点击专家查看详情' : '实际 DSL 节点与连线 · 点击节点查看配置' }}</span></div>
          <button class="dify-button" @click="fit(false)">适应画布</button></header>
        <div ref="viewport" class="dify-viewport" tabindex="0" aria-label="工作流画布，可滚动查看">
          <div :style="{ width: `${bounds.width * zoom}px`, height: `${bounds.height * zoom}px` }">
            <div class="dify-graph" :style="{ width: `${bounds.width}px`, height: `${bounds.height}px`, transform: `scale(${zoom})` }">
              <svg :width="bounds.width" :height="bounds.height" aria-hidden="true">
                <defs><marker id="dify-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8" fill="#38958d" /></marker></defs>
                <path v-for="edge in graph.edges" :key="edge.id" :d="edgePath(edge)" fill="none" stroke="#38958d" stroke-width="2" marker-end="url(#dify-arrow)" />
              </svg>
              <button v-for="node in graph.nodes" :key="node.id" class="dify-node"
                :class="{ selected: selectedId === node.id }" :data-kind="node.kind"
                :style="{ left: `${node.x}px`, top: `${node.y}px` }" @click="selectedId = node.id; showConfig = false">
                <span class="dify-node-kind">{{ node.kindLabel }}</span><small>流程定义</small>
                <strong>{{ node.title }}</strong><span class="dify-node-description">{{ node.description || '点击查看输入与输出配置' }}</span>
              </button>
            </div>
          </div>
        </div>
        <footer class="dify-canvas-footer"><div><button aria-label="缩小画布" @click="changeZoom(-0.1)">−</button>
          <span>{{ Math.round(zoom * 100) }}%</span><button aria-label="放大画布" @click="changeZoom(0.1)">＋</button></div>
          <span>{{ graph.nodes.length }} 节点 · {{ graph.edges.length }} 连线</span></footer>
      </section>

      <aside class="dify-details" aria-label="节点详情">
        <h2>节点详情</h2>
        <template v-if="selectedNode">
          <span class="dify-badge">{{ selectedNode.kindLabel }}</span><h3>{{ selectedNode.title }}</h3>
          <p>{{ selectedNode.description }}</p>
          <button v-if="overview" class="dify-button dify-primary" :disabled="busy" @click="openFlow(selectedFlow.id)">查看实际编排 →</button>
          <dl class="dify-metadata"><dt>定义来源</dt><dd>仓库 DSL</dd><dt>节点 ID</dt><dd>{{ selectedNode.id }}</dd>
            <dt>执行记录</dt><dd>此查看器无节点执行回执</dd></dl>
          <h4>上下游关系</h4>
          <ul class="dify-relations"><li v-for="edge in relations" :key="edge.id">
            {{ edge.target === selectedId ? '上游' : '下游' }} · {{ nodeTitle(edge.target === selectedId ? edge.source : edge.target) }}
            <small v-if="edge.branch">{{ edge.branch }}</small></li></ul>
          <template v-if="!overview && selectedNode.config">
            <button class="dify-button" :aria-expanded="showConfig" @click="showConfig = !showConfig">{{ showConfig ? '收起' : '查看' }}节点配置</button>
            <pre v-if="showConfig" class="dify-code">{{ JSON.stringify(selectedNode.config, null, 2) }}</pre>
          </template>
        </template>
        <div v-if="selectedFlow" class="dify-flow-links"><h4>流程文件与编辑入口</h4>
          <a class="dify-button" :href="`/dify-workflows/${selectedFlow.file}`" download>下载此流程 DSL</a>
          <a v-if="selectedFlow.url" class="dify-button" :href="selectedFlow.url" target="_blank" rel="noopener noreferrer">在 Dify 中编辑 ↗</a>
          <p v-else>此独立应用因上次云端额度已满而保留在本地，其分支已包含在总协调中。</p>
          <details><summary>文件校验值</summary><code class="dify-hash">{{ selectedFlow.sha256 }}</code></details>
        </div>
      </aside>
    </section>

    <section class="dify-evidence-panel">
      <header><div><h2>业务证据与联调</h2><p>使用当前登录账号的真实岗位权限，从后端读取业务证据。</p></div>
        <span class="dify-badge">{{ settings?.available ? '后端已启用调用' : '草稿模式' }}</span></header>
      <p v-if="settingsError" class="dify-error" role="alert">{{ settingsError }}。仍可查看上方流程。<button class="dify-button" @click="loadSettings">重新连接</button></p>
      <p v-else-if="!settings" class="dify-muted">正在检查后端连接…</p>
      <p v-else-if="!canPrepare" class="dify-muted">当前岗位无此流程的数据权限，可查看编排定义。</p>
      <p v-else class="dify-muted">可读取：{{ settings.allowedExperts.map(id => expertNames[id]).join('、') }}。预览证据不会调用 Dify。</p>
      <label for="dify-question">分析问题</label>
      <textarea id="dify-question" v-model="question" rows="3" maxlength="2000" :disabled="busy" />
      <div class="dify-evidence-actions"><button class="dify-button dify-primary" :disabled="busy || !canPrepare || question.trim().length < 2" @click="collect(false)">
        {{ busy ? '处理中…' : '预览授权证据' }}</button>
        <button v-if="settings?.available && (overview || activeId === 'supervisor')" class="dify-button"
          :disabled="busy || !canPrepare || question.trim().length < 2" @click="collect(true)">调用已发布的总协调</button>
        <span v-if="!settings?.available" class="dify-muted">运行入口暂未启用</span></div>
      <p v-if="requestError" class="dify-error" role="alert">{{ requestError }}</p>
      <div v-if="prepared" class="dify-evidence-result" aria-live="polite">
        <p><strong>{{ result?.executed ? '本次分析使用的证据' : '已读取授权证据' }}</strong> · {{ new Date(prepared.collectedAt).toLocaleString() }}</p>
        <p v-if="!result?.executed" class="dify-muted">本次未执行 Dify 工作流。资料在当前页面内存中展示，刷新后清除。</p>
        <div class="dify-table-wrap"><table><thead><tr><th>专家</th><th>来源接口</th><th>读取状态</th><th>采用 / 返回条目</th><th>范围</th></tr></thead>
          <tbody><tr v-for="source in prepared.sources" :key="source.expert"><td>{{ expertNames[source.expert] }}</td><td><code>{{ source.source }}</code></td>
            <td>{{ sourceStates[source.state] || source.state }}</td><td>{{ source.included }} / {{ source.total }}</td><td>{{ source.truncated ? '部分记录已截断' : '选定业务字段' }}</td></tr></tbody></table></div>
        <p class="dify-muted">条目数按接口外层记录计算；工作台汇总对象计为一条。空记录或查询失败不能证明没有业务风险。</p>
        <details><summary>查看本次证据 JSON</summary><pre class="dify-code">{{ JSON.stringify(prepared.evidence, null, 2) }}</pre></details>
      </div>
      <article v-if="result" class="dify-answer" aria-live="polite"><h3>{{ answerStates[result.status] || result.status }}</h3>
        <p v-if="result.executed" class="dify-muted">运行 ID：{{ result.workflowRunId }} · {{ (result.elapsedMs / 1000).toFixed(1) }} 秒</p>
        <div class="dify-answer-text">{{ result.answer }}</div>
        <details v-for="id in result.citationIds" :key="id"><summary>来源 [{{ id }}]</summary><pre class="dify-code">{{ JSON.stringify(result.evidence.citations[id], null, 2) }}</pre></details>
      </article>
    </section>
  </main>
</template>
