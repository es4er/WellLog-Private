<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  option: { type: Object, required: true },
  label: { type: String, required: true }
})
const element = ref(null)
let chart, observer, frame
onMounted(() => {
  chart = echarts.init(element.value)
  chart.setOption(props.option)
  observer = new ResizeObserver(() => {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => chart?.resize())
  })
  observer.observe(element.value)
})
watch(
  () => props.option,
  (option) => chart?.setOption(option, { notMerge: true }),
  { deep: true }
)
onBeforeUnmount(() => {
  cancelAnimationFrame(frame)
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="element" class="ops-chart" role="img" :aria-label="label"></div>
</template>
