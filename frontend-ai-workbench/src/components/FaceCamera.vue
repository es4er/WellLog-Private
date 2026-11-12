<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { Camera, Check, VideoCamera } from '@element-plus/icons-vue'

const props = defineProps({
  requestChallenge: { type: Function, required: true },
  verify: { type: Function, required: true },
  startLabel: { type: String, default: '开启摄像头' },
  verifyLabel: { type: String, default: '采集并验证' },
  disabled: Boolean
})
const emit = defineEmits(['state'])

const video = ref(null)
const phase = ref('idle')
const direction = ref('')
const secondsLeft = ref(0)
const error = ref('')
const isLive = computed(() => phase.value === 'front' || phase.value === 'turn')
const turnLabel = computed(() => direction.value === 'LEFT' ? '左侧' : '右侧')

let stream
let challengeId
let frontFrame
let timer
let expiresAt
let attempt = 0

function setPhase(value) {
  phase.value = value
  emit('state', value)
}

function releasePreview() {
  clearInterval(timer)
  stream?.getTracks().forEach((track) => track.stop())
  stream = undefined
  if (video.value) video.value.srcObject = null
}

function reset() {
  attempt += 1
  releasePreview()
  challengeId = undefined
  frontFrame = undefined
  expiresAt = undefined
  secondsLeft.value = 0
  direction.value = ''
  setPhase('idle')
}

function cancel() {
  reset()
  error.value = ''
}

function refreshTimer() {
  secondsLeft.value = Math.max(0, Math.ceil((expiresAt - Date.now()) / 1000))
  if (!secondsLeft.value) {
    reset()
    error.value = '本次采集已超时，请重新开启摄像头。'
  }
}

function cameraError(cause) {
  switch (cause?.name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return '摄像头访问未获允许，请检查浏览器的摄像头权限。'
    case 'NotFoundError':
      return '找不到摄像头，请连接摄像头后重试。'
    case 'NotReadableError':
      return '暂时无法读取摄像头，请关闭其他正在使用摄像头的应用。'
    default:
      return cause?.message || '无法开始采集，请重试。'
  }
}

async function start() {
  if (props.disabled || phase.value !== 'idle') return
  error.value = ''
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    error.value = '请通过 localhost 或 HTTPS 打开本页面以使用摄像头。'
    return
  }

  setPhase('opening')
  const currentAttempt = ++attempt
  try {
    const acquired = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        facingMode: 'user',
        width: { ideal: 640 },
        height: { ideal: 480 }
      }
    })
    if (currentAttempt !== attempt) {
      acquired.getTracks().forEach((track) => track.stop())
      return
    }
    stream = acquired
    stream.getVideoTracks().forEach((track) => {
      track.addEventListener('ended', () => {
        if (currentAttempt !== attempt || !stream) return
        reset()
        error.value = '摄像头连接已断开，请重新开启。'
      }, { once: true })
    })
    video.value.srcObject = stream
    await video.value.play()
    if (currentAttempt !== attempt) return

    const challenge = await props.requestChallenge()
    if (currentAttempt !== attempt) return
    if (!challenge?.challengeId || !['LEFT', 'RIGHT'].includes(challenge.direction) || !(challenge.expiresIn > 0)) {
      throw new Error('采集挑战不可用，请重试。')
    }
    challengeId = challenge.challengeId
    direction.value = challenge.direction
    expiresAt = Date.now() + challenge.expiresIn * 1000
    secondsLeft.value = Math.ceil(challenge.expiresIn)
    setPhase('front')
    timer = setInterval(refreshTimer, 250)
  } catch (cause) {
    if (currentAttempt !== attempt) return
    reset()
    error.value = cameraError(cause)
  }
}

function readFrame() {
  const preview = video.value
  if (!preview?.videoWidth || !preview.videoHeight || preview.readyState < 2) {
    throw new Error('摄像头画面尚未就绪，请稍后再试。')
  }
  const scale = Math.min(1, 640 / preview.videoWidth, 480 / preview.videoHeight)
  const frame = document.createElement('canvas')
  frame.width = Math.max(1, Math.round(preview.videoWidth * scale))
  frame.height = Math.max(1, Math.round(preview.videoHeight * scale))
  const context = frame.getContext('2d')
  if (!context) throw new Error('当前浏览器无法采集摄像头画面。')
  context.drawImage(preview, 0, 0, frame.width, frame.height)
  const jpeg = frame.toDataURL('image/jpeg', 0.82).split(',', 2)[1]
  frame.width = 0
  frame.height = 0
  if (!jpeg || jpeg.length > 650_000) throw new Error('采集画面无效，请重试。')
  return jpeg
}

async function capture() {
  if (!isLive.value) return
  if (Date.now() >= expiresAt) {
    refreshTimer()
    return
  }
  error.value = ''
  let frame
  try {
    frame = readFrame()
  } catch (cause) {
    error.value = cause.message
    return
  }
  if (phase.value === 'front') {
    frontFrame = frame
    setPhase('turn')
    return
  }

  const payload = { challengeId, frames: [frontFrame, frame] }
  const currentAttempt = attempt
  frontFrame = undefined
  challengeId = undefined
  releasePreview()
  setPhase('verifying')
  try {
    await props.verify(payload)
    if (currentAttempt === attempt) reset()
  } catch (cause) {
    if (currentAttempt !== attempt) return
    reset()
    error.value = cause?.message || '本次验证失败，请重新采集。'
  } finally {
    payload.frames.length = 0
  }
}

onBeforeUnmount(reset)
</script>

