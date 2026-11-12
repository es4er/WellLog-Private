<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ChatDotRound, Collection, Delete, Document, Download, Files, Plus, Refresh, Upload } from '@element-plus/icons-vue'
import { knowledgeApi } from '../api/knowledge'

const formats = ['pdf', 'docx', 'txt', 'md']
const labels = { personal: '个人资料', system: '系统资料', all: '全部授权资料' }
const statusLabels = { pending: '排队中', indexing: '索引中', ready: '已就绪', failed: '索引失败' }
const answerLabels = {
  answered: '依据资料作答',
  insufficient_evidence: '证据不足',
  needs_clarification: '需要补充问题',
  stale: '来源已更新'
}
const settings = ref(null)
const settingsLoading = ref(true)
const settingsError = ref('')
const documents = ref([])
const documentsLoading = ref(false)
const documentsError = ref('')
const activeView = ref('documents')
const activeLibrary = ref('personal')
const chatScope = ref('personal')
const search = ref('')
const question = ref('')
const chatError = ref('')
const askPending = ref(false)
const fileInput = ref(null)
const working = ref(false)
const downloading = ref('')
const sourcePanel = ref(null)
const transcript = ref(null)
const threads = ref({ personal: [], system: [], all: [] })
const selectedAnswer = ref(null)

let fileTarget
let settingsRequest
let documentRequest
let answerRequest
let pollTimer
let messageSequence = 0
let disposed = false

const systemAccess = computed(() => settings.value?.systemAccess ?? 'none')
const libraries = computed(() => systemAccess.value === 'none' ? ['personal'] : ['personal', 'system'])
const canWrite = computed(() => activeLibrary.value === 'personal' || systemAccess.value === 'write')
const libraryDocuments = computed(() => documents.value.filter((item) => item.library === activeLibrary.value))
const visibleDocuments = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  return libraryDocuments.value.filter((item) => item.fileName.toLocaleLowerCase().includes(term))
})
const activeCount = computed(() => libraryDocuments.value.filter((item) => item.activeVersion).length)
const indexingCount = computed(() => libraryDocuments.value.filter((item) => isIndexing(item)).length)
const maxUploadBytes = computed(() => settings.value?.maxUploadBytes ?? 10 * 1024 * 1024)
const maxQuestionLength = computed(() => settings.value?.maxQuestionLength ?? 1200)
const visibleMessages = computed(() => threads.value[chatScope.value])
const displayedCitations = computed(() => {
  const chosen = visibleMessages.value.find((message) => message.id === selectedAnswer.value)
  return chosen?.citations ?? [...visibleMessages.value].reverse().find((message) => message.citations?.length)?.citations ?? []
})

const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })

function formattedDate(value) {
  const date = new Date(value)
  return value && !Number.isNaN(date.getTime()) ? dateTime.format(date) : '—'
}

function extension(name) {
  return name.slice(name.lastIndexOf('.') + 1).toLowerCase()
}

function isIndexing(item) {
  return ['pending', 'indexing'].includes(item.status)
}

function modeLabel(mode) {
  return mode === 'dify' ? 'Dify 工作流' : 'WellLog RAG'
}

function invalidateCitations() {
  const activeVersions = new Map(documents.value.map((item) => [item.id, item.activeVersion]))
  for (const messages of Object.values(threads.value)) {
    for (const message of messages) {
      if (!message.citations?.some((citation) => activeVersions.get(citation.documentId) !== citation.version)) continue
      message.content = '引用资料已更新或移除，请重新提问。'
      message.citations = []
      message.status = 'stale'
    }
  }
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
    const latest = await knowledgeApi.documents('all', request.signal)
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
    await refreshDocuments()
  } catch (error) {
    if (!request.signal.aborted) settingsError.value = error.message
  } finally {
    if (!request.signal.aborted) settingsLoading.value = false
  }
}

function openView(view) {
  activeView.value = view
  clearTimeout(pollTimer)
  if (settings.value && !documentRequest) refreshDocuments({ quiet: true })
}

function chooseLibrary(library) {
  activeLibrary.value = library
  search.value = ''
}

function chooseFile(document) {
  if (working.value || !canWrite.value) return
  fileTarget = { id: document?.id, library: activeLibrary.value }
  fileInput.value.value = ''
  fileInput.value.click()
}

