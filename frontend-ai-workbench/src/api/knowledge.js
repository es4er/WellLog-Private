import { API_BASE, buildHeaders, forceReLogin } from './index'

const ROOT = '/api/knowledge'

async function request(path, options = {}, download = false) {
  const response = await fetch(new URL(ROOT + path, API_BASE), {
    ...options,
    headers: buildHeaders(options.headers)
  })
  const contentType = response.headers.get('content-type')?.split(';', 1)[0]
  const isFile = response.headers.has('content-disposition') || [
    'application/octet-stream',
    'application/pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'text/markdown',
    'text/plain'
  ].includes(contentType)
  if (response.ok && download && isFile) return response.blob()
  if (response.ok && response.status === 204) return null

  const payload = await response.json().catch(() => null)
  if (response.status === 401 || [401, 702].includes(payload?.code)) forceReLogin()
  if (!response.ok || (payload?.code && payload.code !== 200)) {
    const detail = typeof payload?.detail === 'string' ? payload.detail : payload?.message
    throw new Error(detail || '资料库请求失败，请稍后重试。')
  }
  if (download || payload === null) throw new Error('资料库返回了无法读取的内容。')
  return payload
}

function documentPath(id) {
  return '/documents/' + encodeURIComponent(id)
}

function fileForm(file) {
  const form = new FormData()
  form.append('file', file)
  return form
}

export const knowledgeApi = {
  settings: (signal) => request('/settings', { signal }),
  graph({ library = 'all', roleCode, q, documentId, limit = 160 } = {}, signal) {
    const query = new URLSearchParams({ library, limit: String(limit) })
    if (roleCode) query.set('roleCode', roleCode)
    if (q) query.set('q', q)
    if (documentId) query.set('documentId', documentId)
    return request('/graph?' + query, { signal })
  },
  documents(library, signal, roleCode) {
    const query = new URLSearchParams({ library })
    if (roleCode) query.set('roleCode', roleCode)
    return request('/documents?' + query, { signal })
  },
  upload(file, library, roleCode, buildStrategy = 'rag_graph') {
    const body = fileForm(file)
    body.append('library', library)
    body.append('buildStrategy', buildStrategy || 'rag_graph')
    if (library === 'role' && roleCode) body.append('roleCode', roleCode)
    return request('/documents', { method: 'POST', body })
  },
  replace(id, file, buildStrategy = 'rag_graph') {
    const body = fileForm(file)
    body.append('buildStrategy', buildStrategy || 'rag_graph')
    return request(documentPath(id), { method: 'PUT', body })
  },
  retry: (id) => request(documentPath(id) + '/retry', { method: 'POST' }),
  retryGraph: (id) => request(documentPath(id) + '/retry-graph', { method: 'POST' }),
  remove: (id) => request(documentPath(id), { method: 'DELETE' }),
  download(id, version) {
    const query = version ? '?version=' + encodeURIComponent(version) : ''
    return request(documentPath(id) + '/download' + query, {}, true)
  },
  ask(body, signal) {
    return request('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal
    })
  }
}
