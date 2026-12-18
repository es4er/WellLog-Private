<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ChatDotRound, Collection, Delete, Document, Download, Files, Plus, Refresh, Upload } from '@element-plus/icons-vue'
import { knowledgeApi } from '../api/knowledge'
import KnowledgeGraph from '../components/KnowledgeGraph.vue'
import { useSession } from '../composables/useSession'
import { knowledgeRoles, knowledgeLibraryLabels as labels } from '../data/knowledgeLibraries'
import { citedPaths } from '../utils/graphEvidence'

const formats = ['pdf', 'docx', 'txt', 'md']
const route = useRoute()
const { activeRoleId } = useSession()
const preferredRole = computed(() => (
  activeRoleId.value === 'admin' ? route.query.demoRole || 'admin' : activeRoleId.value
).toString().toUpperCase())
const activeJobRole = ref(preferredRole.value)
const statusLabels = { pending: '排队中', indexing: '索引中', ready: '已就绪', failed: '构建失败' }
const graphStatusLabels = {
  disabled: '未启用',
  pending: '排队中',
  syncing: '同步中',
  ready: '已同步',
  failed: '构建失败'
}
const strategyLabels = {
  rag: '普通 RAG（仅向量索引）',
  rag_graph: 'RAG＋GraphRAG（向量＋知识图谱）'
}
const answerLabels = {
  answered: '依据资料作答',
  insufficient_evidence: '证据不足',
  needs_clarification: '需要补充问题',
  stale: '来源已更新'
}
const retrievalModeLabels = {
  vector: 'VectorRAG · 向量检索',
  graph: 'GraphRAG · 图谱检索',
  hybrid: 'HybridRAG · 混合检索'
}
const settings = ref(null)
const settingsLoading = ref(true)
const settingsError = ref('')
const documents = ref([])
const retrievalMode = ref('vector')
const modeOptions = [
  { value: 'vector', label: '向量 RAG' },
  { value: 'graph', label: 'GraphRAG' },
  { value: 'hybrid', label: 'HybridRAG' },
]
const documentsLoading = ref(false)
const documentsError = ref('')
const requestedView = String(route.query.view || '')
const activeView = ref(['documents', 'chat', 'graph'].includes(requestedView) ? requestedView : 'documents')
const activeLibrary = ref('role')
const chatScope = ref('all')
const search = ref('')
const question = ref('')
const chatError = ref('')
const askPending = ref(false)
const answerElapsed = ref(0)
const fileInput = ref(null)
const working = ref(false)
const downloading = ref('')
const sourcePanel = ref(null)
const transcript = ref(null)
const threads = ref({ personal: [], system: [] })
const selectedAnswer = ref(null)
const graphHighlight = ref(null)
const graphEvidencePaths = ref([])
const graphContext = ref(null)

// Upload & strategy dialog state (Task A1)
const uploadDialogVisible = ref(false)
const uploadTargetDoc = ref(null)
const selectedFile = ref(null)
const selectedStrategy = ref('rag_graph')

// Status detail drawer state (Task A3)
const detailDrawerVisible = ref(false)
const detailDocId = ref('')
const detailDoc = computed(() => documents.value.find(d => d.id === detailDocId.value) || null)

let fileTarget
let settingsRequest
let documentRequest
let answerRequest
let answerTimer
let pollTimer
let messageSequence = 0
let disposed = false

const systemAccess = computed(() => settings.value?.systemAccess ?? 'none')

// 监听 activeView 变化，切换模式时清除 graphHighlight
watch(activeView, (newView) => {
  if (newView !== 'graph') {
    graphHighlight.value = null
  }
})
const availableRoles = computed(() => settings.value?.availableRoleCodes ?? [])
const roleLabel = computed(() => knowledgeRoles[activeJobRole.value]?.label || '未分配岗位')
const libraries = computed(() => systemAccess.value === 'none' ? ['personal'] : ['system', ...(availableRoles.value.length ? ['role'] : []), 'personal'])
const canWrite = computed(() => activeLibrary.value === 'personal' || (
  activeLibrary.value === 'role' ? settings.value?.canManageRoleDocuments : systemAccess.value === 'write'
))
const categories = computed(() => [
  { id: 'system', label: '公共资料', description: '各岗位共享阅读，统一查阅通用制度与系统操作说明。', examples: ['通用制度', '系统操作说明'], access: '各岗位共享 · 管理员维护' },
  { id: 'role', label: '岗位资料', description: `面向${roleLabel.value}，按岗位授权查阅对应业务资料。`, examples: knowledgeRoles[activeJobRole.value]?.examples || [], access: `${roleLabel.value}可读 · 管理员维护` },
  { id: 'personal', label: '个人资料', description: '按账号独立保存个人笔记与参考文件，仅本人可见。', examples: ['个人工作笔记', '个人参考文件'], access: '仅所属账号可见 · 本人维护' }
])
const selectedCategory = computed(() => categories.value.find(item => item.id === activeLibrary.value))
const threadKey = (scope = chatScope.value, role = activeJobRole.value) => ['role', 'all'].includes(scope) ? `${scope}:${role}` : scope
const documentCount = (library) => documents.value.filter(item => item.library === library).length
const libraryDocuments = computed(() => documents.value.filter((item) => item.library === activeLibrary.value))
const visibleDocuments = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  return libraryDocuments.value.filter((item) => item.fileName.toLocaleLowerCase().includes(term))
})
const activeCount = computed(() => libraryDocuments.value.filter((item) => item.activeVersion).length)
const indexingCount = computed(() => libraryDocuments.value.filter((item) => isIndexing(item)).length)
const maxUploadBytes = computed(() => settings.value?.maxUploadBytes ?? 10 * 1024 * 1024)
const maxQuestionLength = computed(() => settings.value?.maxQuestionLength ?? 1200)
const visibleMessages = computed(() => threads.value[threadKey()] || [])
const displayedCitations = computed(() => {
  const chosen = visibleMessages.value.find((message) => message.id === selectedAnswer.value)
  return chosen?.citations ?? [...visibleMessages.value].reverse().find((message) => message.citations?.length)?.citations ?? []
})
const displayedAnswer = computed(() => visibleMessages.value.find((message) => message.id === selectedAnswer.value)
  ?? [...visibleMessages.value].reverse().find((message) => message.citations?.length) ?? null)

