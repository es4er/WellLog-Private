<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { Camera, Check, Loading, VideoCamera } from '@element-plus/icons-vue'

const props = defineProps({
  requestChallenge: { type: Function, default: null },
  verify: { type: Function, required: true },
  startLabel: { type: String, default: '开启摄像头' },
  verifyLabel: { type: String, default: '采集并验证' },
  disabled: Boolean,
  scanning: Boolean,
  voiceEnabled: { type: Boolean, default: true }
})
const emit = defineEmits(['state'])

const video = ref(null)
const phase = ref('idle')
const secondsLeft = ref(0)
const error = ref('')
const isLive = computed(() => phase.value === 'front' || phase.value === 'liveness')
const isScanning = computed(() => props.scanning && (isLive.value || phase.value === 'verifying'))

// 活体检测：连续采集多帧，供后端检测眨眼与张嘴动作。
const LIVENESS_FRAMES = 18
const FRAME_INTERVAL_MS = 160
const livenessStage = ref('blink') // 'blink' | 'mouth'
const captureProgress = ref(0)

function speak(text) {
  if (!props.voiceEnabled || !window.speechSynthesis) return
  try {
    const utter = new SpeechSynthesisUtterance(text)
    utter.lang = 'zh-CN'
    utter.rate = 1
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(utter)
  } catch {
    // 语音播报失败不影响采集流程
  }
}

let stream
let challengeId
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
  expiresAt = undefined
  secondsLeft.value = 0
  captureProgress.value = 0
  livenessStage.value = 'blink'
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

    if (props.requestChallenge) {
      const challenge = await props.requestChallenge()
      if (currentAttempt !== attempt) return
      if (!challenge?.challengeId || !(challenge.expiresIn > 0)) {
        throw new Error('采集挑战不可用，请重试。')
      }
      challengeId = challenge.challengeId
      expiresAt = Date.now() + challenge.expiresIn * 1000
      secondsLeft.value = Math.ceil(challenge.expiresIn)
      timer = setInterval(refreshTimer, 250)
    } else {
      challengeId = undefined
      expiresAt = Infinity
      secondsLeft.value = 0
    }
    setPhase('front')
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
  const currentAttempt = attempt
  setPhase('liveness')
  captureProgress.value = 0
  livenessStage.value = 'blink'
  speak('请正对摄像头，眨一下眼睛')
  const frames = []
  try {
    for (let i = 0; i < LIVENESS_FRAMES; i += 1) {
      frames.push(readFrame())
      captureProgress.value = i + 1
      if (i === Math.floor(LIVENESS_FRAMES / 2)) {
        livenessStage.value = 'mouth'
        speak('请张合一下嘴巴')
      }
      await new Promise((resolve) => setTimeout(resolve, FRAME_INTERVAL_MS))
    }
  } catch (cause) {
    if (currentAttempt !== attempt) return
    reset()
    error.value = cause?.message || '采集画面无效，请重试。'
    return
  }
  const payload = { challengeId, frames }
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
    <div class="face-preview" :class="{ 'face-preview--live': isLive, 'face-preview--scanning': isScanning, 'face-preview--verifying': phase === 'verifying' }" :aria-busy="phase === 'verifying'">
      <video v-show="isLive" ref="video" muted playsinline aria-label="摄像头实时预览"></video>
      <div v-if="isLive" class="preview-guide" aria-hidden="true"></div>
      <div v-if="isScanning" class="face-scan-overlay" aria-hidden="true">
        <div class="face-scan-grid"></div>
        <div class="face-scan-frame"><i></i><i></i><i></i><i></i><div class="face-scan-line"></div></div>
      </div>
      <div v-if="isLive" class="preview-indicators">
        <span class="preview-live"><i></i> 摄像头已开启</span>
        <span v-if="secondsLeft > 0" class="preview-timer">{{ secondsLeft }} 秒</span>
      </div>
      <span v-if="isLive && phase !== 'liveness'" class="preview-guide-label">{{ scanning ? '正对取景框 · 保持正脸' : '正脸取景辅助' }}</span>
      <div v-if="phase === 'liveness'" class="liveness-prompt" aria-live="polite">
        <strong>{{ livenessStage === 'blink' ? '请眨一下眼睛' : '请张合嘴巴' }}</strong>
        <span class="liveness-progress">{{ captureProgress }} / {{ LIVENESS_FRAMES }}</span>
      </div>
      <div v-else class="preview-empty" :class="{ 'preview-empty--verifying': phase === 'verifying' }" role="status">
        <Loading v-if="phase === 'verifying'" class="face-recognition-spinner" aria-hidden="true" /><VideoCamera v-else aria-hidden="true" />
        <span>{{ phase === 'opening' ? '正在开启摄像头…' : phase === 'verifying' ? '正在识别人脸，请稍候…' : '摄像头未开启' }}</span>
      </div>
    </div>

    <ol class="capture-steps" aria-label="采集步骤">
      <li :class="{ current: phase === 'front', complete: phase === 'liveness' || phase === 'verifying' }">
        <Check v-if="phase === 'liveness' || phase === 'verifying'" aria-hidden="true" />
        <span v-else>1</span>
        正脸取景
      </li>
      <li :class="{ current: phase === 'liveness' || phase === 'verifying' }">
        <Loading v-if="phase === 'verifying'" class="face-recognition-spinner" aria-hidden="true" />
        <Check v-else-if="phase === 'liveness'" aria-hidden="true" />
        <span v-else>2</span>
        眨眼张嘴
      </li>
      <li :class="{ current: phase === 'verifying' }">
        <Loading v-if="phase === 'verifying'" class="face-recognition-spinner" aria-hidden="true" /><span v-else>3</span>
        识别验证
      </li>
    </ol>
    <p class="capture-instruction" aria-live="polite">
      <template v-if="phase === 'front'">请正对摄像头，面部保持在取景框内，点击下方按钮开始采集。</template>
      <template v-else-if="phase === 'liveness'">采集进行中，请保持正脸并自然眨一下眼睛、张合一下嘴巴。</template>
      <template v-else-if="phase === 'verifying'">画面已采集，正在验证，请稍候。</template>
      <template v-else>请在光线充足处采集，确保画面内只有本人。</template>
    </p>
    <p v-if="error" class="camera-error" role="alert">{{ error }}</p>

    <div class="camera-actions">
      <button v-if="phase === 'idle'" type="button" class="camera-primary" :disabled="disabled" @click="start">
        <Camera aria-hidden="true" />{{ startLabel }}
      </button>
      <button v-else-if="phase === 'front'" type="button" class="camera-primary" @click="capture">
        <Camera aria-hidden="true" />{{ verifyLabel }}
      </button>
      <button v-else type="button" class="camera-primary" disabled>
        <Loading v-if="phase === 'verifying' || phase === 'liveness'" class="face-recognition-spinner" aria-hidden="true" />{{ phase === 'opening' ? '正在准备…' : phase === 'liveness' ? '正在采集…' : '正在识别…' }}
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

