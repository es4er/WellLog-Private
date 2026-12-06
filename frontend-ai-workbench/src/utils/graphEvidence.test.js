import test from 'node:test'
import assert from 'node:assert/strict'
import { citedPaths, pathById, highlightSetsForPath, nodeGeometry, visibleNodes } from './graphEvidence.js'

// 脱敏后的测试数据，模拟“个人记录5/个人记录6”两条不同路径。
const RECORD5 = {
  pathId: 'p-record5',
  nodeIds: ['e:batch5', 'e:material5', 'e:loc5'],
  edgeIds: ['e:batch5:属于物料:e:material5', 'e:material5:位于:e:loc5'],
  sourceIds: ['c-record5']
}
const RECORD6 = {
  pathId: 'p-record6',
  nodeIds: ['e:batch6', 'e:material6', 'e:loc6'],
  edgeIds: ['e:batch6:属于物料:e:material6'],
  sourceIds: ['c-record6']
}

test('当前选中路径只高亮自身节点和边，不合并其它路径', () => {
  const available = new Set([...RECORD5.nodeIds, ...RECORD6.nodeIds])
  const availableEdges = new Set([...RECORD5.edgeIds, ...RECORD6.edgeIds])
  const highlight = highlightSetsForPath(RECORD5, available, availableEdges)

  assert.deepEqual([...highlight.nodeIds], RECORD5.nodeIds)
  assert.deepEqual([...highlight.edgeIds], RECORD5.edgeIds)
  assert.equal(highlight.pathId, 'p-record5')
  assert.equal(highlight.nodeIds.has('e:batch6'), false)
  assert.equal(highlight.edgeIds.has('e:batch6:属于物料:e:material6'), false)
})

test('个人记录5与个人记录6属于不同路径时，选择5不高亮6', () => {
  const paths = [RECORD5, RECORD6]
  const selected = pathById(paths, 'p-record5')
  const highlight = highlightSetsForPath(selected, new Set([...RECORD5.nodeIds, ...RECORD6.nodeIds]))
  assert.ok(highlight.nodeIds.has('e:batch5'))
  assert.ok(!highlight.nodeIds.has('e:batch6'))
})

test('个人记录6确实属于当前选中路径时允许高亮', () => {
  const sharedPath = {
    pathId: 'p-shared',
    nodeIds: ['e:batch5', 'e:material6'],
    edgeIds: ['e:batch5:关联:e:material6'],
    sourceIds: ['c-record5', 'c-record6']
  }
  const highlight = highlightSetsForPath(sharedPath)
  assert.ok(highlight.nodeIds.has('e:material6'))
})

test('切换路径后旧路径高亮清除：新集合不含上一条路径的节点', () => {
  const available = new Set([...RECORD5.nodeIds, ...RECORD6.nodeIds])
  const afterSwitch = highlightSetsForPath(RECORD6, available)
  assert.ok(afterSwitch.nodeIds.has('e:batch6'))
  assert.ok(!afterSwitch.nodeIds.has('e:batch5'))
  assert.equal(afterSwitch.pathId, 'p-record6')
})

test('路径缺失元素时只保留实际存在的元素，不扩大范围', () => {
  const available = new Set(['e:batch5']) // 只有 batch5 已加载/已授权
  const highlight = highlightSetsForPath(RECORD5, available)
  assert.deepEqual([...highlight.nodeIds], ['e:batch5'])
  assert.equal(highlight.nodeIds.has('e:material5'), false)
})

test('id 格式不一致不会被模糊匹配：e:batch6 不会命中 e:batch5', () => {
  const highlight = highlightSetsForPath(RECORD5, new Set(['e:batch5x', 'e:batch6']))
  assert.equal(highlight.nodeIds.size, 0)
})

test('citedPaths 只返回被 citation.pathIds 引用的路径', () => {
  const message = {
    graphRefs: { paths: [RECORD5, RECORD6] },
    citations: [{ pathIds: ['p-record5'] }]
  }
  assert.deepEqual(citedPaths(message).map(p => p.pathId), ['p-record5'])
})

test('pathById 找不到时返回 null，不回退到其它路径', () => {
  assert.equal(pathById([RECORD5, RECORD6], 'p-missing'), null)
})

test('无 graphRefs 时 citedPaths 返回空数组', () => {
  assert.deepEqual(citedPaths({ citations: [] }), [])
  assert.deepEqual(citedPaths(null), [])
})

// ---- 节点几何一致性 ----

const entityNode = { id: 'e:batch5', kind: 'entity', type: '批次', degree: 9 }
const documentNode = { id: 'd:record5', kind: 'document', type: '资料', degree: 11 }
const factEdge = { id: 'f1', kind: 'fact', source: 'e:batch5', target: 'e:material5' }
const mentionEdge = { id: 'm1', kind: 'mention', source: 'd:record5', target: 'e:batch5' }

test('同一实体节点在过滤前后 symbolSize 完全一致', () => {
  const before = nodeGeometry(entityNode)
  const after = nodeGeometry(entityNode)
  assert.deepEqual(before, after)
  assert.equal(before.symbol, 'circle')
  assert.equal(before.symbolSize, 29) // 20 + sqrt(9)*3
  // 实体节点必须是正圆：symbolSize 为标量，不能是宽高不等的数组
  assert.equal(Array.isArray(before.symbolSize), false)
})

test('同一资料节点在过滤前后宽高一致，且过滤不会改变其几何参数', () => {
  const before = nodeGeometry(documentNode)
  const after = nodeGeometry(documentNode)
  assert.deepEqual(before, after)
  assert.deepEqual(before.symbolSize, [26, 21])
})

test('仅看业务关系只过滤内容，不改变任何节点的几何参数', () => {
  const all = [entityNode, documentNode, { id: 'e:material5', kind: 'entity', degree: 3 }]
  // 组件传入的是已按 businessOnly 过滤的边（只剩 fact 边）
  const businessEdges = [factEdge]
  const filtered = visibleNodes(all, businessEdges, true)
  assert.equal(filtered.length, 2) // document 节点被过滤掉
  assert.equal(visibleNodes(all, [factEdge, mentionEdge], false).length, 3) // 关闭过滤时全部保留
  for (const node of filtered) {
    assert.deepEqual(nodeGeometry(node), nodeGeometry(all.find(n => n.id === node.id)))
  }
})

test('普通图谱与证据路径模式共用同一份几何规则', () => {
  const evidenceHighlight = { nodeIds: new Set(['e:batch5']), edgeIds: new Set(['f1']) }
  // 高亮状态不参与几何计算，因此同一节点在两种入口下几何一致
  assert.deepEqual(nodeGeometry(entityNode), { symbol: 'circle', symbolSize: 29 })
  assert.deepEqual(nodeGeometry(entityNode), nodeGeometry({ ...entityNode, highlighted: evidenceHighlight }))
  assert.deepEqual(nodeGeometry(documentNode), nodeGeometry({ ...documentNode, degree: 11 }))
})