const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })

function formattedDate(value) {
  const date = new Date(value)
  return value && !Number.isNaN(date.getTime()) ? dateTime.format(date) : '—'
}

function extension(name) {
  return name.slice(name.lastIndexOf('.') + 1).toLowerCase()
}

function isIndexing(item) {
  return ['pending', 'indexing'].includes(item.status) || ['pending', 'syncing'].includes(item.graphStatus)
}

function modeLabel(mode) {
  return mode === 'dify' ? 'Dify 工作流' : 'WellLog RAG'
}

function answerModeKey(message) {
  return message?.retrievalMode || message?.requestedMode || ''
}

function answerModeLabel(message) {
  return retrievalModeLabels[answerModeKey(message)] || ''
}

function retrievalStatusLabel(status) {
  return { complete: '双路检索完成', partial: '部分检索可用', unavailable: '检索不可用' }[status] ?? ''
}

function routeStatusLabel(status) {
  return { success: '有证据', no_evidence: '无相关证据', unavailable: '不可用' }[status] ?? status
}

function invalidateCitations() {
  const activeVersions = new Map(documents.value.map((item) => [item.id, item.activeVersion]))
  let stale = false
  for (const [key, messages] of Object.entries(threads.value)) {
    if (key.includes(':') && !key.endsWith(`:${activeJobRole.value}`)) continue
    for (const message of messages) {
      if (!message.citations?.some((citation) => activeVersions.get(citation.documentId) !== citation.version)) continue
      message.content = '引用资料已更新或移除，请重新提问。'
      message.citations = []
      message.graphRefs = null
      message.status = 'stale'
      stale = true
    }
  }
  if (stale) clearEvidenceMode()
}

function scheduleRefresh() {
  const building = documents.value.some(isIndexing)
  const showingCitations = activeView.value === 'chat' && displayedCitations.value.length > 0
  if (building || showingCitations) pollTimer = setTimeout(() => refreshDocuments({ quiet: true }), building ? 2200 : 6000)
}

async function refreshDocuments({ quiet = false } = {}) {
  if (disposed) return
  clearTimeout(pollTimer)
  documentRequest?.abort()
  const request = new AbortController()
  documentRequest = request
  if (!quiet) documentsLoading.value = true
  try {
    const latest = await knowledgeApi.documents('all', request.signal, activeJobRole.value)
    if (request.signal.aborted) return
    documents.value = latest
    documentsError.value = ''
    invalidateCitations()
  } catch (error) {
    if (!request.signal.aborted && !quiet) documentsError.value = error.message
  } finally {
    if (documentRequest === request && !disposed) {
      documentRequest = null
      documentsLoading.value = false
      scheduleRefresh()
    }
  }
}

async function loadSettings() {
  settingsRequest?.abort()
  const request = new AbortController()
  settingsRequest = request
  settingsLoading.value = true
  settingsError.value = ''
  try {
    const nextSettings = await knowledgeApi.settings(request.signal)
    if (request.signal.aborted) return
    if (nextSettings.systemAccess === 'none') {
      chatScope.value = 'personal'
    } else if (!settings.value) {
      chatScope.value = 'all'
    }
    settings.value = nextSettings
    activeJobRole.value = nextSettings.availableRoleCodes?.includes(preferredRole.value)
      ? preferredRole.value : nextSettings.availableRoleCodes?.[0] || ''
    if (!libraries.value.includes(activeLibrary.value)) activeLibrary.value = libraries.value[0]
    await refreshDocuments()
  } catch (error) {
    if (!request.signal.aborted) settingsError.value = error.message
  } finally {
    if (!request.signal.aborted) settingsLoading.value = false
  }
}

