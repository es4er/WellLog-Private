import { API_BASE, buildHeaders, forceReLogin } from './index'

export async function getOperationsSnapshot(warehouseId, range, signal, demoRole = '') {
  const url = new URL('/api/operations-screen/snapshot', API_BASE)
  if (warehouseId) url.searchParams.set('warehouseId', warehouseId)
  url.searchParams.set('range', range)
  if (demoRole) url.searchParams.set('demoRole', demoRole)
  const response = await fetch(url, {
    headers: buildHeaders(),
    cache: 'no-store',
    signal
  })
  const result = await response.json()
  if ([401, 702].includes(result.code)) forceReLogin()
  if (!response.ok || result.code !== 200) {
    const error = new Error(result.message || '暂时无法读取运营数据')
    error.code = result.code || response.status
    throw error
  }
  return result.data
}

export function operationsSocketUrl() {
  const url = new URL('/ws/operations-screen', API_BASE)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return url.toString()
}
