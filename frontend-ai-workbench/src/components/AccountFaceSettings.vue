<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, CircleCheck, InfoFilled, Lock, RefreshRight, VideoCamera } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { apiDelete, apiGet, apiPost, apiPut } from '../api'
import FaceCamera from './FaceCamera.vue'

const profile = ref(null)
const loading = ref(true)
const enabled = ref(false)
const available = ref(false)
const checkedAt = ref('')
const error = ref('')
const feedback = ref('')
const dialogOpen = ref(false)
const mode = ref('enroll')
const password = ref('')
const consent = ref(false)
const facePhase = ref('idle')
const deleting = ref(false)
const togglePending = ref(false)
const dialogError = ref('')
const capturing = computed(() => facePhase.value !== 'idle')
const submitting = computed(() => deleting.value || facePhase.value === 'verifying')
const dialogTitle = computed(() => {
  if (mode.value === 'revoke') return '撤销人脸登录'
  if (mode.value === 'pause') return '暂停人脸登录'
  if (mode.value === 'resume') return '恢复人脸登录'
  return profile.value?.enrolled ? '重新录入人脸' : '录入人脸'
})
const updatedLabel = computed(() => {
  if (!profile.value?.updatedAt) return ''
  const date = new Date(profile.value.updatedAt)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('zh-CN', { hour12: false })
})
const consentInfo = computed(() => {
  const c = profile.value?.consent
  if (!c) return null
  return {
    version: c.version || '',
    purpose: c.purpose || '',
    consentedAt: c.consentedAt ? c.consentedAt.replace('T', ' ').substring(0, 19) : '',
    revokedAt: c.revokedAt ? c.revokedAt.replace('T', ' ').substring(0, 19) : ''
  }
})
let disposed = false

async function loadProfile() {
  loading.value = true
  error.value = ''
  try {
    const status = await apiGet('/user/face/status')
    enabled.value = status?.enabled === true
    available.value = status?.available === true
    checkedAt.value = status?.checkedAt || ''
    if (disposed) return
    if (!enabled.value || !available.value) { profile.value = null; return }
    const data = await apiGet('/user/face/profile')
    if (!disposed) profile.value = data
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '无法获取人脸录入状态，请重试。'
  } finally {
    if (!disposed) loading.value = false
  }
}

function openDialog(nextMode) {
  password.value = ''
  consent.value = false
  dialogError.value = ''
  facePhase.value = 'idle'
  mode.value = nextMode
  dialogOpen.value = true
}

function closeDialog(done) {
  if (submitting.value) return
  dialogOpen.value = false
  clearCredentials()
  if (typeof done === 'function') done()
}

function clearCredentials() {
  password.value = ''
  consent.value = false
  dialogError.value = ''
  facePhase.value = 'idle'
}

function onCaptureState(state) {
  facePhase.value = state
}

function requestEnrollment() {
  return apiPost('/user/face/profile/challenge', { password: password.value })
}

async function saveEnrollment(capture) {
  const wasEnrolled = profile.value?.enrolled
  const result = await apiPut('/user/face/profile', { ...capture, consent: consent.value })
  if (disposed) return
  profile.value = result
  feedback.value = wasEnrolled ? '人脸已重新录入，下次登录将使用新的模板。' : '人脸录入成功，现在可以使用人脸登录。'
  dialogOpen.value = false
  clearCredentials()
  ElMessage.success(feedback.value)
}

async function revokeEnrollment() {
  if (!password.value || submitting.value) return
  deleting.value = true
  dialogError.value = ''
  try {
    await apiDelete('/user/face/profile', { password: password.value })
    if (disposed) return
    profile.value = { enrolled: false, updatedAt: null }
    feedback.value = '人脸登录已关闭，已删除登记的人脸模板。'
    dialogOpen.value = false
    clearCredentials()
  } catch (cause) {
    if (!disposed) dialogError.value = cause?.message || '撤销失败，请重试。'
  } finally {
    password.value = ''
    deleting.value = false
  }
}

async function confirmToggle() {
  if (!password.value || togglePending.value) return
  togglePending.value = true
  dialogError.value = ''
  const target = mode.value === 'resume'
  try {
    await apiPost('/user/face/enabled', { password: password.value, enabled: target })
    if (disposed) return
    profile.value = { ...profile.value, enabled: target }
    dialogOpen.value = false
    clearCredentials()
    ElMessage.success(target ? '已恢复人脸登录' : '已暂停人脸登录')
  } catch (cause) {
    if (!disposed) dialogError.value = cause?.message || '操作失败，请重试'
  } finally {
    togglePending.value = false
  }
}