function clearEvidenceMode() {
  graphHighlight.value = null
  graphEvidencePaths.value = []
}

function openView(view, preserveEvidence = false) {
  // 直接进入知识图谱时清除对话遗留的证据路径状态，恢复普通完整图谱。
  if (view === 'graph' && !preserveEvidence) clearEvidenceMode()
  activeView.value = view
  clearTimeout(pollTimer)
  if (settings.value && !documentRequest) refreshDocuments({ quiet: true })
}

function chooseLibrary(library) {
  if (!libraries.value.includes(library)) return
  activeLibrary.value = library
  search.value = ''
}

function openUploadDialog(document = null) {
  if (working.value || !canWrite.value) return
  uploadTargetDoc.value = document
  selectedFile.value = null
  selectedStrategy.value = document?.buildStrategy || 'rag_graph'
  if (fileInput.value) fileInput.value.value = ''
  uploadDialogVisible.value = true
}

function handleFileSelect(event) {
  selectedFile.value = null
  const file = event.target.files?.[0]
  if (!file) return
  if (!formats.includes(extension(file.name))) {
    ElMessage.error('请选择 PDF、DOCX、TXT 或 Markdown 文件。')
    event.target.value = ''
    return
  }
  if (file.size === 0 || file.size > maxUploadBytes.value) {
    ElMessage.error(`文件大小须大于 0，且不超过 ${maxUploadBytes.value / (1024 * 1024)} MB。`)
    event.target.value = ''
    return
  }
  selectedFile.value = file
}

async function submitUpload() {
  if (!selectedFile.value || working.value) {
    ElMessage.warning('请先选择要上传的文件。')
    return
  }
  working.value = true
  try {
    if (uploadTargetDoc.value?.id) {
      await knowledgeApi.replace(uploadTargetDoc.value.id, selectedFile.value, selectedStrategy.value)
      ElMessage.success('新版已提交，后台正在构建索引。')
    } else {
      await knowledgeApi.upload(selectedFile.value, activeLibrary.value, activeJobRole.value, selectedStrategy.value)
      ElMessage.success('资料已上传，后台正在构建索引。')
    }
    uploadDialogVisible.value = false
    selectedFile.value = null
    await refreshDocuments()
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    working.value = false
  }
}

async function retryIndex(document) {
  if (working.value || !canWrite.value) return
  working.value = true
  try {
    await knowledgeApi.retry(document.id)
    ElMessage.success('向量索引任务已重新排队。')
    await refreshDocuments()
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    working.value = false
  }
}

async function retryGraphIndex(document) {
  if (working.value || !canWrite.value) return
  working.value = true
  try {
    await knowledgeApi.retryGraph(document.id)
    ElMessage.success('知识图谱同步任务已重新触发。')
    await refreshDocuments()
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    working.value = false
  }
}

function openStatusDrawer(document) {
  detailDocId.value = document.id
  detailDrawerVisible.value = true
}