<template>
  <div class="face-camera">
    <div class="face-preview" :class="{ 'face-preview--live': isLive }">
      <video v-show="isLive" ref="video" muted playsinline aria-label="摄像头实时预览"></video>
      <div v-if="isLive" class="preview-guide" aria-hidden="true"></div>
      <div v-if="isLive" class="preview-indicators">
        <span class="preview-live"><i></i> 摄像头已开启</span>
        <span class="preview-timer">{{ secondsLeft }} 秒</span>
      </div>
      <span v-if="isLive" class="preview-guide-label">取景辅助</span>
      <div v-else class="preview-empty">
        <VideoCamera aria-hidden="true" />
        <span>{{ phase === 'opening' ? '正在开启摄像头…' : phase === 'verifying' ? '正在处理采集结果…' : '摄像头未开启' }}</span>
      </div>
    </div>

    <ol class="capture-steps" aria-label="采集步骤">
      <li :class="{ current: phase === 'front', complete: phase === 'turn' || phase === 'verifying' }">
        <Check v-if="phase === 'turn' || phase === 'verifying'" aria-hidden="true" />
        <span v-else>1</span>
        正面采集
      </li>
      <li :class="{ current: phase === 'turn', complete: phase === 'verifying' }">
        <Check v-if="phase === 'verifying'" aria-hidden="true" />
        <span v-else>2</span>
        按提示转头
      </li>
    </ol>
    <p class="capture-instruction" aria-live="polite">
      <template v-if="phase === 'front'">保持正脸，确保面部在取景框内，再点击采集。</template>
      <template v-else-if="phase === 'turn'">将鼻尖转向<strong>画面{{ turnLabel }}</strong>，保持姿势并采集。</template>
      <template v-else>请在光线充足处采集，确保画面内只有本人。</template>
    </p>
    <p v-if="error" class="camera-error" role="alert">{{ error }}</p>

    <div class="camera-actions">
      <button v-if="phase === 'idle'" type="button" class="camera-primary" :disabled="disabled" @click="start">
        <Camera aria-hidden="true" />{{ startLabel }}
      </button>
      <button v-else-if="isLive" type="button" class="camera-primary" @click="capture">
        <Camera aria-hidden="true" />{{ phase === 'front' ? '采集正面' : verifyLabel }}
      </button>
      <button v-else type="button" class="camera-primary" disabled>
        {{ phase === 'opening' ? '正在准备…' : '处理中…' }}
      </button>
      <button v-if="isLive || phase === 'opening'" type="button" class="camera-secondary" @click="cancel">取消</button>
    </div>
  </div>
</template>

<style scoped>
.face-camera {
  display: grid;
  gap: 12px;
}

.face-preview {
  position: relative;
  display: grid;
  place-items: center;
  overflow: hidden;
  isolation: isolate;
  aspect-ratio: 16 / 9;
  min-height: 145px;
  max-height: 300px;
  background: #eff5f1;
  border: 1px solid #dbe8de;
  border-radius: 14px;
}

.face-preview--live {
  background: #182c23;
  border-color: #365646;
  aspect-ratio: 4 / 3;
}

.face-preview video {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.preview-empty {
  display: grid;
  place-items: center;
  gap: 9px;
  color: #4f695b;
  font-size: 13px;
}

.preview-empty svg {
  width: 30px;
  height: 30px;
}

.preview-guide {
  position: absolute;
  z-index: 1;
  width: min(46%, 156px);
  height: 75%;
  pointer-events: none;
  border: 2px dashed #e6fff1;
  border-radius: 48% 48% 45% 45%;
  box-shadow: 0 0 0 900px rgb(7 21 15 / 19%);
}

.preview-indicators {
  position: absolute;
  z-index: 2;
  inset: 10px 10px auto;
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: white;
  font-size: 11px;
}

.preview-live,
.preview-timer,
.preview-guide-label {
  border-radius: 999px;
  background: rgb(17 36 27 / 90%);
  padding: 4px 8px;
}

.preview-live i {
  display: inline-block;
  width: 6px;
  height: 6px;
  background: #90e6a9;
  border-radius: 50%;
}

.preview-timer {
  font-variant-numeric: tabular-nums;
}

.preview-guide-label {
  position: absolute;
  z-index: 2;
  bottom: 9px;
  color: white;
  font-size: 11px;
}

.capture-steps {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.capture-steps li {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  border-radius: 8px;
  background: #f2f5f3;
  padding: 7px 8px;
  color: #566860;
  font-size: 12px;
}

.capture-steps li.current,
.capture-steps li.complete {
  background: #e0efe4;
  color: #24523d;
}

.capture-steps li.current {
  box-shadow: inset 0 0 0 1px #8cb39c;
  font-weight: 600;
}

.capture-steps li span,
.capture-steps li svg {
  display: grid;
  place-items: center;
  flex: 0 0 16px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: rgb(46 94 70 / 11%);
  font-size: 10px;
}

.capture-instruction,
.camera-error {
  margin: 0;
  color: #51655b;
  font-size: 13px;
  line-height: 1.5;
}

.camera-error {
  border-radius: 8px;
  background: #fff0ed;
  padding: 8px 10px;
  color: #9b392e;
}

.camera-actions {
  display: flex;
  gap: 8px;
}

.camera-actions button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 44px;
  padding: 8px 14px;
  border-radius: 9px;
  font: inherit;
  cursor: pointer;
}

.camera-actions button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.camera-actions svg {
  width: 18px;
  height: 18px;
}

.camera-primary {
  flex: 1;
  border: 1px solid #446b55;
  background: #446b55;
  color: #fff;
}

.camera-primary:hover:not(:disabled) {
  background: #345842;
}

.camera-secondary {
  border: 1px solid #cddbd2;
  background: #fff;
  color: #435d4e;
}
</style>