onMounted(loadProfile)
onBeforeUnmount(() => { disposed = true; clearCredentials() })
</script>

<template>
  <section class="account-panel account-face-settings">
    <header class="account-panel-heading"><span class="account-panel-icon"><Lock aria-hidden="true" /></span><div><h2>人脸与登录</h2><p>管理你的人脸登录方式，便捷进入工作空间。</p></div></header>
    <p v-if="feedback" class="account-feedback account-feedback--success" role="status"><Check aria-hidden="true" />{{ feedback }}</p>
    <p v-if="error" class="account-feedback account-feedback--error" role="alert">{{ error }}<button type="button" @click="loadProfile">重试</button></p>
    <p v-if="loading" class="account-loading" role="status">正在获取人脸录入状态…</p>
    <div v-else-if="!enabled" class="face-unavailable"><InfoFilled aria-hidden="true" /><h3>人脸登录未启用</h3><p>平台尚未启用人脸服务。你可以继续使用账号密码登录。</p><button class="account-button account-button--plain" type="button" @click="loadProfile">重新检查</button></div>
    <div v-else-if="!available" class="face-unavailable"><InfoFilled aria-hidden="true" /><h3>人脸服务暂不可用</h3><p>人脸识别服务暂时无法连接，请稍后重试。你可以继续使用账号密码登录。</p><small v-if="checkedAt" class="face-status-time">最近检查：{{ checkedAt.replace('T', ' ').substring(0, 19) }}</small><button class="account-button account-button--plain" type="button" @click="loadProfile">重新检查</button></div>
    <template v-else-if="profile">
      <div class="face-registration-card">
        <span class="face-registration-icon"><VideoCamera aria-hidden="true" /></span>
        <div><h3>人脸登录 <span class="face-registration-tag" :class="{ enrolled: profile.enrolled, paused: profile.enrolled && !profile.enabled }">{{ !profile.enrolled ? '未录入' : profile.enabled ? '已开启' : '已暂停' }}</span></h3><p>{{ !profile.enrolled ? '录入你的人脸，通过人脸验证快速登录平台。' : profile.enabled ? '已录入你的人脸，下次可在登录页使用人脸验证。' : '已暂停人脸登录，模板保留，可随时恢复。' }}</p><small v-if="updatedLabel">最近录入：{{ updatedLabel }}</small><small v-if="consentInfo">授权时间：{{ consentInfo.consentedAt || '—' }}（说明版本 {{ consentInfo.version }}）</small><small v-if="consentInfo?.revokedAt">已撤回：{{ consentInfo.revokedAt }}</small></div>
      </div>
      <div class="face-settings-actions"><button type="button" class="account-button account-button--primary" @click="openDialog('enroll')"><RefreshRight v-if="profile.enrolled" aria-hidden="true" /><VideoCamera v-else aria-hidden="true" />{{ profile.enrolled ? '重新录入' : '录入人脸' }}</button><button v-if="profile.enrolled && profile.enabled" type="button" class="account-button account-button--plain" @click="openDialog('pause')">暂停人脸登录</button><button v-if="profile.enrolled && !profile.enabled" type="button" class="account-button account-button--plain" @click="openDialog('resume')">恢复人脸登录</button><button v-if="profile.enrolled" type="button" class="account-button account-button--danger" @click="openDialog('revoke')">撤销人脸登录</button></div>
      <div class="face-how-it-works"><h3>只需三步，完成录入</h3><ol><li><span>1</span><div><strong>确认身份</strong><p>输入当前账号密码</p></div></li><li><span>2</span><div><strong>眨眼张嘴</strong><p>按提示眨眼并张合嘴巴完成活体验证</p></div></li><li><span>3</span><div><strong>完成录入</strong><p>下次即可使用人脸登录</p></div></li></ol></div>
      <details class="face-privacy">
        <summary><CircleCheck aria-hidden="true" /><span>隐私说明与操作记录</span></summary>
        <div class="face-privacy-body">
          <h4>采集与用途</h4>
          <p>采集内容：摄像头实时画面中的正脸图像；用途：提取人脸特征模板，仅用于本平台登录核验。</p>
          <p>保存内容：仅保存特征模板（128 维向量），原始画面在处理后立即丢弃，不保存照片。</p>
          <p>撤回方法：在个人中心「撤销人脸登录」即可删除模板并吊销相关会话。</p>
          <h4>操作记录</h4>
          <ul>
            <li v-if="consentInfo">授权时间：{{ consentInfo.consentedAt || '—' }}（说明版本 {{ consentInfo.version }}）</li>
            <li v-if="updatedLabel">最近录入：{{ updatedLabel }}</li>
            <li v-if="consentInfo?.revokedAt">撤回时间：{{ consentInfo.revokedAt }}</li>
            <li v-if="!consentInfo && !updatedLabel">暂无操作记录</li>
          </ul>
        </div>
      </details>
    </template>
  </section>

  <el-dialog
    v-model="dialogOpen"
    :title="dialogTitle"
    width="min(580px, calc(100vw - 32px))"
    class="account-face-dialog"
    append-to-body
    destroy-on-close
    align-center
    :close-on-click-modal="false"
    :close-on-press-escape="!submitting"
    :show-close="!submitting"
    :before-close="closeDialog"
    @closed="clearCredentials"
  >
    <div v-if="dialogOpen" class="face-dialog-content">
      <p class="face-dialog-intro">{{ mode === 'revoke' ? '撤销后将删除你已登记的人脸模板，并使该账号的所有人脸登录会话立即失效。之后仍可使用账号密码登录。' : mode === 'pause' ? '暂停后该账号将暂时无法使用人脸登录（模板保留，可随时恢复）。' : mode === 'resume' ? '恢复后即可使用人脸登录，模板保持不变。' : '请在光线充足的环境中操作，摘下遮挡面部的物品，并确保画面内只有本人。' }}</p>
      <p v-if="dialogError" class="account-feedback account-feedback--error" role="alert">{{ dialogError }}</p>
      <form v-if="mode === 'revoke'" @submit.prevent="revokeEnrollment">
        <label class="account-field"><span>当前账号密码</span><input v-model="password" type="password" autocomplete="current-password" placeholder="输入密码，确认是本人操作" :disabled="deleting" required /></label>
        <div class="face-dialog-footer"><button class="account-button account-button--plain" type="button" :disabled="deleting" @click="closeDialog">取消</button><button class="account-button account-button--danger" type="submit" :disabled="!password || deleting">{{ deleting ? '正在撤销…' : '确认撤销' }}</button></div>
      </form>
      <form v-else-if="mode === 'pause' || mode === 'resume'" @submit.prevent="confirmToggle">
        <label class="account-field"><span>当前账号密码</span><input v-model="password" type="password" autocomplete="current-password" placeholder="输入密码，确认是本人操作" :disabled="togglePending" required /></label>
        <div class="face-dialog-footer"><button class="account-button account-button--plain" type="button" :disabled="togglePending" @click="closeDialog">取消</button><button class="account-button account-button--danger" type="submit" :disabled="!password || togglePending">{{ togglePending ? '正在处理…' : mode === 'pause' ? '确认暂停' : '确认恢复' }}</button></div>
      </form>
      <template v-else>
        <label class="account-field"><span>当前账号密码</span><input v-model="password" type="password" autocomplete="current-password" placeholder="输入密码，确认是本人操作" :disabled="capturing" /></label>
        <label class="face-dialog-consent"><input v-model="consent" type="checkbox" :disabled="capturing" /><span>我同意采集本人的人脸图像并提取特征，特征模板仅用于本平台登录。</span></label>
        <FaceCamera :disabled="!password || !consent" :request-challenge="requestEnrollment" :verify="saveEnrollment" start-label="开启摄像头并录入" verify-label="采集并保存" @state="onCaptureState" />
        <div class="face-dialog-footer"><span><Lock aria-hidden="true" />采集完成或关闭窗口后自动关闭摄像头</span><button class="account-button account-button--plain" type="button" :disabled="submitting" @click="closeDialog">{{ submitting ? '正在保存…' : '关闭' }}</button></div>
      </template>
    </div>
  </el-dialog>
