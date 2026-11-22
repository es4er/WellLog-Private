import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { forceReLogin, getAuthToken } from '../api'
import {
  getOperationsSnapshot,
  operationsSocketUrl
} from '../api/operationsScreen'

export function useOperationsScreen(allowed, demoRole = ref('')) {
  const snapshot = ref(null)
  const warehouseId = ref('')
  const range = ref('latest')
  const connection = ref('connecting')
  const error = ref('')
  const refreshing = ref(false)
  const now = ref(Date.now())
  const receivedAt = ref(0)
  let socket, reconnectTimer, clockTimer, heartbeatTimer, abort
  let disposed = false,
    authenticated = false,
    retries = 0,
    sequence = 0,
    generation = 0,
    lastMessage = 0,
    forbidden = false

  const selection = () => ({
    warehouseId: warehouseId.value ? Number(warehouseId.value) : null,
    range: range.value,
    ...(demoRole.value ? { demoRole: demoRole.value } : {})
  })
  const statusLabel = computed(
    () =>
      ({
        connecting: '正在连接',
        live: '实时推送中',
        reconnecting: '正在重连',
        stale: '更新延迟',
        offline: '连接已断开'
      })[connection.value]
  )
  const stale = computed(
    () => receivedAt.value && now.value - receivedAt.value > 20_000
  )

  function accept(data) {
    const chosen = selection()
    if (
      (data.warehouseId ?? null) !== chosen.warehouseId ||
      data.range !== chosen.range
    )
      return
    if (
      snapshot.value &&
      Date.parse(data.generatedAt) < Date.parse(snapshot.value.generatedAt)
    )
      return
    snapshot.value = data
    receivedAt.value = Date.now()
    error.value = ''
  }

  async function refresh() {
    if (!allowed.value || disposed) return
    abort?.abort()
    abort = new AbortController()
    const requestGeneration = ++generation
    refreshing.value = true
    try {
      const data = await getOperationsSnapshot(
        warehouseId.value,
        range.value,
        abort.signal,
        demoRole.value
      )
      if (!disposed && generation === requestGeneration) accept(data)
    } catch (cause) {
      if (
        cause.name === 'AbortError' ||
        disposed ||
        generation !== requestGeneration
      )
        return
      error.value = cause.message || '数据暂未更新，请稍后重试'
      if ([401, 403, 702].includes(cause.code)) {
        forbidden = true
        socket?.close()
      }
    } finally {
      if (generation === requestGeneration) refreshing.value = false
    }
  }

  function subscribe() {
    if (authenticated && socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: 'subscribe', ...selection() }))
    }
  }

  function connect() {
    if (disposed || forbidden || !allowed.value) return
    if (!getAuthToken()) {
      forceReLogin()
      return
    }
    if (
      socket &&
      [WebSocket.OPEN, WebSocket.CONNECTING].includes(socket.readyState)
    )
      return
    clearTimeout(reconnectTimer)
    connection.value = retries ? 'reconnecting' : 'connecting'
    authenticated = false
    const current = new WebSocket(operationsSocketUrl())
    socket = current
    current.onopen = () => {
      if (socket !== current || disposed) return
      lastMessage = Date.now()
      current.send(
        JSON.stringify({
          type: 'authenticate',
          token: getAuthToken(),
          ...selection()
        })
      )
    }
    current.onmessage = (event) => {
      if (socket !== current || disposed) return
      lastMessage = Date.now()
      let packet
      try {
        packet = JSON.parse(event.data)
      } catch {
        return
      }
      if (packet.type === 'authenticated') {
        authenticated = true
        retries = 0
        sequence = 0
      }
      if (packet.type === 'snapshot' && packet.sequence > sequence) {
        sequence = packet.sequence
        accept(packet.data)
        connection.value = 'live'
      }
      if (packet.type === 'error') {
        error.value = packet.message
        connection.value = 'stale'
        if ([401, 702].includes(packet.code)) {
          forbidden = true
          forceReLogin()
        }
        if (packet.code === 403) {
          forbidden = true
          current.close()
        }
      }
    }
    current.onerror = () => {
      if (socket === current) connection.value = 'reconnecting'
    }
    current.onclose = () => {
      if (socket !== current || disposed) return
      authenticated = false
      socket = null
      connection.value = 'offline'
      if (forbidden) return
      retries += 1
      reconnectTimer = setTimeout(
        connect,
        Math.min(30_000, 1000 * 2 ** Math.min(retries - 1, 5))
      )
    }
  }

  watch([warehouseId, range], () => {
    if (!allowed.value) return
    snapshot.value = null
    receivedAt.value = 0
    refresh()
    subscribe()
  })

  onMounted(() => {
    if (!allowed.value) return
    refresh()
    connect()
    clockTimer = setInterval(() => {
      now.value = Date.now()
    }, 1000)
    heartbeatTimer = setInterval(() => {
      if (socket?.readyState === WebSocket.OPEN) {
        if (Date.now() - lastMessage > 35_000) socket.close()
        else socket.send(JSON.stringify({ type: 'ping' }))
      } else if (!forbidden) refresh()
    }, 15_000)
  })
  onBeforeUnmount(() => {
    disposed = true
    generation += 1
    abort?.abort()
    clearTimeout(reconnectTimer)
    clearInterval(clockTimer)
    clearInterval(heartbeatTimer)
    socket?.close()
  })

  return {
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
    refresh: () => {
      refresh()
      connect()
    }
  }
}
