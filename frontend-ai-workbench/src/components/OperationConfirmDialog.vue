<script setup>
import { ref } from 'vue'
import { Lock } from '@element-plus/icons-vue'
import { apiPost, isFaceAuthEnabled } from '../api'
import FaceCamera from './FaceCamera.vue'

const props = defineProps({
  operationType: { type: String, default: 'OPERATION' },
  title: { type: String, default: '操作二次核验' }
})

const visible = ref(false)
const summary = ref('')
const password = ref('')
const error = ref('')
const pending = ref(false)
const method = ref('password')
const faceAvailable = ref(false)
let resolveConfirm

async function open(summaryText) {
  summary.value = summaryText || ''
  password.value = ''
  error.value = ''
  method.value = 'password'
  faceAvailable.value = await isFaceAuthEnabled()
  visible.value = true
  return new Promise((resolve) => { resolveConfirm = resolve })
}

function finish(result) {
  visible.value = false
  resolveConfirm(result)
}

async function confirmByPassword() {
  if (!password.value || pending.value) return
  pending.value = true
  error.value = ''
  try {
    await apiPost('/user/confirm-operation', {
      password: password.value,
      operationType: props.operationType,
      summary: summary.value
    })
    finish(true)
  } catch (cause) {
    error.value = cause?.message || '密码核验失败，请重试'
  } finally {
    pending.value = false
  }
}

async function requestFaceChallenge() {
  return apiPost('/user/face/confirm/challenge')
}

async function verifyFace(payload) {
  await apiPost('/user/face/confirm', {
    challengeId: payload.challengeId,
    frames: payload.frames,
    operationType: props.operationType,
    summary: summary.value
  })
  finish(true)
}

function cancel() {
  visible.value = false
  resolveConfirm(false)
}

defineExpose({ open })
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="title"
    width="min(500px, calc(100vw - 32px))"
    align-center
    append-to-body
    :close-on-click-modal="false"
    :close-on-press-escape="!pending"
    :show-close="!pending"
    :before-close="cancel"
  >
    <div v-if="visible" class="confirm-dialog">
      <p class="confirm-summary"><Lock aria-hidden="true" />即将执行的操作</p>
      <div class="confirm-summary-box">{{ summary || '（无摘要）' }}</div>

      <div v-if="faceAvailable" class="confirm-method-tabs" role="tablist" aria-label="核验方式">
        <button type="button" role="tab" :aria-selected="method === 'password'" class="confirm-method-tab" :class="{ active: method === 'password' }" @click="method = 'password'">密码核验</button>
        <button type="button" role="tab" :aria-selected="method === 'face'" class="confirm-method-tab" :class="{ active: method === 'face' }" @click="method = 'face'">人脸核验</button>
      </div>

      <p v-if="error && method === 'password'" class="confirm-error" role="alert">{{ error }}</p>

      <form v-if="method === 'password'" @submit.prevent="confirmByPassword">
        <label class="confirm-field">
          <span>请输入当前账号密码以确认</span>
          <input v-model="password" type="password" autocomplete="current-password" placeholder="账号密码" :disabled="pending" />
        </label>
        <div class="confirm-actions">
          <button type="button" class="confirm-btn confirm-btn--plain" :disabled="pending" @click="cancel">取消</button>
          <button type="submit" class="confirm-btn confirm-btn--primary" :disabled="!password || pending">{{ pending ? '核验中…' : '确认执行' }}</button>
        </div>
      </form>

      <div v-else-if="method === 'face'" class="confirm-face">
        <p class="confirm-face-hint">请正对摄像头完成眨眼、张嘴核验，通过后即视为本人确认。</p>
        <FaceCamera
          :request-challenge="requestFaceChallenge"
          :verify="verifyFace"
          start-label="开启摄像头核验"
          verify-label="采集并核验"
        />
        <div class="confirm-actions">
          <button type="button" class="confirm-btn confirm-btn--plain" @click="cancel">取消</button>
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<style scoped>
.confirm-dialog { display: grid; gap: 14px; }
.confirm-summary { display: flex; align-items: center; gap: 6px; margin: 0; color: #56655f; font-size: 13px; font-weight: 600; }
.confirm-summary svg { width: 15px; height: 15px; color: #587766; }
.confirm-summary-box { padding: 12px 14px; border: 1px solid #e5ebe7; border-radius: 9px; background: #f6f9f6; color: #3a4742; font-size: 13px; line-height: 1.7; white-space: pre-wrap; }
.confirm-error { margin: 0; color: #b4553f; font-size: 12px; }
.confirm-method-tabs { display: flex; gap: 8px; }
.confirm-method-tab { flex: 1; height: 38px; border: 1px solid #d5e0d9; border-radius: 9px; background: #fff; color: #5a6b62; font: inherit; font-size: 13px; cursor: pointer; }
.confirm-method-tab.active { border-color: #587766; background: #e0efe4; color: #24523d; font-weight: 600; }
.confirm-face { display: grid; gap: 12px; }
.confirm-face-hint { margin: 0; color: #51655b; font-size: 13px; line-height: 1.6; }
.confirm-field { display: block; }
.confirm-field span { display: block; margin-bottom: 7px; color: #56655f; font-size: 13px; }
.confirm-field input { width: 100%; height: 44px; border: 1px solid #dfe6e1; border-radius: 9px; padding: 0 13px; font-size: 14px; color: #3a4742; outline: 0; box-sizing: border-box; }
.confirm-field input:focus { border-color: #7d9c8b; box-shadow: 0 0 0 3px rgba(136, 173, 152, 0.22); }
.confirm-actions { display: flex; justify-content: flex-end; gap: 10px; }
.confirm-btn { min-width: 88px; height: 40px; border-radius: 9px; font: inherit; font-size: 14px; cursor: pointer; }
.confirm-btn--plain { border: 1px solid #d5e0d9; background: #fff; color: #3d4f46; }
.confirm-btn--primary { border: 1px solid #587766; background: #587766; color: #fff; }
.confirm-btn:disabled { opacity: 0.55; cursor: not-allowed; }
</style>
