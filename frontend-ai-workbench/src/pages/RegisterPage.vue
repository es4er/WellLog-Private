<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiGet, apiPost } from '../api'
import FaceCamera from '../components/FaceCamera.vue'

const router = useRouter()
const REG_KEY = 'wms.register.id'

const step = ref(1)
const form = ref({ userCode: '', userName: '', password: '', phone: '', email: '', roleId: null })
const roleOptions = ref([])
const submitting = ref(false)
const initError = ref('')
const registrationId = ref('')
const userId = ref(null)

const consent = ref(false)
const facePhase = ref('idle')
const faceError = ref('')
const result = ref(null)

async function submitProfile() {
  initError.value = ''
  const userCode = form.value.userCode.trim()
  const userName = form.value.userName.trim()
  if (!userCode) { initError.value = '请输入账号'; return }
  if (!userName) { initError.value = '请输入姓名'; return }
  if (!form.value.password || form.value.password.length < 6) { initError.value = '密码至少 6 位'; return }
  if (!form.value.roleId) { initError.value = '请选择岗位'; return }

  submitting.value = true
  try {
    const data = await apiPost('/register/initiate', {
      userCode,
      userName,
      password: form.value.password,
      phone: form.value.phone,
      email: form.value.email,
      roleId: form.value.roleId
    })
    registrationId.value = data.registrationId
    userId.value = data.userId
    localStorage.setItem(REG_KEY, data.registrationId)
    step.value = 2
  } catch (cause) {
    initError.value = cause?.message || '注册失败，请重试'
  } finally {
    submitting.value = false
  }
}

function onFaceState(state) {
  facePhase.value = state
  if (state === 'idle') faceError.value = ''
}

async function saveFace(capture) {
  faceError.value = ''
  try {
    const profile = await apiPost(`/register/${registrationId.value}/face`, { ...capture, consent: consent.value })
    finishRegistration(true)
    return profile
  } catch (cause) {
    faceError.value = cause?.message || '人脸保存失败，请重试'
    throw cause
  }
}

function skipFace() {
  finishRegistration(false)
}

function finishRegistration(faceEnrolled) {
  result.value = { faceEnrolled }
  step.value = 3
  localStorage.removeItem(REG_KEY)
}

function goLogin() {
  router.push('/login')
}

function backToProfile() {
  step.value = 1
  consent.value = false
}

onMounted(async () => {
  try {
    roleOptions.value = await apiGet('/register/roles')
  } catch {
    roleOptions.value = []
  }
  const saved = localStorage.getItem(REG_KEY)
  if (!saved) return
  try {
    const status = await apiGet(`/register/${saved}`)
    if (!status?.accountCreated) { localStorage.removeItem(REG_KEY); return }
    registrationId.value = saved
    userId.value = status.userId
    if (status.faceEnrolled) {
      result.value = { faceEnrolled: true }
      step.value = 3
    } else {
      step.value = 2
    }
  } catch {
    localStorage.removeItem(REG_KEY)
  }
})
</script>