async function saveFile(event) {
  const file = event.target.files?.[0]
  if (!file || working.value) return
  if (!formats.includes(extension(file.name))) {
    ElMessage.error('请选择 PDF、DOCX、TXT 或 Markdown 文件。')
    return
  }
  if (file.size === 0 || file.size > maxUploadBytes.value) {
    ElMessage.error(`文件大小须大于 0，且不超过 ${maxUploadBytes.value / (1024 * 1024)} MB。`)
    return
  }
  working.value = true
  try {
    if (fileTarget.id) {
      await knowledgeApi.replace(fileTarget.id, file)
      ElMessage.success('新版已提交，索引完成后生效。')
    } else {
      await knowledgeApi.upload(file, fileTarget.library)
      ElMessage.success('资料已上传，正在建立索引。')
    }
    await refreshDocuments()
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    working.value = false
    event.target.value = ''
  }
}

async function retryIndex(document) {
  if (working.value || !canWrite.value) return
  working.value = true
  try {
    await knowledgeApi.retry(document.id)
    ElMessage.success('索引任务已重新排队。')
    await refreshDocuments()
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    working.value = false
  }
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

function newConversation() {
  if (askPending.value) return
  threads.value[chatScope.value] = []
  selectedAnswer.value = null
  chatError.value = ''
}

function changeScope() {
  selectedAnswer.value = null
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
  const messages = threads.value[scope]
  const history = messages.slice(-8).map(({ role, content }) => ({ role, content: content.slice(0, maxQuestionLength.value) }))
  const request = new AbortController()
  answerRequest = request
  askPending.value = true
  chatError.value = ''
  question.value = ''
  messages.push({ id: ++messageSequence, role: 'user', content: text })
  scrollToLatest()
  try {
    const result = await knowledgeApi.ask({ library: scope, question: text, history }, request.signal)
    if (request.signal.aborted) return
    const answer = {
      id: ++messageSequence,
      role: 'assistant',
      content: result.answer,
      citations: result.citations,
      status: result.status,
      mode: result.mode
    }
    messages.push(answer)
    selectedAnswer.value = answer.id
    await refreshDocuments({ quiet: true })
  } catch (error) {
    if (request.signal.aborted) return
    messages.pop()
    question.value = text
    chatError.value = error.message
  } finally {
    if (!disposed) {
      answerRequest = null
      askPending.value = false
      scrollToLatest()
    }
  }
}

onMounted(loadSettings)
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(pollTimer)
  settingsRequest?.abort()
  documentRequest?.abort()
  answerRequest?.abort()
})
</script>

