<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({ zones: { type: Array, default: () => [] } })
const selectedId = ref(null)
const hoveredId = ref(null)
const mapSvg = ref(null)
const zoom = ref(1)
const pan = ref({ x: 0, y: 0 })
const dragging = ref(false)
const minZoom = 0.5
const maxZoom = 3
let gesture = null
let suppressClick = false
const project = (x, y, z = 0) => [480 + (x - y) * 0.78, 36 + (x + y) * 0.34 - z]
const points = (corners) =>
  corners.map(([x, y, z]) => project(x, y, z).join(',')).join(' ')

const blocks = computed(() =>
  props.zones.map((zone, index) => {
    const x = (index % 3) * 235
    const y = Math.floor(index / 3) * 180
    const width = 205,
      depth = 143,
      height = 14
    const columns = Math.max(
      4,
      Math.ceil(Math.sqrt(zone.locations.length * 1.55))
    )
    const rows = Math.max(1, Math.ceil(zone.locations.length / columns))
    const cellWidth = 176 / columns,
      cellDepth = 99 / rows
    return {
      ...zone,
      x,
      y,
      top: points([
        [x, y, height],
        [x + width, y, height],
        [x + width, y + depth, height],
        [x, y + depth, height]
      ]),
      front: points([
        [x, y + depth, height],
        [x + width, y + depth, height],
        [x + width, y + depth, 0],
        [x, y + depth, 0]
      ]),
      side: points([
        [x + width, y, height],
        [x + width, y + depth, height],
        [x + width, y + depth, 0],
        [x + width, y, 0]
      ]),
      title: project(x + width / 2, y + depth / 2, height + 8),
      caption: project(x + width / 2, y + depth / 2, height - 18),
      cells: zone.locations.map((location, i) => {
        const cellX = x + 14 + (i % columns) * cellWidth
        const cellY = y + 23 + Math.floor(i / columns) * cellDepth
        return {
          ...location,
          polygon: points([
            [cellX, cellY, height + 1],
            [cellX + cellWidth - 3, cellY, height + 1],
            [cellX + cellWidth - 3, cellY + cellDepth - 3, height + 1],
            [cellX, cellY + cellDepth - 3, height + 1]
          ])
        }
      })
    }
  })
)
const rows = computed(() => Math.max(1, Math.ceil(props.zones.length / 3)))
const bounds = computed(() => {
  const width = 3 * 235
  const depth = rows.value * 180
  const left = Math.min(-85, 480 - depth * 0.78 - 45)
  return {
    x: left,
    y: -25,
    width: Math.max(1170, (width + depth) * 0.78 + 100),
    height: Math.max(470, (width + depth) * 0.34 + 110)
  }
})
const viewBox = computed(() => {
  const { x, y, width, height } = bounds.value
  return `${x} ${y} ${width} ${height}`
})
const mapTransform = computed(
  () => `translate(${pan.value.x} ${pan.value.y}) scale(${zoom.value})`
)
const zoomLabel = computed(() => `${Math.round(zoom.value * 100)}%`)
const floor = computed(() =>
  points([
    [-18, -18, -4],
    [3 * 235 - 12, -18, -4],
    [3 * 235 - 12, rows.value * 180 - 15, -4],
    [-18, rows.value * 180 - 15, -4]
  ])
)
const inspected = computed(
  () =>
    props.zones.find(
      (zone) => zone.id === (selectedId.value ?? hoveredId.value)
    ) || null
)
const selected = computed(
  () => props.zones.find((zone) => zone.id === selectedId.value) || null
)
function toggle(zone) {
  selectedId.value = selectedId.value === zone.id ? null : zone.id
}

function resetView() {
  zoom.value = 1
  pan.value = { x: 0, y: 0 }
}

function clampPan(position, scale = zoom.value) {
  const box = bounds.value
  const clampAxis = (value, start, size) => {
    // Keep part of the map reachable even after a long drag.
    const visible = Math.min(size * 0.25, (size * scale) / 2)
    return Math.max(
      start + visible - (start + size) * scale,
      Math.min(start + size - visible - start * scale, value)
    )
  }
  return {
    x: clampAxis(position.x, box.x, box.width),
    y: clampAxis(position.y, box.y, box.height)
  }
}

function svgPoint(clientX, clientY) {
  const matrix = mapSvg.value?.getScreenCTM()
  if (!matrix) return null
  return new DOMPoint(clientX, clientY).matrixTransform(matrix.inverse())
}