.face-preview--verifying { background: #142c24; border-color: #365646; }
.face-scan-overlay { position: absolute; z-index: 1; inset: 0; pointer-events: none; }
.face-scan-grid { position: absolute; inset: 0; opacity: .16; background-image: linear-gradient(#85e7b9 1px, transparent 1px), linear-gradient(90deg, #85e7b9 1px, transparent 1px); background-size: 26px 26px; mask-image: radial-gradient(ellipse, #000, transparent 75%); }
.face-scan-frame { position: absolute; inset: 12% 22%; overflow: hidden; border-radius: 15px; }
.face-scan-frame > i { position: absolute; width: 22px; height: 22px; border: solid #a0f1c9; filter: drop-shadow(0 0 5px #7fffc2); }
.face-scan-frame > i:nth-child(1) { inset: 0 auto auto 0; border-width: 2px 0 0 2px; border-radius: 12px 0 0; }
.face-scan-frame > i:nth-child(2) { inset: 0 0 auto auto; border-width: 2px 2px 0 0; border-radius: 0 12px 0 0; }
.face-scan-frame > i:nth-child(3) { inset: auto auto 0 0; border-width: 0 0 2px 2px; border-radius: 0 0 0 12px; }
.face-scan-frame > i:nth-child(4) { inset: auto 0 0 auto; border-width: 0 2px 2px 0; border-radius: 0 0 12px; }
.face-scan-line { position: absolute; inset: 0 0 auto; height: 24%; border-bottom: 2px solid #b7ffe0; background: linear-gradient(transparent, rgb(121 255 192 / 28%)); box-shadow: 0 5px 15px -8px #8fffc8; animation: face-scan-sweep 2.2s ease-in-out infinite alternate; }
.face-preview .preview-empty--verifying { position: relative; z-index: 2; color: #c1f7da; }
.face-recognition-spinner { animation: face-recognition-spin 1.1s linear infinite; }
@keyframes face-scan-sweep { from { top: 0; } to { top: 76%; } }
@keyframes face-recognition-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .face-scan-line { animation: none; top: 40%; } .face-recognition-spinner { animation: none; } }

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

.liveness-prompt {
  position: absolute;
  z-index: 3;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  pointer-events: none;
}

.liveness-prompt strong {
  font-size: 32px;
  color: #fff;
  text-shadow: 0 2px 10px rgba(0, 0, 0, 0.5);
  letter-spacing: 2px;
}

.liveness-progress {
  font-size: 13px;
  color: #c1f7da;
  background: rgb(17 36 27 / 80%);
  padding: 4px 12px;
  border-radius: 999px;
  font-variant-numeric: tabular-nums;
}

.capture-steps {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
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