async function removeDocument(document) {
  if (working.value || !canWrite.value) return
  try {
    await ElMessageBox.confirm(`删除「${document.fileName}」后，资料与对应索引将一并移除。`, '删除资料', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  working.value = true
  try {
    await knowledgeApi.remove(document.id)
    documents.value = documents.value.filter((item) => item.id !== document.id)
    invalidateCitations()
    ElMessage.success('资料已删除。')
    await refreshDocuments()
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    working.value = false
  }
}

async function downloadDocument(documentId, fileName, version) {
  if (downloading.value) return
  downloading.value = documentId
  try {
    const blob = await knowledgeApi.download(documentId, version)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = fileName
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    downloading.value = ''
  }
}

function citedParts(message) {
  const ids = new Set(message.citations?.map((citation) => citation.id))
  return message.content.split(/(\[S\d+\])/).map((text) => {
    const id = text.slice(1, -1)
    return { text, citationId: ids.has(id) ? id : null }
  })
}

function focusSources(message, citationId) {
  selectedAnswer.value = message.id
  nextTick(() => {
    const source = citationId
      ? sourcePanel.value?.querySelector(`[data-source-id="${citationId}"]`)
      : sourcePanel.value
    source?.focus()
  })
}

function graphPathFor(message) {
  if (!message?.graphRefs?.paths?.length) return null
  const ids = new Set((message.citations || []).flatMap(citation => citation.pathIds || []))
  return message.graphRefs.paths.find(path => ids.has(path.pathId)) || null
}

function hasGraphPath(message) {
  return Boolean(graphPathFor(message))
}

function viewGraphPath(message) {
  const path = graphPathFor(message)
  if (!path) return
  selectedAnswer.value = message.id
  graphEvidencePaths.value = citedPaths(message)
  graphHighlight.value = { ...path, library: message.library, roleCode: message.roleCode || undefined }
  openView('graph', true)
  nextTick(() => document.querySelector('.graph-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
}

function exitEvidenceMode() {
  clearEvidenceMode()
}

function askAboutNode(node) {
  if (!node?.id) return
  if (libraries.value.includes(node.library)) chatScope.value = node.library
  else if (node.library === 'all' && systemAccess.value !== 'none') chatScope.value = 'all'
  graphContext.value = {
    nodeId: node.id,
    label: node.label,
    entityType: node.type,
    entityName: node.label,
    source: 'graph'
  }
  clearEvidenceMode()
  chatError.value = ''
  openView('chat')
  nextTick(() => document.getElementById('knowledge-question')?.focus())
}

function newConversation() {
  if (askPending.value) return
  threads.value[threadKey()] = []
  selectedAnswer.value = null
  clearEvidenceMode()
  graphContext.value = null
  chatError.value = ''
}

function changeScope() {
  selectedAnswer.value = null
  // 节点来自原资料范围；切换检索范围后不能沿用旧的节点引用。
  graphContext.value = null
  clearEvidenceMode()
  chatError.value = ''
}

function scrollToLatest() {
  nextTick(() => {
    if (transcript.value) transcript.value.scrollTop = transcript.value.scrollHeight
  })
}

async function ask() {
  const text = question.value.trim()
  if (!text || askPending.value || !settings.value) return
  const scope = chatScope.value
  const mode = retrievalMode.value
  const role = activeJobRole.value || undefined
  const context = graphContext.value
  graphHighlight.value = null
  const key = threadKey(scope)
  if (!threads.value[key]) threads.value[key] = []
  const messages = threads.value[key]
  const history = messages.slice(-8).map(({ role, content }) => ({ role, content: content.slice(0, maxQuestionLength.value) }))
  const request = new AbortController()
  answerRequest = request
  askPending.value = true
  const startedAt = performance.now()
  answerElapsed.value = 0
  clearInterval(answerTimer)
  answerTimer = setInterval(() => {
    answerElapsed.value = Math.floor((performance.now() - startedAt) / 1000)
  }, 1000)
  chatError.value = ''
  question.value = ''
  messages.push({ id: ++messageSequence, role: 'user', content: text })
  scrollToLatest()
  try {
    const result = await knowledgeApi.ask({
      library: scope, roleCode: role, question: text, history, retrievalMode: mode,
      graphContext: context ? {
        nodeId: context.nodeId,
        label: context.label,
        entityType: context.entityType,
        entityName: context.entityName,
        source: context.source
      } : undefined
    }, request.signal)
    if (request.signal.aborted) return
    const answer = {
      id: ++messageSequence,
      role: 'assistant',
      content: result.answer,
      citations: result.citations,
      status: result.status,
      mode: result.mode,
      retrievalMode: result.retrievalMode || mode,
      requestedMode: mode,
      retrievalStatus: result.retrievalStatus,
      retrievalDetails: result.retrievalDetails,
      graphRefs: result.graphRefs,
      library: scope,
      roleCode: role,
      message: result.message,
      elapsedSeconds: ((performance.now() - startedAt) / 1000).toFixed(1)
    }
    messages.push(answer)
    selectedAnswer.value = answer.id
    graphContext.value = null
    await refreshDocuments({ quiet: true })
  } catch (error) {
    if (request.signal.aborted) return
    messages.pop()
    question.value = text
    chatError.value = error.message
  } finally {
    if (!disposed && answerRequest === request) {
      clearInterval(answerTimer)
      answerRequest = null
      askPending.value = false
      scrollToLatest()
    }
  }
}

watch(activeJobRole, () => {
  selectedAnswer.value = null
  graphHighlight.value = null
  graphContext.value = null
  if (!settingsLoading.value && settings.value) {
    documents.value = []
    refreshDocuments()
  }
})
watch(preferredRole, () => {
  answerRequest?.abort()
  clearInterval(answerTimer)
  askPending.value = false
  question.value = ''
  documents.value = []
  selectedAnswer.value = null
  graphHighlight.value = null
  graphContext.value = null
  loadSettings()
})
onMounted(loadSettings)
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(pollTimer)
  clearInterval(answerTimer)
  settingsRequest?.abort()
  documentRequest?.abort()
  answerRequest?.abort()
})
</script>

<template>
  <section class="knowledge-page">
    <header class="knowledge-header">
      <div>
        <h1>{{ roleLabel }}资料库</h1>
        <p>公共资料共享、岗位资料按角色授权、个人资料仅本人可见。</p>
      </div>
      <span v-if="settings" class="mode-chip"><span></span>{{ modeLabel(settings.mode) }}</span>
    </header>

    <div v-if="settingsLoading" class="knowledge-panel empty-panel" role="status">正在连接资料库…</div>
    <div v-else-if="settingsError" class="knowledge-panel empty-panel">
      <p role="alert">{{ settingsError }}</p>
      <button class="secondary-button" type="button" @click="loadSettings">重新连接</button>
    </div>

    <template v-else>
      <section class="library-categories" aria-label="资料分类">
        <button
          v-for="category in categories" :key="category.id" type="button"
          class="library-category" :class="{ selected: activeLibrary === category.id }"
          :aria-label="'查看' + category.label"
          :aria-pressed="activeLibrary === category.id" :disabled="!libraries.includes(category.id)"
          @click="chooseLibrary(category.id); openView('documents')"
        >
          <span class="library-category-heading"><strong>{{ category.label }}</strong><span>{{ documentCount(category.id) }} 份</span></span>
          <span class="library-category-description">{{ category.description }}</span>
          <span class="library-category-examples"><span v-for="example in category.examples" :key="example">{{ example }}</span></span>
          <span class="library-category-access">{{ category.access }}</span>
        </button>
      </section>
      <div class="knowledge-role-context">
        <label v-if="settings.canManageRoleDocuments" class="scope-select">
          <span>查看岗位</span>
          <select v-model="activeJobRole" :disabled="askPending || working" aria-label="查看岗位">
            <option v-for="code in availableRoles" :key="code" :value="code">{{ knowledgeRoles[code]?.label || code }}</option>
          </select>
        </label>
        <span v-else>当前岗位：{{ roleLabel }}</span>
        <span>{{ activeLibrary === 'personal' ? '个人资料始终归属于实际登录账号。' : '公共与岗位资料由系统管理员统一维护。' }}</span>
      </div>
      <nav class="knowledge-navigation" aria-label="资料库功能">
        <button type="button" :aria-pressed="activeView === 'documents'" @click="openView('documents')">
          <Files aria-hidden="true" />资料管理
        </button>
        <button type="button" :aria-pressed="activeView === 'chat'" @click="openView('chat')">
          <ChatDotRound aria-hidden="true" />知识问答
        </button>
        <button type="button" :aria-pressed="activeView === 'graph'" @click="openView('graph')">
          <Collection aria-hidden="true" />知识图谱
        </button>
      </nav>

      <div v-if="activeView === 'documents'" class="knowledge-panel">
        <div class="panel-heading">
          <div>
            <h2>{{ labels[activeLibrary] }}<template v-if="activeLibrary === 'role'"> · {{ roleLabel }}</template></h2>
            <p>PDF、DOCX、TXT、Markdown · 单文件最多 {{ maxUploadBytes / (1024 * 1024) }} MB</p>
          </div>
          <button v-if="canWrite" type="button" class="primary-button" :disabled="working" @click="openUploadDialog()">
            <Upload aria-hidden="true" />{{ working ? '处理中…' : '上传资料' }}
          </button>
          <span v-else class="permission-label">只读访问</span>
        </div>

        <div class="document-toolbar">
          <div class="scope-buttons" aria-label="资料范围">
            <button
              v-for="library in libraries" :key="library" type="button"
              :aria-pressed="activeLibrary === library" @click="chooseLibrary(library)"
            >{{ labels[library] }}</button>
          </div>
          <div class="document-search">
            <label class="sr-only" for="knowledge-search">按文件名搜索</label>
            <input id="knowledge-search" v-model="search" type="search" placeholder="搜索文件名" />
            <button type="button" class="icon-button" aria-label="刷新资料" :disabled="documentsLoading" @click="refreshDocuments()">
              <Refresh aria-hidden="true" />
            </button>
          </div>
        </div>

        <p v-if="documentsError" class="error-text document-error" role="alert">{{ documentsError }}</p>
        <p class="library-scope-description">{{ selectedCategory?.description }}</p>
        <p class="document-summary" role="status">
          {{ libraryDocuments.length }} 份资料 · {{ activeCount }} 份可检索<span v-if="indexingCount"> · {{ indexingCount }} 份构建中</span>
        </p>

        <div v-if="documentsLoading && !documents.length" class="empty-panel" role="status">正在加载资料…</div>
        <div v-else-if="!visibleDocuments.length" class="empty-panel">
          <Collection class="empty-icon" aria-hidden="true" />
          <strong>{{ search ? '未找到匹配文件' : '这个资料库暂无文件' }}</strong>
          <p v-if="!search">建议收录：{{ selectedCategory?.examples.join('、') }}。</p>
          <p v-if="!search && canWrite">上传资料后，系统会自动按所选策略建立索引。</p>
        </div>

        <div v-else class="document-list">
          <div class="document-row column-head" aria-hidden="true">
            <span>文件</span><span>生效版本</span><span>向量索引</span><span>知识图谱</span><span>更新时间</span><span>操作</span>
          </div>
          <ul aria-label="资料文件">
            <li v-for="item in visibleDocuments" :key="item.id" class="document-row">
              <div class="document-name">
                <Document aria-hidden="true" />
                <div>
                  <strong :title="item.fileName">{{ item.fileName }}</strong>
                  <small>{{ extension(item.fileName).toUpperCase() }} · {{ item.buildStrategy === 'rag' ? '普通 RAG' : 'RAG+GraphRAG' }}</small>
                </div>
              </div>
              <div class="document-index">
                <small v-if="item.activeVersion && item.activeVersion === item.latestVersion">生效 v{{ item.activeVersion }}</small>
                <small v-else-if="item.activeVersion">最新提交 v{{ item.latestVersion }} / 向量生效 v{{ item.activeVersion }}</small>
                <small v-else>最新提交 v{{ item.latestVersion }}</small>
              </div>
              <div class="document-index">
                <button type="button" class="index-status status-clickable" :data-status="item.status" @click="openStatusDrawer(item)">
                  {{ statusLabels[item.status] ?? item.status }}
                </button>
                <small v-if="item.error" class="error-text">{{ item.error }}</small>
              </div>
              <div class="document-index">
                <button type="button" class="index-status status-clickable" :data-status="item.graphStatus || 'pending'" @click="openStatusDrawer(item)">
                  {{ graphStatusLabels[item.graphStatus] ?? item.graphStatus ?? '排队中' }}
                </button>
                <small v-if="item.graphError" class="error-text">{{ item.graphError }}</small>
              </div>
              <time :datetime="item.updatedAt">{{ formattedDate(item.updatedAt) }}</time>
              <div class="document-actions">
                <button
                  class="text-button" type="button" :aria-label="'下载 ' + item.fileName"
                  :disabled="Boolean(downloading)" @click="downloadDocument(item.id, item.fileName)"
                ><Download aria-hidden="true" />下载</button>
                <button v-if="canWrite" class="text-button" type="button" :aria-label="'更新 ' + item.fileName" :disabled="working" @click="openUploadDialog(item)">更新</button>
                <button v-if="canWrite && item.status === 'failed'" class="text-button" type="button" :aria-label="'重试向量 ' + item.fileName" :disabled="working" @click="retryIndex(item)">重试向量</button>
                <button v-if="canWrite && item.graphStatus === 'failed'" class="text-button" type="button" :aria-label="'重试图谱 ' + item.fileName" :disabled="working" @click="retryGraphIndex(item)">重试图谱</button>
                <button v-if="canWrite" class="text-button destructive" type="button" :aria-label="'删除 ' + item.fileName" :disabled="working" @click="removeDocument(item)">
                  <Delete aria-hidden="true" />删除
                </button>
              </div>
            </li>
          </ul>
        </div>
      </div>

      <KnowledgeGraph v-else-if="activeView === 'graph'" :role-code="activeJobRole" :role-label="roleLabel"
        :libraries="libraries" :downloading="Boolean(downloading)" :highlight-path="graphHighlight"
        :evidence-paths="graphEvidencePaths"
        @download="source => downloadDocument(source.documentId, source.fileName, source.version)"
        @ask-about-node="askAboutNode" @exit-evidence="exitEvidenceMode" />
      <div v-else class="question-workspace">
        <div class="knowledge-panel conversation">
          <div class="panel-heading">
            <div>
              <h2>知识问答</h2>
              <span v-if="settings" class="retrieval-mode-selector">
                <button
                  :class="{ 'selected': retrievalMode === 'vector' }"
                  @click="retrievalMode = 'vector'"
                  title="向量 RAG"
                >向量</button>
                <button
                  :class="{ 'selected': retrievalMode === 'graph' }"
                  @click="retrievalMode = 'graph'"
                  title="GraphRAG"
                >图谱</button>
                <button
                  :class="{ 'selected': retrievalMode === 'hybrid' }"
                  @click="retrievalMode = 'hybrid'"
                  title="HybridRAG"
                >混合</button>
              </span>
              <label class="scope-select">
                <span>检索范围</span>
                <select v-model="chatScope" :disabled="askPending" @change="changeScope">
                  <option value="personal">个人资料</option>
                  <option v-if="systemAccess !== 'none'" value="system">公共资料</option>
                  <option v-if="availableRoles.length" value="role">岗位资料 · {{ roleLabel }}</option>
                  <option v-if="systemAccess !== 'none'" value="all">全部授权资料</option>
                </select>
              </label>
            </div>
            <button type="button" class="secondary-button" :disabled="askPending || !visibleMessages.length" @click="newConversation">
              <Plus aria-hidden="true" />新对话
            </button>
          </div>

          <div ref="transcript" class="transcript" role="log" aria-label="问答记录">
            <div v-if="!visibleMessages.length" class="empty-panel chat-empty">
              <ChatDotRound class="empty-icon" aria-hidden="true" />
              <strong>向资料库提问</strong>
              <p>输入具体问题，回答会附上可核对的资料引用。</p>
            </div>

            <article v-for="message in visibleMessages" :key="message.id" class="chat-message" :data-role="message.role">
              <div class="message-meta">
                <strong>{{ message.role === 'user' ? '你' : modeLabel(message.mode) }}</strong>
                <span v-if="message.role === 'assistant' && answerModeLabel(message)" class="retrieval-mode-tag" :data-mode="answerModeKey(message)">{{ answerModeLabel(message) }}</span>
                <span v-if="message.status" class="answer-status" :data-status="message.status">{{ answerLabels[message.status] ?? message.status }}</span>
                <span v-if="message.retrievalStatus" class="retrieval-status" :data-retrieval="message.retrievalStatus">{{ retrievalStatusLabel(message.retrievalStatus) }}</span>
                <span v-if="message.elapsedSeconds" class="answer-duration">用时 {{ message.elapsedSeconds }} 秒</span>
              </div>
              <p v-if="message.retrievalStatus === 'partial' && message.retrievalDetails" class="partial-notice" role="status">
                部分检索可用：向量 {{ routeStatusLabel(message.retrievalDetails.vector?.status) }}，图谱 {{ routeStatusLabel(message.retrievalDetails.graph?.status) }}。
              </p>
              <p v-if="message.retrievalStatus && message.message" class="evidence-notice" role="status">{{ message.message }}</p>
              <p v-if="!message.citations?.length">{{ message.content }}</p>
              <p v-else><template v-for="(part, index) in citedParts(message)" :key="index"><button
                v-if="part.citationId" type="button" class="inline-citation"
                :aria-label="'查看引用 ' + part.citationId" @click="focusSources(message, part.citationId)"
              >{{ part.text }}</button><template v-else>{{ part.text }}</template></template></p>
              <p v-if="message.status === 'insufficient_evidence' && chatScope === 'personal' && systemAccess !== 'none'">
                当前只检索个人资料。查询公共或当前岗位资料时，可切换相应检索范围或选择「全部授权资料」。
              </p>
              <div v-if="message.citations?.length || hasGraphPath(message)" class="answer-actions">
                <button v-if="message.citations?.length" type="button" class="text-button citation-link" @click="focusSources(message)">
                  <Document aria-hidden="true" />查看 {{ message.citations.length }} 条引用
                </button>
                <button v-if="hasGraphPath(message)" type="button" class="text-button graph-path-button" @click="viewGraphPath(message)">
                  查看关系路径
                </button>
              </div>
            </article>
            <p v-if="askPending" class="query-pending" role="status">
              <span>正在检索授权资料并整理回答…</span>
              <span aria-hidden="true">已等待 {{ answerElapsed }} 秒</span>
            </p>
          </div>

          <form class="question-form" @submit.prevent="ask">
            <p v-if="chatError" class="error-text" role="alert">{{ chatError }}</p>
            <div v-if="graphContext" class="graph-context-chip">
              围绕对象：{{ graphContext.label }}
              <button type="button" class="text-button" @click="graphContext = null">取消</button>
            </div>
            <label class="sr-only" for="knowledge-question">你的问题</label>
            <textarea id="knowledge-question" v-model="question" :maxlength="maxQuestionLength" rows="3" placeholder="输入你想从资料中查询的问题" />
            <div class="composer-actions">
              <span>{{ question.length }} / {{ maxQuestionLength }}</span>
              <button type="submit" class="primary-button" :disabled="askPending || !question.trim()">{{ askPending ? '回答中…' : '发送问题' }}</button>
            </div>
          </form>
        </div>

        <aside ref="sourcePanel" class="knowledge-panel sources" tabindex="-1" aria-labelledby="knowledge-sources">
          <div class="panel-heading">
            <div>
              <h2 id="knowledge-sources">资料引用</h2>
              <p v-if="displayedCitations.length">{{ displayedCitations.length }} 条引用</p>
            </div>
          </div>
          <p v-if="!displayedCitations.length" class="sources-empty">回答引用的文件和原文片段会显示在这里。</p>
          <ol v-else class="source-list">
            <li v-for="citation in displayedCitations" :key="citation.id" :data-source-id="citation.id" class="source-card" tabindex="-1">
              <div class="source-title">
                <span class="source-id">{{ citation.id }}</span>
                <span class="source-type" :data-source-type="citation.sourceType || 'vector'">{{ citation.sourceType === 'graph' ? '图谱关系依据' : '文档依据' }}</span>
                <strong :title="citation.fileName">{{ citation.fileName }}</strong>
              </div>
              <p v-if="citation.sourceType === 'graph' && citation.subjectName" class="graph-relation">
                {{ citation.subjectName }} <b>{{ citation.predicate }}</b> {{ citation.objectName }}
              </p>
              <small>v{{ citation.version }}<template v-if="citation.location"> · {{ citation.location }}</template></small>
              <blockquote>{{ citation.excerpt }}</blockquote>
              <div class="citation-actions">
                <button
                  class="text-button citation-link" type="button" :aria-label="'下载引用原文 ' + citation.fileName"
                  :disabled="Boolean(downloading)" @click="downloadDocument(citation.documentId, citation.fileName, citation.version)"
                ><Download aria-hidden="true" />下载原文</button>
                <button v-if="hasGraphPath(displayedAnswer) && citation.pathIds?.length" type="button"
                  class="text-button graph-path-button" @click="viewGraphPath(displayedAnswer)">查看关系路径</button>
              </div>
            </li>
          </ol>
        </aside>
      </div>
    </template>

    <!-- Task A1: 上传/更新弹窗，选择支持的问答方式（构建策略） -->
    <el-dialog
      v-model="uploadDialogVisible"
      :title="uploadTargetDoc ? `更新资料：${uploadTargetDoc.fileName}` : `上传资料至${labels[activeLibrary]}`"
      width="480px"
      destroy-on-close
    >
      <div style="margin-bottom: 18px;">
        <label style="display: block; font-weight: 600; margin-bottom: 8px;">选择文件（PDF、DOCX、TXT、Markdown）</label>
        <input ref="fileInput" type="file" accept=".pdf,.docx,.txt,.md" @change="handleFileSelect" />
        <p v-if="selectedFile" style="margin: 6px 0 0; font-size: 12px; color: #315e48;">
          已选择：{{ selectedFile.name }}（{{ (selectedFile.size / 1024).toFixed(1) }} KB）
        </p>
      </div>

      <div>
        <label style="display: block; font-weight: 600; margin-bottom: 6px;">支持的问答方式（索引构建策略）</label>
        <div class="strategy-group">
          <label class="strategy-card" :class="{ active: selectedStrategy === 'rag_graph' }">
            <input v-model="selectedStrategy" type="radio" value="rag_graph" style="margin-top: 3px;" />
            <div>
              <strong>RAG＋GraphRAG</strong>
              <small>同时构建向量索引与知识图谱，支持文档问答、多跳关系路径查询与图谱可视化。</small>
            </div>
          </label>
          <label class="strategy-card" :class="{ active: selectedStrategy === 'rag' }">
            <input v-model="selectedStrategy" type="radio" value="rag" style="margin-top: 3px;" />
            <div>
              <strong>普通 RAG</strong>
              <small>仅构建向量索引，构建速度更快，不支持知识图谱关系抽取与 GraphRAG 问答。</small>
            </div>
          </label>
        </div>
      </div>

      <template #footer>
        <el-button @click="uploadDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="working" :disabled="!selectedFile" @click="submitUpload">
          {{ uploadTargetDoc ? '提交新版本' : '开始上传与构建' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Task A3 & A4: 索引与图谱任务详情抽屉 -->
    <el-drawer
      v-model="detailDrawerVisible"
      title="索引与图谱任务详情"
      size="400px"
    >
      <template v-if="detailDoc">
        <div class="drawer-section">
          <h4>基本信息与版本状态</h4>
          <div class="drawer-kv"><span>文件名</span><strong>{{ detailDoc.fileName }}</strong></div>
          <div class="drawer-kv"><span>所属资料库</span><span>{{ labels[detailDoc.library] }}</span></div>
          <div class="drawer-kv"><span>构建策略</span><span>{{ strategyLabels[detailDoc.buildStrategy] || detailDoc.buildStrategy }}</span></div>
          <div class="drawer-kv"><span>最新提交版本</span><span>v{{ detailDoc.latestVersion }}</span></div>
          <div class="drawer-kv"><span>向量生效版本</span><span>{{ detailDoc.activeVersion ? `v${detailDoc.activeVersion}` : '尚未生效' }}</span></div>
          <div class="drawer-kv"><span>最后更新时间</span><span>{{ formattedDate(detailDoc.updatedAt) }}</span></div>
        </div>

        <div class="drawer-section">
          <h4>向量索引任务（RAG）</h4>
          <div class="drawer-kv">
            <span>当前阶段</span>
            <span class="index-status" :data-status="detailDoc.status">{{ statusLabels[detailDoc.status] ?? detailDoc.status }}</span>
          </div>
          <div v-if="detailDoc.error" class="drawer-kv" style="flex-direction: column; gap: 4px;">
            <span>失败原因</span>
            <span class="error-text">{{ detailDoc.error }}</span>
          </div>
          <div v-if="canWrite && detailDoc.status === 'failed'" style="margin-top: 10px;">
            <el-button type="warning" size="small" :loading="working" @click="retryIndex(detailDoc)">重试向量构建</el-button>
          </div>
        </div>

        <div class="drawer-section">
          <h4>知识图谱任务（GraphRAG）</h4>
          <div class="drawer-kv">
            <span>当前阶段</span>
            <span class="index-status" :data-status="detailDoc.graphStatus || 'pending'">
              {{ graphStatusLabels[detailDoc.graphStatus] ?? detailDoc.graphStatus ?? '排队中' }}
            </span>
          </div>
          <div v-if="detailDoc.graphError" class="drawer-kv" style="flex-direction: column; gap: 4px;">
            <span>失败原因</span>
            <span class="error-text">{{ detailDoc.graphError }}</span>
          </div>
          <div v-if="detailDoc.buildStrategy === 'rag'" style="font-size: 12px; color: var(--muted); margin-top: 6px;">
            该资料上传时选择了“普通 RAG”，未启用图谱同步。如需启用，请点击“更新”并切换为 RAG＋GraphRAG。
          </div>
          <div v-if="canWrite && detailDoc.graphStatus === 'failed'" style="margin-top: 10px;">
            <el-button type="primary" size="small" :loading="working" @click="retryGraphIndex(detailDoc)">重试图谱构建</el-button>
          </div>
        </div>
      </template>
    </el-drawer>
  </section>
</template>

<style scoped src="./knowledge.css"></style>
