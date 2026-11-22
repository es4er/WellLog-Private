<script setup>
import { computed, onMounted, ref } from 'vue'
import { ArrowLeft, Lock } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { apiDelete, apiGet, apiPost, apiPut, isFaceAuthEnabled } from '../api'
import FaceCamera from '../components/FaceCamera.vue'

const profile = ref(null)
const loading = ref(true)
const error = ref('')
const message = ref('')
const password = ref('')
const consent = ref(false)
const facePhase = ref('idle')
const deleting = ref(false)
const capturing = computed(() => facePhase.value !== 'idle')

const updatedLabel = computed(() => {
  if (!profile.value?.updatedAt) return ''
  const date = new Date(profile.value.updatedAt)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('zh-CN', { hour12: false })
})

async function loadProfile() {
  loading.value = true
  error.value = ''
  try {
    if (!await isFaceAuthEnabled()) {
      throw new Error('当前无法使用人脸功能，请确认平台已启用人脸服务。')
    }
    profile.value = await apiGet('/user/face/profile')
  } catch (cause) {
    error.value = cause?.message || '无法获取人脸录入状态。'
  } finally {
    loading.value = false
  }
}

function onCaptureState(state) {
  facePhase.value = state
  if (state === 'opening') {
    error.value = ''
    message.value = ''
  }
  if (state === 'idle') password.value = ''
}

function requestEnrollment() {
  const credentials = { password: password.value }
  password.value = ''
  return apiPost('/user/face/profile/challenge', credentials)
}

async function saveEnrollment(capture) {
  const wasEnrolled = profile.value.enrolled
  profile.value = await apiPut('/user/face/profile', { ...capture, consent: consent.value })
  consent.value = false
  ElMessage.success({
    message: wasEnrolled ? '人脸重录成功，下次登录将使用新模板。' : '人脸录入成功，退出后可使用人脸登录。',
    duration: 5000,
    showClose: true
  })
}

async function revokeEnrollment() {
  if (!password.value || deleting.value || capturing.value) return
  if (!window.confirm('撤销后将删除已登记的特征模板。确定撤销人脸登录吗？')) return
  deleting.value = true
  error.value = ''
  message.value = ''
  try {
    await apiDelete('/user/face/profile', { password: password.value })
    profile.value = { enrolled: false, updatedAt: null }
    message.value = '人脸模板已删除。'
    consent.value = false
  } catch (cause) {
    error.value = cause?.message || '撤销失败，请重试。'
  } finally {
    password.value = ''
    deleting.value = false
  }
}

onMounted(loadProfile)
</script>

<template>
  <section class="account-face-page">
    <header class="account-header">
      <div>
        <h1>人脸设置</h1>
        <p>为当前账号录入、重录或撤销人脸登录。</p>
      </div>
      <RouterLink class="back-link" :to="{ name: 'workbench' }">
        <ArrowLeft aria-hidden="true" />返回工作台
      </RouterLink>
    </header>

    <p v-if="message" class="profile-feedback profile-feedback--ok" role="status">{{ message }}</p>
    <p v-if="error" class="profile-feedback profile-feedback--error" role="alert">{{ error }}</p>

    <div v-if="loading" class="face-panel" role="status">正在获取人脸录入状态…</div>
    <div v-else-if="!profile" class="face-panel">
      <button type="button" class="profile-action" @click="loadProfile">重新加载</button>
    </div>

    <div v-else class="face-settings-grid">
      <div class="face-panel">
        <div class="profile-status">
          <Lock aria-hidden="true" />
          <div>
            <h2>人脸管理</h2>
            <p v-if="updatedLabel">
              最近更新 <time :datetime="profile.updatedAt">{{ updatedLabel }}</time>
            </p>
          </div>
          <span class="status-label" :class="{ 'status-label--active': profile.enrolled }">
            {{ profile.enrolled ? '已录入' : '未录入' }}
          </span>
        </div>

        <label class="password-field">
          <span>当前账号密码</span>
          <input
            v-model="password"
            type="password"
            autocomplete="current-password"
            placeholder="输入密码确认身份"
            :disabled="capturing || deleting"
          />
        </label>
        <label class="consent-field">
          <input v-model="consent" type="checkbox" :disabled="capturing || deleting" />
          <span>我同意采集本人的人脸图像并提取特征，特征模板仅用于本平台登录。原始画面在处理后丢弃。</span>
        </label>
        <div v-if="profile.enrolled" class="revoke-row">
          <button
            class="profile-action profile-action--danger"
            type="button"
            :disabled="!password || capturing || deleting"
            @click="revokeEnrollment"
          >{{ deleting ? '撤销中…' : '撤销人脸登录' }}</button>
          <p>撤销会删除已录入的模板，之后可继续使用账号密码登录。</p>
        </div>
      </div>

      <div class="face-panel">
        <h2>{{ profile.enrolled ? '重录人脸' : '录入人脸' }}</h2>
        <p class="panel-description">输入当前密码并确认同意后，开启摄像头拍摄一张正脸照。</p>
        <FaceCamera
          :disabled="!password || !consent || deleting"
          :request-challenge="requestEnrollment"
          :verify="saveEnrollment"
          :start-label="profile.enrolled ? '开始重录' : '开始录入'"
          verify-label="采集并保存"
          @state="onCaptureState"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.account-face-page {
  width: min(100%, 1080px);
  margin: 0 auto;
  color: #23382d;
}