</template>

<style scoped>
.account-face-settings > .account-panel-heading { border-bottom: 1px solid #eff2ec; margin-bottom: 24px; }
.face-registration-card { display: flex; align-items: center; gap: 17px; padding: 22px; border: 1px solid #e2eadb; border-radius: 12px; background: #f7faf3; }
.face-registration-icon { display: grid; place-items: center; flex: 0 0 54px; width: 54px; height: 54px; border-radius: 16px; background: #e9f0df; color: #769460; }
.face-registration-icon svg { width: 26px; height: 26px; }
.face-registration-card h3 { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin: 0 0 9px; font-size: 15px; }
.face-registration-card p { margin: 0; font-size: 12px; color: #8a9b7b; line-height: 1.8; }
.face-registration-card small { display: block; margin-top: 10px; color: #9caa8e; font-size: 10px; }
.face-registration-tag { padding: 3px 7px; border-radius: 4px; background: #e9ede5; color: #94a086; font-size: 10px; font-weight: 400; }
.face-registration-tag.enrolled { background: #deecd5; color: #63834e; }
.face-registration-tag.paused { background: #f7ead9; color: #b07a2e; }
.face-settings-actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 20px; }
.face-how-it-works { margin-top: 30px; padding-top: 24px; border-top: 1px solid #eff2ec; }
.face-how-it-works h3 { margin: 0 0 20px; font-size: 12px; font-weight: 500; color: #829475; }
.face-how-it-works ol { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 13px; padding: 0; margin: 0; list-style: none; }
.face-how-it-works li { display: flex; align-items: flex-start; gap: 8px; }
.face-how-it-works li > span { display: grid; place-items: center; flex: 0 0 23px; height: 23px; border-radius: 50%; background: #f1f5ea; color: #8b9f76; font-size: 11px; }
.face-how-it-works strong { font-size: 11px; font-weight: 500; color: #718465; }
.face-how-it-works p { margin: 7px 0 0; font-size: 10px; color: #a2ad96; line-height: 1.7; }
.face-privacy { margin-top: 28px; border: 1px solid #e7edde; border-radius: 10px; background: #f8faf5; }
.face-privacy summary { display: flex; align-items: center; gap: 8px; padding: 14px 16px; cursor: pointer; font-size: 12px; font-weight: 500; color: #819573; list-style: none; }
.face-privacy summary::-webkit-details-marker { display: none; }
.face-privacy summary > svg { width: 15px; height: 15px; color: #8ba476; }
.face-privacy-body { padding: 0 16px 16px; }
.face-privacy-body h4 { margin: 14px 0 6px; font-size: 11px; color: #718465; font-weight: 600; }
.face-privacy-body p { margin: 4px 0; font-size: 11px; color: #97a58c; line-height: 1.8; }
.face-privacy-body ul { margin: 4px 0; padding-left: 16px; }
.face-privacy-body li { font-size: 11px; color: #97a58c; line-height: 1.9; }
.face-unavailable { text-align: center; padding: 24px 10px; color: #8d9e7f; }
.face-unavailable > svg { width: 36px; height: 36px; color: #a6b896; }
.face-unavailable h3 { font-size: 16px; font-weight: 500; }
.face-unavailable p { font-size: 12px; line-height: 1.9; margin-bottom: 20px; }
.face-status-time { display: block; margin: -12px 0 14px; font-size: 11px; color: #a2ad96; }
.face-dialog-intro { margin: 0 0 20px; font-size: 12px; line-height: 1.9; color: #8b9981; }
.face-dialog-consent { display: flex; align-items: flex-start; gap: 8px; margin: 16px 0 18px; font-size: 11px; line-height: 1.8; color: #87977c; }
.face-dialog-consent input { flex: 0 0 14px; width: 14px; height: 14px; margin: 3px 0 0; accent-color: #50734c; }
.face-dialog-footer { display: flex; align-items: center; justify-content: flex-end; flex-wrap: wrap; gap: 12px; padding-top: 17px; margin-top: 20px; border-top: 1px solid #edf1e7; }
.face-dialog-footer > span { display: flex; align-items: center; gap: 4px; margin-right: auto; font-size: 10px; color: #9da991; }
.face-dialog-footer svg { width: 12px; height: 12px; }
@media (max-width: 520px) { .face-registration-card { padding: 17px 12px; gap: 12px; } .face-registration-icon { flex-basis: 40px; height: 40px; } .face-how-it-works ol { grid-template-columns: 1fr; gap: 18px; } }
</style>

<style>
.account-face-dialog { --el-dialog-border-radius: 16px; --el-dialog-padding-primary: 25px; --el-color-primary: #50734c; max-height: calc(100dvh - 32px); overflow-y: auto; }
.account-face-dialog .el-dialog__title { color: #354d36; font-size: 18px; font-weight: 600; }
.account-face-dialog .el-dialog__header { padding-bottom: 18px; }
.account-face-dialog .face-preview { width: 100%; max-height: min(210px, 27dvh); }
</style>
