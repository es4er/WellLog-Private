// 回答证据路径的纯数据逻辑：只处理“当前选中的那一条路径”，不做任何跨路径合并。

/** 从回答消息里取出真正被引用（citation.pathIds 指向）的路径，保持服务端返回顺序。 */
export function citedPaths(message) {
  if (!message?.graphRefs?.paths?.length) return []
  const cited = new Set((message.citations || []).flatMap(citation => citation.pathIds || []))
  return message.graphRefs.paths.filter(path => cited.has(path.pathId))
}

/** 按 pathId 取一条路径；找不到返回 null，绝不返回“下一条”或合并结果。 */
export function pathById(paths, pathId) {
  if (!pathId) return null
  return (paths || []).find(path => path?.pathId === pathId) || null
}

/**
 * 由“单一路径”生成高亮集合。
 * availableNodeIds / availableEdgeIds 是当前已加载且通过后端授权的元素 ID 集合。
 * 缺失的路径元素只会被丢弃，绝不会用其它路径、同一用户或同一知识库的元素补齐。
 */
export function highlightSetsForPath(path, availableNodeIds = null, availableEdgeIds = null) {
  if (!path) return { nodeIds: new Set(), edgeIds: new Set(), pathId: null }
  const rawNodeIds = path.nodeIds || path.nodes || []
  const rawEdgeIds = path.edgeIds || []
  return {
    nodeIds: new Set(availableNodeIds ? rawNodeIds.filter(id => availableNodeIds.has(id)) : rawNodeIds),
    edgeIds: new Set(availableEdgeIds ? rawEdgeIds.filter(id => availableEdgeIds.has(id)) : rawEdgeIds),
    pathId: path.pathId || null
  }
}

/**
 * 节点几何形状规则：普通图谱与回答证据模式必须共用这一份。
 * 只依赖节点自身的 kind / degree，绝不依赖过滤开关、高亮状态、布局或画布尺寸，
 * 因此同一节点在过滤前后、两种入口下的 symbol / symbolSize 完全一致。
 */
export function nodeGeometry(node) {
  if (!node) return { symbol: 'circle', symbolSize: 1 }
  if (node.kind === 'document') return { symbol: 'roundRect', symbolSize: [26, 21] }
  return { symbol: 'circle', symbolSize: Math.min(43, 20 + Math.sqrt(node.degree || 1) * 3) }
}

/** 仅看业务关系：只按边类型过滤展示内容，不改变任何节点几何参数。 */
export function visibleNodes(nodes, edges, businessOnly) {
  if (!businessOnly) return nodes || []
  const connected = new Set((edges || []).flatMap(edge => [edge.source, edge.target]))
  return (nodes || []).filter(node => connected.has(node.id))
}
