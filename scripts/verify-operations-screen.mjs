// Node 20: node --experimental-websocket scripts/verify-operations-screen.mjs [report.json]
// Set WMS_SCREEN_TOKEN to a disposable INVENTORY login; the final check logs it out.
// Optional WMS_SCREEN_DENIED_TOKEN verifies a real non-inventory login is rejected.
// WMS_SCREEN_PREVIEW_TOKEN tests an ADMIN inventory preview; WMS_SCREEN_FORGED_PREVIEW_TOKEN tests a forbidden business role.
import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'

const token = process.env.WMS_SCREEN_TOKEN
if (!token) throw new Error('Set WMS_SCREEN_TOKEN to a disposable login session; it will be logged out.')
if (typeof WebSocket === 'undefined') throw new Error('Run Node 20 with --experimental-websocket, or use Node 22+.')
const base = process.env.WMS_BASE_URL || 'http://127.0.0.1:8088'
const address = new URL('/ws/operations-screen', base)
address.protocol = address.protocol === 'https:' ? 'wss:' : 'ws:'

function deadline(promise, ms = 15000) {
  let timer
  return Promise.race([promise, new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('Timed out waiting for the expected socket event')), ms)
  })]).finally(() => clearTimeout(timer))
}

async function connect() {
  const socket = new WebSocket(address)
  const messages = [], waiting = []
  const closed = new Promise(resolve => socket.addEventListener('close', resolve, { once: true }))
  socket.addEventListener('message', event => {
    const packet = JSON.parse(String(event.data))
    const waiter = waiting.findIndex(entry => entry.predicate(packet))
    if (waiter >= 0) waiting.splice(waiter, 1)[0].resolve(packet)
    else messages.push(packet)
  })
  await deadline(new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true })
    socket.addEventListener('error', () => reject(new Error('WebSocket transport failed')), { once: true })
  }))
  return {
    socket, messages, closed,
    send: payload => socket.send(JSON.stringify(payload)),
    next(predicate) {
      const index = messages.findIndex(predicate)
      if (index >= 0) return Promise.resolve(messages.splice(index, 1)[0])
      return deadline(new Promise(resolve => waiting.push({ predicate, resolve })))
    }
  }
}

const checks = []
const client = await connect()
let anonymous
let roleDenied
let preview
try {
  assert.equal(client.messages.length, 0)
  checks.push('No snapshot before first-message authentication')
  client.send({ type: 'authenticate', token, warehouseId: null, range: 'latest' })
  const accepted = await client.next(packet => packet.type === 'authenticated')
  assert.equal(accepted.refreshInterval, 5000)
  const first = await client.next(packet => packet.type === 'snapshot')
  const second = await client.next(packet => packet.type === 'snapshot')
  const third = await client.next(packet => packet.type === 'snapshot')
  assert.ok(third.sequence > second.sequence && second.sequence > first.sequence)
  const interval = Date.parse(third.data.generatedAt) - Date.parse(second.data.generatedAt)
  assert.ok(interval >= 4000 && interval < 12000, `Unexpected steady push interval: ${interval} ms`)
  checks.push(`Authenticated snapshots continue at ${interval} ms intervals`)
  assert.ok(first.data.summary.occupiedLocations <= first.data.summary.usableLocations)
  assert.equal(first.data.trend.length, 7)
  checks.push('Snapshots carry consistent real metrics and business period')

  const warehouse = first.data.warehouses[0]?.id
  assert.ok(warehouse, 'This live check requires one enabled warehouse')
  client.send({ type: 'subscribe', warehouseId: warehouse, range: '7d' })
  const filtered = await client.next(packet => packet.type === 'snapshot' && packet.data.range === '7d')
  assert.equal(filtered.data.warehouseId, warehouse)
  assert.ok(filtered.data.zones.every(zone => zone.warehouseId === warehouse))
  checks.push('An existing connection can change warehouse and period')
  client.send({ type: 'subscribe', warehouseId: -1, range: 'latest' })
  const invalid = await client.next(packet => packet.type === 'error')
  assert.equal(invalid.code, 400)
  checks.push('Invalid subscriptions are rejected')

  anonymous = await connect()
  anonymous.send({ type: 'subscribe' })
  const rejected = await anonymous.next(packet => packet.type === 'error')
  assert.equal(rejected.code, 401)
  assert.equal((await deadline(anonymous.closed)).code, 1008)
  assert.ok(anonymous.messages.every(packet => packet.type !== 'snapshot'))
  checks.push('Anonymous connections close without disclosing snapshots')

  for (const [deniedToken, demoRole, label] of [
    [process.env.WMS_SCREEN_DENIED_TOKEN, undefined, 'Non-inventory logins without preview context receive no metrics'],
    [process.env.WMS_SCREEN_FORGED_PREVIEW_TOKEN, 'inventory', 'Other business roles cannot forge inventory preview']
  ]) {
    if (!deniedToken) continue
    roleDenied = await connect()
    roleDenied.send({ type: 'authenticate', token: deniedToken, demoRole })
    const forbidden = await roleDenied.next(packet => packet.type === 'error')
    assert.equal(forbidden.code, 403)
    assert.equal((await deadline(roleDenied.closed)).code, 1008)
    assert.ok(roleDenied.messages.every(packet => packet.type !== 'snapshot' && packet.type !== 'authenticated'))
    checks.push(label)
  }

  if (process.env.WMS_SCREEN_PREVIEW_TOKEN) {
    preview = await connect()
    preview.send({ type: 'authenticate', token: process.env.WMS_SCREEN_PREVIEW_TOKEN, demoRole: 'inventory' })
    const acceptedPreview = await preview.next(packet => packet.type === 'authenticated')
    assert.equal(acceptedPreview.refreshInterval, 5000)
    const previewFirst = await preview.next(packet => packet.type === 'snapshot')
    const previewNext = await preview.next(packet => packet.type === 'snapshot')
    assert.ok(previewNext.sequence > previewFirst.sequence)
    assert.ok(Array.isArray(previewNext.data.zones))
    checks.push('Administrator inventory preview receives continuing real snapshots')
  }

  const logout = await fetch(new URL('/user/logout', base), {
    method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: '{}'
  })
  assert.equal((await logout.json()).code, 200)
  const revoked = await client.next(packet => packet.type === 'error' && packet.code === 401)
  assert.equal(revoked.code, 401)
  assert.equal((await deadline(client.closed)).code, 1008)
  checks.push('Revoking a login stops an already authenticated stream')

  const report = { passed: checks.length, failed: 0, intervalMs: interval, checks }
  if (process.argv[2]) await writeFile(process.argv[2], JSON.stringify(report, null, 2))
  console.log(JSON.stringify(report, null, 2))
} finally {
  if (client.socket.readyState < 2) client.socket.close()
  if (anonymous && anonymous.socket.readyState < 2) anonymous.socket.close()
  if (roleDenied && roleDenied.socket.readyState < 2) roleDenied.socket.close()
  if (preview && preview.socket.readyState < 2) preview.socket.close()
}
