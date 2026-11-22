<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, ArrowRight, Check, EditPen, Lock, Message, OfficeBuilding, User } from '@element-plus/icons-vue'
import { apiGet, apiPut } from '../api'
import { useSession } from '../composables/useSession'
import AccountFaceSettings from '../components/AccountFaceSettings.vue'
import './account-profile.css'

const route = useRoute()
const router = useRouter()
const { currentUser, activeRole, updateCurrentUser } = useSession()
const activeSection = computed(() => route.query.tab === 'face' ? 'face' : 'profile')
const name = computed(() => currentUser.value?.userName || activeRole.value.label)
const roleLabel = computed(() => currentUser.value?.roleNames?.join('、') || activeRole.value.label)
const form = reactive({ userName: '', phone: '', email: '' })
const original = ref(null)
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const feedback = ref('')
const dirty = computed(() => original.value && Object.keys(form).some(key => form[key] !== original.value[key]))
let disposed = false

function setForm(user) {
  for (const key of Object.keys(form)) form[key] = user[key] || ''
  original.value = { ...form }
}

function selectSection(section) {
  router.replace({ name: 'account-profile', query: section === 'face' ? { tab: 'face' } : {} })
}

function dateLabel(value) {
  if (!value) return '暂无记录'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '暂无记录' : date.toLocaleString('zh-CN', { hour12: false })
}

async function loadProfile() {
  loading.value = true
  error.value = ''
  try {
    const user = await apiGet('/user/profile')
    if (disposed) return
    updateCurrentUser(user)
    setForm(user)
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '个人资料加载失败，请重试。'
  } finally {
    if (!disposed) loading.value = false
  }
}

async function saveProfile() {
  if (!original.value || saving.value || !dirty.value) return
  error.value = ''
  feedback.value = ''
  const payload = Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value.trim()]))
  if (!payload.userName) { error.value = '请输入姓名。'; return }
  if (payload.phone && !/^[+()0-9 \-]{3,32}$/.test(payload.phone)) { error.value = '请输入有效的联系电话。'; return }
  saving.value = true
  try {
    const user = await apiPut('/user/profile', payload)
    if (disposed) return
    updateCurrentUser(user)
    setForm(user)
    feedback.value = '个人资料已保存。'
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '保存失败，请重试。'
  } finally {
    if (!disposed) saving.value = false
  }
}

onMounted(loadProfile)
onBeforeUnmount(() => { disposed = true })
</script>