<template>
  <section class="knowledge-page">
    <header class="knowledge-header">
      <div>
        <h1>私有资料库</h1>
        <p>管理可访问的资料，按来源核对问答结果。</p>
      </div>
      <span v-if="settings" class="mode-chip"><span></span>{{ modeLabel(settings.mode) }}</span>
    </header>

    <div v-if="settingsLoading" class="knowledge-panel empty-panel" role="status">正在连接资料库…</div>
    <div v-else-if="settingsError" class="knowledge-panel empty-panel">
      <p role="alert">{{ settingsError }}</p>
      <button class="secondary-button" type="button" @click="loadSettings">重新连接</button>
    </div>

    <template v-else>
      <nav class="knowledge-navigation" aria-label="资料库功能">
        <button type="button" :aria-pressed="activeView === 'documents'" @click="openView('documents')">
          <Files aria-hidden="true" />资料管理
        </button>
        <button type="button" :aria-pressed="activeView === 'chat'" @click="openView('chat')">
          <ChatDotRound aria-hidden="true" />知识问答
        </button>
      </nav>

      <div v-if="activeView === 'documents'" class="knowledge-panel">
        <div class="panel-heading">
          <div>
            <h2>资料管理</h2>
            <p>PDF、DOCX、TXT、Markdown · 单文件最多 {{ maxUploadBytes / (1024 * 1024) }} MB</p>
          </div>
          <input ref="fileInput" type="file" class="hidden-input" accept=".pdf,.docx,.txt,.md" @change="saveFile" />
          <button v-if="canWrite" type="button" class="primary-button" :disabled="working" @click="chooseFile()">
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
        <p class="document-summary" role="status">
          {{ libraryDocuments.length }} 份资料 · {{ activeCount }} 份可检索<span v-if="indexingCount"> · {{ indexingCount }} 份待更新</span>
        </p>

        <div v-if="documentsLoading && !documents.length" class="empty-panel" role="status">正在加载资料…</div>
        <div v-else-if="!visibleDocuments.length" class="empty-panel">
          <Collection class="empty-icon" aria-hidden="true" />
          <strong>{{ search ? '未找到匹配文件' : '这个资料库暂无文件' }}</strong>
          <p v-if="!search && canWrite">上传资料后，系统会自动建立索引。</p>
        </div>

        <div v-else class="document-list">
          <div class="document-row column-head" aria-hidden="true">
            <span>文件</span><span>索引与版本</span><span>更新时间</span><span>操作</span>
          </div>
          <ul aria-label="资料文件">
            <li v-for="item in visibleDocuments" :key="item.id" class="document-row">
              <div class="document-name">
                <Document aria-hidden="true" />
                <div>
                  <strong :title="item.fileName">{{ item.fileName }}</strong>
                  <small>{{ extension(item.fileName).toUpperCase() }}</small>
                </div>
              </div>
              <div class="document-index">
                <span class="index-status" :data-status="item.status">{{ statusLabels[item.status] ?? item.status }}</span>
                <small v-if="item.activeVersion">生效 v{{ item.activeVersion }}<template v-if="item.activeVersion !== item.latestVersion"> · 提交 v{{ item.latestVersion }}</template></small>
                <small v-else>提交 v{{ item.latestVersion }}</small>
                <small v-if="item.error" class="error-text">{{ item.error }}</small>
              </div>
              <time :datetime="item.updatedAt">{{ formattedDate(item.updatedAt) }}</time>
              <div class="document-actions">
                <button
                  class="text-button" type="button" :aria-label="'下载 ' + item.fileName"
                  :disabled="Boolean(downloading)" @click="downloadDocument(item.id, item.fileName)"
                ><Download aria-hidden="true" />下载</button>
                <button v-if="canWrite" class="text-button" type="button" :aria-label="'更新 ' + item.fileName" :disabled="working" @click="chooseFile(item)">更新</button>
                <button v-if="canWrite && item.status === 'failed'" class="text-button" type="button" :aria-label="'重试索引 ' + item.fileName" :disabled="working" @click="retryIndex(item)">重试索引</button>
                <button v-if="canWrite" class="text-button destructive" type="button" :aria-label="'删除 ' + item.fileName" :disabled="working" @click="removeDocument(item)">
                  <Delete aria-hidden="true" />删除
                </button>
              </div>
            </li>
          </ul>
        </div>
      </div>

      <div v-else class="question-workspace">
        <div class="knowledge-panel conversation">
          <div class="panel-heading">
            <div>
              <h2>知识问答</h2>
              <label class="scope-select">
                <span>检索范围</span>
                <select v-model="chatScope" :disabled="askPending" @change="changeScope">
                  <option value="personal">个人资料</option>
                  <option v-if="systemAccess !== 'none'" value="system">系统资料</option>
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
                <span v-if="message.status" class="answer-status" :data-status="message.status">{{ answerLabels[message.status] ?? message.status }}</span>
              </div>
              <p v-if="!message.citations?.length">{{ message.content }}</p>
              <p v-else><template v-for="(part, index) in citedParts(message)" :key="index"><button
                v-if="part.citationId" type="button" class="inline-citation"
                :aria-label="'查看引用 ' + part.citationId" @click="focusSources(message, part.citationId)"
              >{{ part.text }}</button><template v-else>{{ part.text }}</template></template></p>
              <p v-if="message.status === 'insufficient_evidence' && chatScope === 'personal' && systemAccess !== 'none'">
                当前只检索个人资料。查询系统资料时，请将检索范围切换为「系统资料」或「全部授权资料」。
              </p>
              <button v-if="message.citations?.length" type="button" class="text-button citation-link" @click="focusSources(message)">
                <Document aria-hidden="true" />查看 {{ message.citations.length }} 条引用
              </button>
            </article>
            <p v-if="askPending" class="query-pending">正在检索授权资料并整理回答…</p>
          </div>

          <form class="question-form" @submit.prevent="ask">
            <p v-if="chatError" class="error-text" role="alert">{{ chatError }}</p>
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
                <strong :title="citation.fileName">{{ citation.fileName }}</strong>
              </div>
              <small>v{{ citation.version }}<template v-if="citation.location"> · {{ citation.location }}</template></small>
              <blockquote>{{ citation.excerpt }}</blockquote>
              <button
                class="text-button citation-link" type="button" :aria-label="'下载引用原文 ' + citation.fileName"
                :disabled="Boolean(downloading)" @click="downloadDocument(citation.documentId, citation.fileName, citation.version)"
              ><Download aria-hidden="true" />下载原文</button>
            </li>
          </ol>
        </aside>
      </div>
    </template>
  </section>
</template>

<style scoped src="./knowledge.css"></style>