function changeZoom(nextZoom, anchor) {
  const scale = Math.max(minZoom, Math.min(maxZoom, nextZoom))
  if (scale === zoom.value) return
  const box = bounds.value
  const point = anchor || {
    x: box.x + box.width / 2,
    y: box.y + box.height / 2
  }
  const ratio = scale / zoom.value
  pan.value = clampPan(
    {
      x: point.x - (point.x - pan.value.x) * ratio,
      y: point.y - (point.y - pan.value.y) * ratio
    },
    scale
  )
  zoom.value = scale
}

function onWheel(event) {
  const point = svgPoint(event.clientX, event.clientY)
  if (!point) return
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1
  const delta = Math.max(-120, Math.min(120, event.deltaY * unit))
  changeZoom(zoom.value * Math.exp(-delta * 0.002), point)
}

function startDrag(event) {
  if (event.button !== 0 || gesture) return
  const point = svgPoint(event.clientX, event.clientY)
  if (!point) return
  suppressClick = false
  gesture = {
    pointerId: event.pointerId,
    clientX: event.clientX,
    clientY: event.clientY,
    point,
    pan: { ...pan.value },
    captureTarget: event.target
  }
  // Capture on the original shape so a simple click still selects its zone.
  event.target.setPointerCapture(event.pointerId)
}

function moveDrag(event) {
  if (!gesture || gesture.pointerId !== event.pointerId) return
  if (
    !dragging.value &&
    Math.hypot(event.clientX - gesture.clientX, event.clientY - gesture.clientY) < 5
  ) return
  const point = svgPoint(event.clientX, event.clientY)
  if (!point) return
  dragging.value = true
  suppressClick = true
  hoveredId.value = null
  pan.value = clampPan({
    x: gesture.pan.x + point.x - gesture.point.x,
    y: gesture.pan.y + point.y - gesture.point.y
  })
}

function endDrag(event) {
  if (!gesture || gesture.pointerId !== event.pointerId) return
  const { captureTarget, pointerId } = gesture
  gesture = null
  dragging.value = false
  if (captureTarget.hasPointerCapture(pointerId)) {
    captureTarget.releasePointerCapture(pointerId)
  }
}

function guardClick(event) {
  if (suppressClick && event.detail > 0) {
    event.preventDefault()
    event.stopPropagation()
  }
}

function onMapKeydown(event) {
  if (event.target !== mapSvg.value) return
  const moves = {
    ArrowLeft: [45, 0],
    ArrowRight: [-45, 0],
    ArrowUp: [0, 45],
    ArrowDown: [0, -45]
  }
  if (moves[event.key]) {
    event.preventDefault()
    const [x, y] = moves[event.key]
    pan.value = clampPan({ x: pan.value.x + x, y: pan.value.y + y })
  } else if (event.key === '+' || event.key === '=') {
    event.preventDefault()
    changeZoom(zoom.value * 1.25)
  } else if (event.key === '-') {
    event.preventDefault()
    changeZoom(zoom.value / 1.25)
  } else if (event.key === '0' || event.key === 'Home') {
    event.preventDefault()
    resetView()
  }
}

watch(
  () => props.zones.map((zone) => zone.id).join(','),
  () => {
    resetView()
    selectedId.value = null
    hoveredId.value = null
  }
)
</script>