.account-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 22px;
}

.account-header h1 {
  margin: 0 0 6px;
  color: #182a20;
  font-size: clamp(26px, 3vw, 36px);
  line-height: 1.2;
}

.account-header p,
.panel-description,
.revoke-row p {
  margin: 0;
  color: #566a60;
  font-size: 14px;
  line-height: 1.55;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid #c9dbce;
  border-radius: 9px;
  padding: 8px 12px;
  background: #f7faf8;
  color: #365e48;
  font-size: 13px;
  text-decoration: none;
}

.back-link svg {
  width: 15px;
  height: 15px;
}

.face-settings-grid {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  align-items: start;
  gap: 18px;
}

.face-panel {
  min-width: 0;
  border: 1px solid #dbe7dd;
  border-radius: 16px;
  padding: clamp(17px, 2.4vw, 25px);
  background: #fff;
  box-shadow: 0 10px 24px rgb(42 84 60 / 6%);
}

.face-panel h2 {
  margin: 0;
  color: #23382d;
  font-size: 19px;
  line-height: 1.25;
}

.panel-description {
  margin: 7px 0 14px;
}

.profile-status {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  padding-bottom: 16px;
  border-bottom: 1px solid #edf1ee;
}

.profile-status > svg {
  flex: 0 0 22px;
  width: 22px;
  height: 22px;
  color: #446b55;
}

.profile-status > div {
  flex: 1 1 145px;
}

.profile-status p {
  margin: 5px 0 0;
  color: #566a60;
  font-size: 12px;
}

.status-label {
  border-radius: 999px;
  padding: 5px 9px;
  background: #eef1ee;
  color: #4b6155;
  font-size: 12px;
  font-weight: 600;
}

.status-label--active {
  background: #dceee0;
  color: #24543b;
}

.password-field {
  display: grid;
  gap: 8px;
  margin: 18px 0 14px;
  font-size: 14px;
  font-weight: 600;
}

.password-field input {
  width: 100%;
  min-height: 43px;
  border: 1px solid #d5e0d9;
  border-radius: 9px;
  padding: 8px 11px;
  color: #23382d;
  font: inherit;
  font-weight: 400;
}

.password-field input:focus-visible,
.profile-action:focus-visible,
.back-link:focus-visible {
  outline: 2px solid #5f9473;
  outline-offset: 2px;
}

.consent-field {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  color: #44594d;
  font-size: 13px;
  line-height: 1.65;
}

.consent-field input {
  flex: 0 0 auto;
  width: 16px;
  height: 16px;
  margin: 3px 0 0;
  accent-color: #446b55;
}

.revoke-row {
  display: grid;
  justify-items: start;
  gap: 8px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid #edf1ee;
}

.revoke-row p {
  font-size: 12px;
}

.profile-action {
  min-height: 37px;
  border: 1px solid #c9dbce;
  border-radius: 8px;
  padding: 7px 12px;
  background: #f7faf8;
  color: #365e48;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.profile-action--danger {
  border-color: #e8cbc5;
  background: #fff7f5;
  color: #963e33;
}

.profile-action:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.profile-feedback {
  margin: 0 0 14px;
  border-radius: 9px;
  padding: 10px 13px;
  font-size: 14px;
}

.profile-feedback--ok {
  background: #e5f3e9;
  color: #24543b;
}

.profile-feedback--error {
  background: #fff0ed;
  color: #963e33;
}

@media (max-width: 950px) {
  .face-settings-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