<template>
  <section class="account-center">
    <header class="account-page-heading">
      <div><div class="account-eyebrow">MY ACCOUNT</div><h1>个人中心</h1><p>管理个人资料与登录方式，让每一次工作更安心。</p></div>
      <RouterLink class="account-back" to="/workbench"><ArrowLeft aria-hidden="true" />返回工作台</RouterLink>
    </header>

    <div class="account-center-grid">
      <aside class="account-summary">
        <div class="account-person">
          <div class="account-person-avatar">{{ name.slice(0, 1) }}<span><Check aria-hidden="true" /></span></div>
          <h2>{{ name }}</h2><span class="account-role-tag">{{ roleLabel }}</span>
          <p class="account-code">{{ currentUser?.userCode || '当前账号' }}</p>
        </div>
        <nav class="account-section-nav" aria-label="个人中心设置">
          <button type="button" :class="{ active: activeSection === 'profile' }" :aria-current="activeSection === 'profile' ? 'page' : undefined" @click="selectSection('profile')"><User aria-hidden="true" /><span>个人资料</span><ArrowRight aria-hidden="true" /></button>
          <button type="button" :class="{ active: activeSection === 'face' }" :aria-current="activeSection === 'face' ? 'page' : undefined" @click="selectSection('face')"><Lock aria-hidden="true" /><span>人脸与登录</span><ArrowRight aria-hidden="true" /></button>
        </nav>
        <div class="account-summary-note"><Lock aria-hidden="true" /><p>你的资料仅用于平台内的账号管理与工作协作。</p></div>
      </aside>

      <div class="account-settings-content">
        <template v-if="activeSection === 'profile'">
          <section class="account-panel">
            <header class="account-panel-heading"><span class="account-panel-icon"><EditPen aria-hidden="true" /></span><div><h2>基本资料</h2><p>完善你的个人信息，方便同事联系与协作。</p></div><span class="account-private-label">仅本人可编辑</span></header>
            <p v-if="error" class="account-feedback account-feedback--error" role="alert">{{ error }} <button v-if="!original" type="button" @click="loadProfile">重新加载</button></p>
            <p v-if="feedback" class="account-feedback account-feedback--success" role="status"><Check aria-hidden="true" />{{ feedback }}</p>
            <p v-if="loading" class="account-loading" role="status">正在加载个人资料…</p>
            <form v-else class="account-profile-form" @submit.prevent="saveProfile">
              <fieldset :disabled="!original || saving">
                <div class="account-form-grid">
                  <label class="account-field"><span>姓名 <em>*</em></span><input v-model="form.userName" name="userName" autocomplete="name" maxlength="128" required placeholder="请输入姓名" /><small>将显示在顶部栏和工作协作中</small></label>
                  <label class="account-field"><span>登录账号 <span class="field-readonly">不可修改</span></span><input :value="currentUser?.userCode || ''" readonly aria-readonly="true" /><small>账号由系统管理员分配</small></label>
                  <label class="account-field"><span>联系电话</span><input v-model="form.phone" name="phone" type="tel" autocomplete="tel" maxlength="32" placeholder="请输入联系电话（选填）" /></label>
                  <label class="account-field"><span>邮箱地址</span><input v-model="form.email" name="email" type="email" autocomplete="email" maxlength="128" placeholder="请输入邮箱地址（选填）" /></label>
                  <label class="account-field"><span>所属部门 <span class="field-readonly">不可修改</span></span><input :value="currentUser?.deptName || '暂未分配'" readonly aria-readonly="true" /></label>
                  <label class="account-field"><span>当前角色 <span class="field-readonly">不可修改</span></span><input :value="roleLabel" readonly aria-readonly="true" /></label>
                </div>
                <footer class="account-form-footer"><span>{{ dirty ? '有尚未保存的修改' : '保存后将同步更新你的账号资料' }}</span><div><button class="account-button account-button--plain" type="button" :disabled="!dirty" @click="setForm(original); feedback = ''; error = ''">重置</button><button class="account-button account-button--primary" type="submit" :disabled="!dirty"><Check aria-hidden="true" />{{ saving ? '正在保存…' : '保存修改' }}</button></div></footer>
              </fieldset>
            </form>
          </section>
          <section class="account-panel account-info-panel">
            <header class="account-panel-heading"><span class="account-panel-icon"><OfficeBuilding aria-hidden="true" /></span><div><h2>账号信息</h2><p>由平台统一管理的账号状态与使用记录。</p></div></header>
            <dl class="account-info-grid"><div><dt>账号状态</dt><dd><span class="account-enabled-dot"></span>{{ currentUser?.userStatus === 'ENABLED' ? '正常使用中' : '待确认' }}</dd></div><div><dt>最近登录</dt><dd>{{ dateLabel(currentUser?.lastLoginAt) }}</dd></div><div><dt>创建时间</dt><dd>{{ dateLabel(currentUser?.createdAt) }}</dd></div></dl>
          </section>
          <button class="account-security-shortcut" type="button" @click="selectSection('face')"><span class="account-panel-icon"><Lock aria-hidden="true" /></span><span><strong>让登录更便捷</strong><small>前往人脸设置，管理你的人脸登录方式</small></span><ArrowRight aria-hidden="true" /></button>
        </template>
        <AccountFaceSettings v-else />
        <p class="account-support-note"><Message aria-hidden="true" />需要更改登录账号、部门或角色？请联系系统管理员。</p>
      </div>
    </div>
  </section>
</template>