<template>
  <div class="ops-topology">
    <div class="ops-map-toolbar">
      <div class="ops-map-legend">
        <span><i class="occupied"></i>有库存</span
        ><span><i class="free"></i>空闲</span
        ><span><i class="frozen"></i>含冻结库存</span
        ><span><i class="blocked"></i>停用</span>
      </div>
      <div
        v-if="blocks.length"
        class="ops-map-controls"
        role="group"
        aria-label="库区地图视图控制"
      >
        <button
          type="button"
          aria-label="缩小库区地图"
          title="缩小"
          :disabled="zoom <= minZoom"
          @click="changeZoom(zoom / 1.25)"
        >−</button>
        <output aria-label="地图缩放比例" aria-live="polite">
          {{ zoomLabel }}
        </output>
        <button
          type="button"
          aria-label="放大库区地图"
          title="放大"
          :disabled="zoom >= maxZoom"
          @click="changeZoom(zoom * 1.25)"
        >+</button>
        <button
          type="button"
          class="ops-map-reset"
          title="恢复地图初始位置和缩放"
          @click="resetView"
        >复位</button>
      </div>
    </div>
    <svg
      v-if="blocks.length"
      ref="mapSvg"
      class="ops-warehouse-svg"
      :class="{ 'is-dragging': dragging }"
      :viewBox="viewBox"
      role="group"
      tabindex="0"
      aria-label="仓库库区与真实库位运行地图，可拖动平移、滚轮缩放，双击复位，点击库区查看详情；也可用方向键平移、加减键缩放、Home 键复位"
      @wheel.prevent="onWheel"
      @pointerdown="startDrag"
      @pointermove="moveDrag"
      @pointerup="endDrag"
      @pointercancel="endDrag"
      @lostpointercapture="endDrag"
      @click.capture="guardClick"
      @dblclick.prevent="resetView"
      @keydown="onMapKeydown"
    >
      <defs>
        <linearGradient id="ops-floor" x1="0" y1="0" x2="0" y2="1">
          <stop stop-color="var(--ops-floor-start, #0c2639)" />
          <stop offset="1" stop-color="var(--ops-floor-end, #071723)" />
        </linearGradient>
        <linearGradient id="ops-zone" x1="0" y1="0" x2="1" y2="1">
          <stop stop-color="var(--ops-zone-start, #0e3444)" />
          <stop offset="1" stop-color="var(--ops-zone-end, #0b2233)" />
        </linearGradient>
      </defs>
      <g :transform="mapTransform">
        <polygon
          :points="floor"
          fill="url(#ops-floor)"
          stroke="var(--ops-floor-border, #224459)"
          stroke-width="1.5"
        />
        <g
          v-for="zone in blocks"
          :key="zone.id"
          class="ops-map-zone"
          :class="{
            selected: selectedId === zone.id,
            inspected: inspected?.id === zone.id
          }"
          role="button"
          tabindex="0"
          :aria-label="`${zone.name}，${zone.occupiedLocations} 个库位有库存，共 ${zone.usableLocations} 个可用库位`"
          :aria-pressed="selectedId === zone.id"
          @click="toggle(zone)"
          @keydown.enter="toggle(zone)"
          @keydown.space.prevent="toggle(zone)"
          @mouseenter="!dragging && (hoveredId = zone.id)"
          @mouseleave="hoveredId = null"
          @focus="hoveredId = zone.id"
          @blur="hoveredId = null"
        >
          <polygon :points="zone.front" class="ops-zone-front" />
          <polygon :points="zone.side" class="ops-zone-side" />
          <polygon :points="zone.top" class="ops-zone-top" />
          <polygon
            v-for="cell in zone.cells"
            :key="cell.id"
            :points="cell.polygon"
            class="ops-location-cell"
            :class="
              cell.blocked
                ? 'blocked'
                : cell.frozen
                  ? 'frozen'
                  : cell.occupied
                    ? 'occupied'
                    : 'free'
            "
          >
            <title>
              {{ cell.code }} ·
              {{
                cell.blocked
                  ? '停用'
                  : cell.frozen
                    ? '含冻结库存'
                    : cell.occupied
                      ? '有库存'
                      : '空闲'
              }}
              · {{ cell.stockRecords }} 条在库记录
            </title>
          </polygon>
          <text
            :x="zone.title[0]"
            :y="zone.title[1]"
            class="ops-zone-name"
            text-anchor="middle"
          >
            {{ zone.name }}
          </text>
          <text
            :x="zone.caption[0]"
            :y="zone.caption[1]"
            class="ops-zone-caption"
            text-anchor="middle"
          >
            占用 {{ zone.utilization }}%
          </text>
        </g>
      </g>
    </svg>
    <div v-else class="ops-empty">当前仓库暂无可展示的库区</div>
    <div class="ops-map-detail" aria-live="polite">
      <template v-if="inspected"
        ><b>{{ inspected.name }}</b
        ><span
          >{{ inspected.occupiedLocations }} /
          {{ inspected.usableLocations }} 库位已占用</span
        ><span>{{ inspected.stockRecords }} 条在库记录</span
        ><span class="ops-map-prompt">{{
          selected ? '再次点击可取消选择' : '点击固定查看'
        }}</span></template
      >
      <template v-else
        ><b>库区运行总览</b><span>每个色块对应一个真实库位</span
        ><span class="ops-map-prompt">点击库区查看详情</span></template
      >
    </div>
    <div class="ops-map-note">
      <span v-if="blocks.length">
        拖动平移 · 滚轮缩放 · 双击复位
        <span class="ops-map-note-divider"> / </span>
      </span>
      库区布局示意 · 非现场测绘坐标
    </div>
  </div>
</template>