<template>
  <div class="login-shell register-shell">
    <section class="login-hero">
      <div class="login-brand brand-mark-wrap"><span class="brand-mark">W</span><strong class="register-brand-name">WellLog WMS</strong></div>
      <h1>开通账号，<br />一步接入协同平台</h1>
      <p>分三步完成账号开通：填写账号资料、设置人脸登录（可选）、完成开通。账号身份由系统统一分配，采集失败可继续办理，不会重复创建账号。</p>
      <ul class="login-points">
        <li>账号资料 → 人脸设置 → 完成开通</li>
        <li>人脸登录可选，之后可在个人中心补录</li>
        <li>刷新或重复提交不会重复创建账号</li>
      </ul>
    </section>

    <section class="login-panel">
      <div class="login-card register-card">
        <h2>注册账号</h2>

        <ol class="register-steps" aria-label="注册步骤">
          <li :class="{ active: step === 1, done: step > 1 }"><span>{{ step > 1 ? '✓' : '1' }}</span>账号资料</li>
          <li :class="{ active: step === 2, done: step > 2 }"><span>{{ step > 2 ? '✓' : '2' }}</span>人脸设置</li>
          <li :class="{ active: step === 3 }"><span>3</span>完成</li>
        </ol>

        <template v-if="step === 1">
          <p class="login-sub">填写账号资料，账号身份由系统服务端统一分配。</p>
          <p v-if="initError" class="login-error" role="alert">{{ initError }}</p>
          <form @submit.prevent="submitProfile">
            <label class="login-field"><span>账号</span><input v-model="form.userCode" type="text" autocomplete="off" placeholder="用于登录的账号" maxlength="50" /></label>
            <label class="login-field"><span>姓名</span><input v-model="form.userName" type="text" autocomplete="off" placeholder="真实姓名" maxlength="100" /></label>
            <label class="login-field"><span>岗位</span>
              <select v-model="form.roleId" class="register-role-select">
                <option :value="null" disabled>请选择岗位</option>
                <option v-for="r in roleOptions" :key="r.roleId" :value="r.roleId">{{ r.roleName }}</option>
              </select>
            </label>
            <label class="login-field"><span>密码</span><input v-model="form.password" type="password" autocomplete="new-password" placeholder="至少 6 位" /></label>
            <label class="login-field"><span>手机（选填）</span><input v-model="form.phone" type="tel" autocomplete="off" placeholder="手机号" /></label>
            <label class="login-field"><span>邮箱（选填）</span><input v-model="form.email" type="email" autocomplete="off" placeholder="邮箱" /></label>
            <button class="login-submit" type="submit" :disabled="submitting">{{ submitting ? '正在创建账号…' : '下一步' }}</button>
          </form>
        </template>

        <template v-else-if="step === 2">
          <p class="login-sub">可选：录入人脸，开通后即可用人脸登录。也可暂不开通，之后到个人中心补录。</p>
          <p v-if="faceError" class="login-error" role="alert">{{ faceError }}</p>
          <div class="register-face">
            <label class="register-consent"><input v-model="consent" type="checkbox" /><span>我同意采集本人的人脸图像并提取特征，特征模板仅用于本平台登录，原始画面在处理后丢弃。</span></label>
            <FaceCamera
              :disabled="!consent"
              :verify="saveFace"
              start-label="开启摄像头并录入"
              verify-label="采集并保存"
              @state="onFaceState"
            />
          </div>
          <div class="register-face-actions">
            <button type="button" class="register-skip" :disabled="facePhase !== 'idle'" @click="skipFace">暂不开通人脸登录</button>
            <button type="button" class="register-back" @click="backToProfile">上一步</button>
          </div>
        </template>

        <template v-else>
          <div class="register-done">
            <div class="register-done-mark">✓</div>
            <h3>账号已开通</h3>
            <p v-if="result?.faceEnrolled">人脸已登记，现在即可使用账号或人脸登录。</p>
            <p v-else>暂未登记人脸，之后可到个人中心补录。</p>
            <p class="register-done-account">账号：{{ form.userCode }}</p>
            <button class="login-submit" type="button" @click="goLogin">去登录</button>
          </div>
        </template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.register-role-select {
  width: 100%;
  height: 46px;
  border: 1px solid #dfe6e1;
  border-radius: 10px;
  padding: 0 14px;
  font-size: 15px;
  color: #3a4742;
  background: rgba(255, 255, 255, 0.85);
  outline: 0;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.register-role-select:focus {
  border-color: #7d9c8b;
  box-shadow: 0 0 0 3px rgba(136, 173, 152, 0.22);
}

.brand-mark-wrap {
  display: flex;
  align-items: center;
  gap: 12px;
}

.register-brand-name {
  font-size: 18px;
  color: #111;
  font-weight: 700;
}

.register-card {
  width: min(460px, 100%);
}

.register-steps {
  display: flex;
  gap: 0;
  margin: 18px 0 22px;
  padding: 0;
  list-style: none;
}

.register-steps li {
  position: relative;
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 7px;
  color: #98a39d;
  font-size: 12px;
}

.register-steps li::after {
  content: '';
  position: absolute;
  top: 13px;
  left: 50%;
  width: 100%;
  height: 2px;
  background: #e3ebe6;
  z-index: 0;
}

.register-steps li:last-child::after {
  display: none;
}

.register-steps li span {
  position: relative;
  z-index: 1;
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: #eef3f0;
  color: #7a8881;
  font-size: 13px;
  font-weight: 600;
}

.register-steps li.active span,
.register-steps li.done span {
  background: #587766;
  color: #fff;
}

.register-steps li.active {
  color: #284a38;
  font-weight: 600;
}

.register-steps li.done {
  color: #587766;
}

.register-consent {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 14px;
  color: #66756d;
  font-size: 12px;
  line-height: 1.7;
}

.register-consent input {
  flex: 0 0 14px;
  width: 14px;
  height: 14px;
  margin: 3px 0 0;
  accent-color: #587766;
}

.register-face {
  margin-bottom: 14px;
}

.register-face-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 6px;
}

.register-skip {
  flex: 1;
  height: 42px;
  border: 1px solid #dfe6e1;
  border-radius: 10px;
  background: #fff;
  color: #56655f;
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}

.register-skip:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.register-back {
  height: 42px;
  padding: 0 16px;
  border: none;
  background: transparent;
  color: #87938d;
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}

.register-done {
  text-align: center;
  padding: 8px 0 4px;
}

.register-done-mark {
  display: grid;
  place-items: center;
  width: 56px;
  height: 56px;
  margin: 0 auto 16px;
  border-radius: 50%;
  background: #e3f1e8;
  color: #2f9e66;
  font-size: 26px;
  font-weight: 700;
}

.register-done h3 {
  margin: 0 0 10px;
  font-size: 20px;
  color: #2c3b34;
}

.register-done p {
  margin: 0 0 6px;
  color: #68776f;
  font-size: 14px;
  line-height: 1.7;
}

.register-done-account {
  color: #9aa39e !important;
  font-size: 13px !important;
}

.register-done .login-submit {
  margin-top: 20px;
}
</style>
