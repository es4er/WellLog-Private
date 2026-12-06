<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiPost, isFaceAuthEnabled } from '../api'
import FaceCamera from '../components/FaceCamera.vue'
import { demoAccounts, sharedDemoAccount } from '../data/accounts'
import { useSession } from '../composables/useSession'
import { usePmc } from '../composables/usePmc'

const router = useRouter()
const { loginForm, loginError, login, loginWithFace, fillDemo } = useSession()
const { loadPmcData } = usePmc()

const faceEnabled = ref(false)
const loginMethod = ref('password')
const facePhase = ref('idle')
const passwordPending = ref(false)
let challengeUserCode = ''

onMounted(async () => { faceEnabled.value = await isFaceAuthEnabled() })

function changeMethod(method) {
  if (loginMethod.value === method) return
  loginForm.password = ''
  loginError.value = ''
  loginMethod.value = method
}

async function enterWorkbench(roleId) {
  if (!roleId) return
  if (roleId === 'pmc') loadPmcData()
  await router.push('/workbench')
}

async function submitLogin() {
  if (passwordPending.value) return
  passwordPending.value = true
  try {
    await enterWorkbench(await login())
  } finally {
    passwordPending.value = false
  }
}

function requestFaceChallenge() {
  challengeUserCode = loginForm.username.trim()
  return apiPost('/user/face/login/challenge', { userCode: challengeUserCode })
}

async function submitFaceLogin(capture) {
  await enterWorkbench(await loginWithFace(challengeUserCode, capture))
}
</script>

<template>
  <div class="login-shell">
    <section class="login-hero">
      <div class="brand login-brand">
        <span class="brand-mark">W</span>
        <strong>WellLog WMS</strong>
      </div>
      <h1>测井装备智能仓储<br />协同调度平台</h1>
      <ul class="login-points">
        <li>按岗位授权，只看你该看的业务</li>
        <li>AI 专家团队协同调度，秒级响应</li>
        <li>收货、质检、库存、出库全链路可追溯</li>
      </ul>
    </section>

    <section class="login-panel">
      <div class="login-card" :class="{ 'login-card--face': loginMethod === 'face' }">
        <h2>登录工作台</h2>
        <div v-if="faceEnabled" class="login-methods" role="group" aria-label="登录方式">
          <button
            type="button"
            :aria-pressed="loginMethod === 'password'"
            :disabled="facePhase === 'verifying'"
            @click="changeMethod('password')"
          >密码登录</button>
          <button
            type="button"
            :aria-pressed="loginMethod === 'face'"
            :disabled="passwordPending"
            @click="changeMethod('face')"
          >人脸登录</button>
        </div>

        <form v-if="loginMethod === 'password'" @submit.prevent="submitLogin">
          <p class="login-sub">输入岗位账号与密码进入工作台</p>
          <label class="login-field">
            <span>账号</span>
            <input v-model="loginForm.username" type="text" autocomplete="username" placeholder="请输入账号" />
          </label>
          <label class="login-field">
            <span>密码</span>
            <input v-model="loginForm.password" type="password" autocomplete="current-password" placeholder="请输入密码" />
          </label>

          <p v-if="loginError" class="login-error" role="alert">{{ loginError }}</p>
          <button class="login-submit" type="submit" :disabled="passwordPending">{{ passwordPending ? '登录中…' : '登录' }}</button>

          <p class="login-register">还没有账号？<a href="/register" @click.prevent="router.push('/register')">注册账号</a></p>

          <div class="login-demo">
            <span>共享开发环境演示账号（点击自动填充）</span>
            <div class="demo-grid demo-grid--shared">
              <button type="button" @click="fillDemo(sharedDemoAccount.username, sharedDemoAccount.password)">
                <strong>{{ sharedDemoAccount.label }}</strong>
                <small>{{ sharedDemoAccount.username }} / {{ sharedDemoAccount.password }}</small>
              </button>
            </div>
            <details class="demo-role-presets">
              <summary>其他岗位预设（需在数据库中配置）</summary>
              <div class="demo-grid">
                <button
                  v-for="account in demoAccounts"
                  :key="account[0]"
                  type="button"
                  @click="fillDemo(account[0], account[1])"
                >
                  <strong>{{ account[2] }}</strong>
                  <small>{{ account[0] }} / {{ account[1] }}</small>
                </button>
              </div>
            </details>
          </div>
        </form>

        <div v-else>
          <p class="login-sub">输入已录入人脸的账号，按提示完成眨眼、张嘴验证即可登录。</p>
          <label class="login-field">
            <span>账号</span>
            <input
              v-model="loginForm.username"
              type="text"
              autocomplete="username"
              placeholder="请输入已录入人脸的账号"
              maxlength="100"
              :disabled="facePhase !== 'idle'"
            />
          </label>
          <FaceCamera
            :disabled="!loginForm.username.trim()"
            :request-challenge="requestFaceChallenge"
            :verify="submitFaceLogin"
            scanning
            verify-label="开始验证并登录"
            @state="facePhase = $event"
          />
          <p class="face-login-hint">首次使用请先用密码登录，点击右上角头像，在个人中心录入人脸。</p>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.login-register {
  margin: 14px 0 0;
  text-align: center;
  color: #87938d;
  font-size: 13px;
}

.login-register a {
  color: #4b6a59;
  font-weight: 600;
  text-decoration: none;
}

.login-register a:hover {
  text-decoration: underline;
}

.demo-grid--shared {
  grid-template-columns: 1fr;
}

.demo-role-presets {
  margin-top: 14px;
  color: #52635a;
  font-size: 13px;
}

.demo-role-presets summary {
  cursor: pointer;
}

.login-card--face {
  width: min(460px, 100%);
}

.login-methods {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px;
  margin: 16px 0 12px;
  border: 1px solid #e5ede7;
  border-radius: 11px;
  padding: 4px;
  background: #eff5f1;
}

.login-methods button {
  min-height: 38px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: #56685e;
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}

.login-methods button[aria-pressed='true'] {
  border-color: #d8e5dc;
  background: white;
  color: #284a38;
  font-weight: 600;
  box-shadow: 0 1px 2px rgb(39 76 56 / 8%);
}

.login-methods button:disabled,
.login-submit:disabled {
  opacity: 0.65;
  cursor: wait;
}

.login-card--face .login-sub {
  margin-bottom: 16px;
  color: #53685c;
}

.face-login-hint {
  margin: 13px 0 0;
  color: #596e63;
  font-size: 12px;
  line-height: 1.6;
}
</style>
