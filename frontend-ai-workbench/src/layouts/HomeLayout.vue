<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, ArrowRight, Fold, Expand, SwitchButton, User, Lock } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useSession } from '../composables/useSession'
import { apiGet, apiPost } from '../api'
import { useWorkspaceTabs } from '../composables/useWorkspaceTabs'
import { menuToPath, pathToMenu, isUnionRoute, resolveAdminDemoContext, demoNavigateTarget } from '../router/menuRoutes'
import { qualityNavGroups, qualityTopItems, qualityGuideLinks } from '../data/qualityNav'
import { pmcNavGroups, pmcTopItems, pmcGuideLinks } from '../data/pmcNav'
import { warehouseNavGroups, warehouseTopItems, warehouseGuideLinks } from '../data/warehouseNav'
import { workerNavGroups, workerTopItems, workerGuideLinks } from '../data/workerNav'
import { adminNavGroups, adminTopItems, adminGuideLinks } from '../data/adminNav'
import { inventoryNavGroups, inventoryTopItems, inventoryGuideLinks } from '../data/inventoryNav'
import { adminDemoRoleGroups, adminDemoSectionTitle } from '../data/adminDemoNav'
import { roles } from '../data/roles'

const route = useRoute()
const router = useRouter()
const { activeRole, currentUser, logout, logoutPending, logoutError } = useSession()
const accountName = computed(() => currentUser.value?.userName || activeRole.value.label)
const accountInitial = computed(() => accountName.value.slice(0, 1))
const pageTitle = computed(() => route.meta.title || currentMenu.value || '工作台')
const mobileSidebarOpen = ref(false)
const { showTabs, openTabs, activePath, activateTab, closeTab } = useWorkspaceTabs(activeRole)

const isUnionPage = computed(() => isUnionRoute(route.path))
const isWarehouseReceivingPage = computed(() => route.path === '/warehouse-receiving')
const isQualityRole = computed(() => activeRole.value.id === 'quality')
const isPmcRole = computed(() => activeRole.value.id === 'pmc')
const isWarehouseRole = computed(() => activeRole.value.id === 'warehouse')
const isWorkerRole = computed(() => activeRole.value.id === 'worker')
const isAdminRole = computed(() => activeRole.value.id === 'admin')
const isInventoryRole = computed(() => activeRole.value.id === 'inventory')
/** PMC / 仓管 / 库存 / 生产工人 / 系统管理员复用质检侧栏视觉（折叠、图标分组），不改动质检分支本身 */
const useStyledSidebar = computed(
  () =>
    isQualityRole.value ||
    isPmcRole.value ||
    isWarehouseRole.value ||
    isInventoryRole.value ||
    isWorkerRole.value ||
    isAdminRole.value
)
const currentMenu = computed(() => pathToMenu(route.path, activeRole.value.id))
const adminDemoContext = computed(() => {
  if (!isAdminRole.value) return null
  return resolveAdminDemoContext(route.path, route.query.demoRole)
})
const adminDemoRoleLabel = computed(() => {
  if (!adminDemoContext.value) return ''
  return roles.find((role) => role.id === adminDemoContext.value.roleId)?.label || ''
})
const sidebarCollapsed = ref(false)
/** 双层伸缩栏：一级 / 二级默认全部收起 */
const adminMgmtExpanded = ref(false)
const demoCenterExpanded = ref(false)
const expandedAdminGroup = ref(null)
const expandedDemoRole = ref(null)
/** 质检 / PMC / 仓管 / 库存 / 工人：分组手风琴，同时只展开一个 */
const expandedNavGroup = ref(null)

const activeNavConfig = computed(() => {
  if (isQualityRole.value) {
    return { topItems: qualityTopItems, groups: qualityNavGroups, guideLinks: qualityGuideLinks }
  }
  return roleGroupedNav.value
})

const collapsedNavItems = computed(() => {
  if (!activeNavConfig.value) return []
  return activeNavConfig.value.groups.flatMap((group) => group.items)
})

const roleGroupedNav = computed(() => {
  if (isAdminRole.value) return null
  if (isPmcRole.value) {
    return { topItems: pmcTopItems, groups: pmcNavGroups, guideLinks: pmcGuideLinks }
  }
  if (isWarehouseRole.value) {
    return { topItems: warehouseTopItems, groups: warehouseNavGroups, guideLinks: warehouseGuideLinks }
  }
  if (isInventoryRole.value) {
    return { topItems: inventoryTopItems, groups: inventoryNavGroups, guideLinks: inventoryGuideLinks }
  }
  if (isWorkerRole.value) {
    return { topItems: workerTopItems, groups: workerNavGroups, guideLinks: workerGuideLinks }
  }
  return null
})

function openMenu(item) {
  router.push(menuToPath(item, activeRole.value.id))
}

function openAdminMenu(item) {
  router.push(menuToPath(item.key ?? item, 'admin'))
}

function openDemoMenu(item, roleId) {
  const menu = item.key ?? item
  router.push(demoNavigateTarget(menu, roleId))
}

function isAdminMenuActive(item) {
  const key = item.key ?? item
  if (key === '工作台') {
    return route.path === '/workbench' && !adminDemoContext.value
  }
  return !adminDemoContext.value && currentMenu.value === key
}

function isDemoMenuActive(item, roleId) {
  return (
    adminDemoContext.value?.roleId === roleId &&
    adminDemoContext.value?.menuKey === (item.key ?? item)
  )
}

function openGuide(link) {
  if (link.menu) {
    router.push({ path: menuToPath(link.menu, activeRole.value.id), hash: '#qa-flow' })
  }
}

function toggleSidebar() {
  if (window.matchMedia('(max-width: 760px)').matches) {
    mobileSidebarOpen.value = !mobileSidebarOpen.value
    if (mobileSidebarOpen.value) sidebarCollapsed.value = false
    return
  }
  sidebarCollapsed.value = !sidebarCollapsed.value
}

function accountCommand(command) {
  if (command === 'logout') logout()
  else router.push({ name: 'account-profile', query: command === 'face' ? { tab: 'face' } : {} })
}

// 仓库共享终端模式：空闲倒计时锁屏 + 密码重新验证 + 切换操作员
const IDLE_TIMEOUT_MS = 5 * 60 * 1000
const locked = ref(false)
const unlockPassword = ref('')
const unlockError = ref('')
const unlockPending = ref(false)
let idleTimer

function lockScreen() {
  locked.value = true
  unlockPassword.value = ''
  unlockError.value = ''
}

function resetIdleTimer() {
  clearTimeout(idleTimer)
  idleTimer = setTimeout(lockScreen, IDLE_TIMEOUT_MS)
}

function trackActivity() {
  if (locked.value) return
  resetIdleTimer()
}

async function unlock() {
  if (!unlockPassword.value || unlockPending.value) return
  unlockPending.value = true
  unlockError.value = ''
  try {
    await apiPost('/user/verify-password', { password: unlockPassword.value })
    locked.value = false
    unlockPassword.value = ''
    resetIdleTimer()
  } catch (cause) {
    unlockError.value = cause?.message || '密码错误，请重试'
  } finally {
    unlockPending.value = false
  }
}

function switchOperator() {
  unlockPassword.value = ''
  logout()
}

async function checkReEnroll() {
  try {
    const data = await apiGet('/user/face/reenroll')
    if (data?.required) {
      ElMessage.warning(`管理员要求你重新录入人脸：${data.reason || '请前往个人中心处理'}`)
    }
  } catch {
    // 未启用人脸服务或无要求时静默
  }
}

onMounted(() => {
  const events = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'click']
  events.forEach((event) => window.addEventListener(event, trackActivity, { passive: true }))
  resetIdleTimer()
  checkReEnroll()
})

onBeforeUnmount(() => {
  clearTimeout(idleTimer)
  const events = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'click']
  events.forEach((event) => window.removeEventListener(event, trackActivity))
})

watch(() => route.fullPath, () => { mobileSidebarOpen.value = false })

function toggleNavGroup(title) {
  expandedNavGroup.value = expandedNavGroup.value === title ? null : title
}

function isNavGroupExpanded(title) {
  return expandedNavGroup.value === title
}

function isNavGroupActive(group) {
  return group.items.some((item) => currentMenu.value === item.key)
}

function toggleAdminMgmt() {
  const next = !adminMgmtExpanded.value
  adminMgmtExpanded.value = next
  if (next) demoCenterExpanded.value = false
}

function toggleDemoCenter() {
  const next = !demoCenterExpanded.value
  demoCenterExpanded.value = next
  if (next) adminMgmtExpanded.value = false
}

function toggleAdminGroup(title) {
  expandedAdminGroup.value = expandedAdminGroup.value === title ? null : title
}

function toggleDemoRole(roleId) {
  expandedDemoRole.value = expandedDemoRole.value === roleId ? null : roleId
}

function isAdminGroupExpanded(title) {
  return expandedAdminGroup.value === title
}

function isDemoRoleExpanded(roleId) {
  return expandedDemoRole.value === roleId
}

function isDemoRoleActive(roleId) {
  return adminDemoContext.value?.roleId === roleId
}

watch(
  [currentMenu, activeRole],
  () => {
    if (isAdminRole.value) return
    const groups = activeNavConfig.value?.groups
    if (!groups) return
    const menu = currentMenu.value
    if (!menu) return
    for (const group of groups) {
      if (group.items.some((item) => item.key === menu)) {
        expandedNavGroup.value = group.title
        break
      }
    }
  },
  { immediate: true }
)

watch(
  adminDemoContext,
  (ctx) => {
    if (!ctx) return
    expandedDemoRole.value = ctx.roleId
    demoCenterExpanded.value = true
    adminMgmtExpanded.value = false
  },
  { immediate: true }
)

watch(
  [currentMenu, isAdminRole, adminDemoContext],
  () => {
    if (!isAdminRole.value || adminDemoContext.value) return
    const menu = currentMenu.value
    if (!menu) return
    for (const group of adminNavGroups) {
      if (group.items.some((item) => item.key === menu)) {
        expandedAdminGroup.value = group.title
        adminMgmtExpanded.value = true
        demoCenterExpanded.value = false
        break
      }
    }
  },
  { immediate: true }
)
</script>

<template>
  <div :class="['home-shell', { 'sidebar-collapsed': sidebarCollapsed && useStyledSidebar, 'mobile-sidebar-open': mobileSidebarOpen }]">
    <header class="app-topbar">
      <RouterLink class="topbar-brand" to="/workbench" aria-label="WellLog WMS 工作台">
        <span class="brand-mark">W</span>
        <span class="topbar-brand-copy"><strong>WellLog <em>WMS</em></strong><small>智能仓储管理平台</small></span>
      </RouterLink>
      <div class="topbar-location">
        <button type="button" class="topbar-icon-button sidebar-toggle" aria-label="切换导航菜单" aria-controls="workspace-navigation" @click="toggleSidebar">
          <Expand v-if="sidebarCollapsed" aria-hidden="true" /><Fold v-else aria-hidden="true" />
        </button>
        <span class="topbar-workspace">工作空间</span><ArrowRight class="breadcrumb-arrow" aria-hidden="true" />
        <span class="topbar-page-title">{{ pageTitle }}</span>
        <span v-if="adminDemoContext" class="topbar-demo">演示 · {{ adminDemoRoleLabel }}</span>
      </div>
      <div class="topbar-account">
        <span class="topbar-operator-tag">当前操作员</span>
        <RouterLink class="topbar-profile" :to="{ name: 'account-profile' }" aria-label="打开个人资料">
          <span class="account-avatar">{{ accountInitial }}</span>
          <span class="topbar-user-copy"><strong>{{ accountName }}</strong><small>{{ activeRole.label }}</small></span>
        </RouterLink>
        <el-dropdown trigger="click" placement="bottom-end" @command="accountCommand">
          <button type="button" class="topbar-icon-button account-menu-trigger" aria-label="账号菜单"><ArrowDown aria-hidden="true" /></button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="profile" :icon="User">个人资料</el-dropdown-item>
              <el-dropdown-item command="face" :icon="Lock">人脸设置</el-dropdown-item>
              <el-dropdown-item command="logout" :icon="SwitchButton" divided :disabled="logoutPending">{{ logoutPending ? '正在退出…' : '退出登录' }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
      <div v-if="logoutError" class="topbar-logout-error" role="alert">退出未完成：{{ logoutError }}<button type="button" :disabled="logoutPending" @click="logout">重试</button></div>
    </header>
    <button v-if="mobileSidebarOpen" class="sidebar-backdrop" type="button" aria-label="关闭导航菜单" @click="mobileSidebarOpen = false"></button>
    <aside id="workspace-navigation" :class="['home-sidebar', { 'quality-sidebar': useStyledSidebar }]">


      <!-- 质检 / PMC / 仓管 / 库存 / 生产工人：分组手风琴侧栏 -->
      <nav v-if="activeNavConfig" class="home-nav quality-nav role-nav-accordion">
        <div v-if="activeNavConfig.topItems.length" class="quality-nav-top">
          <button
            v-for="item in activeNavConfig.topItems"
            :key="item.key"
            type="button"
            :class="{ active: currentMenu === item.key }"
            :title="item.label"
            @click="openMenu(item.key)"
          >
            <i class="qn-icon" :data-icon="item.icon" aria-hidden="true"></i>
            <span v-show="!sidebarCollapsed">{{ item.label }}</span>
          </button>
        </div>

        <template v-if="!sidebarCollapsed">
          <div
            v-for="group in activeNavConfig.groups"
            :key="group.title"
            class="admin-accordion-section role-nav-group"
          >
            <button
              type="button"
              class="admin-accordion-header"
              :class="{ expanded: isNavGroupExpanded(group.title), active: isNavGroupActive(group) }"
              :aria-expanded="isNavGroupExpanded(group.title)"
              @click="toggleNavGroup(group.title)"
            >
              <span>{{ group.title }}</span>
              <i
                class="qn-icon accordion-chevron"
                :data-icon="isNavGroupExpanded(group.title) ? 'collapse' : 'expand'"
                aria-hidden="true"
              ></i>
            </button>
            <div v-show="isNavGroupExpanded(group.title)" class="role-nav-group-body">
              <button
                v-for="item in group.items"
                :key="item.key"
                type="button"
                :class="{ active: currentMenu === item.key }"
                :title="item.label"
                @click="openMenu(item.key)"
              >
                <i class="qn-icon" :data-icon="item.icon" aria-hidden="true"></i>
                <span>{{ item.label }}</span>
              </button>
            </div>
          </div>
        </template>

        <template v-else>
          <button
            v-for="item in collapsedNavItems"
            :key="item.key"
            type="button"
            :class="{ active: currentMenu === item.key }"
            :title="item.label"
            @click="openMenu(item.key)"
          >
            <i class="qn-icon" :data-icon="item.icon" aria-hidden="true"></i>
          </button>
        </template>

        <div v-show="!sidebarCollapsed" class="quality-guide-card">
          <p class="quality-guide-label">操作指引</p>
          <button
            v-for="link in activeNavConfig.guideLinks"
            :key="link.key"
            type="button"
            class="quality-guide-link"
            @click="openGuide(link)"
          >
            <span>{{ link.label }}</span>
            <em>›</em>
          </button>
        </div>

        <button type="button" class="quality-collapse-btn" @click="toggleSidebar">
          <i class="qn-icon" :data-icon="sidebarCollapsed ? 'expand' : 'collapse'" aria-hidden="true"></i>
          <span v-show="!sidebarCollapsed">收起菜单</span>
        </button>
      </nav>

      <!-- 系统管理员：系统管理 + 全角色演示中心 -->
      <nav v-else-if="isAdminRole" class="home-nav quality-nav admin-nav">
        <div class="quality-nav-top">
          <button
            v-for="item in adminTopItems"
            :key="item.key"
            type="button"
            :class="{ active: isAdminMenuActive(item) }"
            :title="item.label"
            @click="openAdminMenu(item)"
          >
            <i class="qn-icon" :data-icon="item.icon" aria-hidden="true"></i>
            <span v-show="!sidebarCollapsed">{{ item.label }}</span>
          </button>
        </div>

        <div class="admin-accordion-section">
          <button
            v-show="!sidebarCollapsed"
            type="button"
            class="admin-accordion-header"
            :class="{ expanded: adminMgmtExpanded }"
            :aria-expanded="adminMgmtExpanded"
            @click="toggleAdminMgmt"
          >
            <span>系统管理</span>
            <i class="qn-icon accordion-chevron" :data-icon="adminMgmtExpanded ? 'collapse' : 'expand'" aria-hidden="true"></i>
          </button>

          <div v-show="adminMgmtExpanded && !sidebarCollapsed" class="admin-accordion-body">
            <div v-for="group in adminNavGroups" :key="group.title" class="admin-accordion-item">
              <button
                type="button"
                class="admin-accordion-subheader"
                :class="{ expanded: isAdminGroupExpanded(group.title) }"
                :aria-expanded="isAdminGroupExpanded(group.title)"
                @click="toggleAdminGroup(group.title)"
              >
                <span>{{ group.title }}</span>
                <i
                  class="qn-icon accordion-chevron"
                  :data-icon="isAdminGroupExpanded(group.title) ? 'collapse' : 'expand'"
                  aria-hidden="true"
                ></i>
              </button>
              <div v-show="isAdminGroupExpanded(group.title)" class="admin-accordion-subbody">
                <button
                  v-for="item in group.items"
                  :key="item.key"
                  type="button"
                  :class="{ active: isAdminMenuActive(item) }"
                  :title="item.label"
                  @click="openAdminMenu(item)"
                >
                  <i class="qn-icon" :data-icon="item.icon" aria-hidden="true"></i>
                  <span>{{ item.label }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <div class="admin-demo-divider" aria-hidden="true"></div>

        <div class="admin-accordion-section admin-demo-section">
          <button
            v-show="!sidebarCollapsed"
            type="button"
            class="admin-accordion-header admin-demo-heading"
            :class="{ expanded: demoCenterExpanded }"
            :aria-expanded="demoCenterExpanded"
            @click="toggleDemoCenter"
          >
            <span>{{ adminDemoSectionTitle }}</span>
            <i class="qn-icon accordion-chevron" :data-icon="demoCenterExpanded ? 'collapse' : 'expand'" aria-hidden="true"></i>
          </button>

          <div v-show="demoCenterExpanded && !sidebarCollapsed" class="admin-accordion-body">
            <div
              v-for="roleGroup in adminDemoRoleGroups"
              :key="roleGroup.roleId"
              class="admin-accordion-item admin-demo-role-group"
            >
              <button
                type="button"
                class="admin-accordion-subheader admin-demo-role-title"
                :class="{ expanded: isDemoRoleExpanded(roleGroup.roleId), active: isDemoRoleActive(roleGroup.roleId) }"
                :aria-expanded="isDemoRoleExpanded(roleGroup.roleId)"
                @click="toggleDemoRole(roleGroup.roleId)"
              >
                <span>{{ roleGroup.title }}</span>
                <i
                  class="qn-icon accordion-chevron"
                  :data-icon="isDemoRoleExpanded(roleGroup.roleId) ? 'collapse' : 'expand'"
                  aria-hidden="true"
                ></i>
              </button>
              <div v-show="isDemoRoleExpanded(roleGroup.roleId)" class="admin-accordion-subbody">
                <button
                  v-for="item in roleGroup.items"
                  :key="`${roleGroup.roleId}-${item.key}`"
                  type="button"
                  :class="{ active: isDemoMenuActive(item, roleGroup.roleId) }"
                  :title="`${roleGroup.title} · ${item.label}`"
                  @click="openDemoMenu(item, roleGroup.roleId)"
                >
                  <i class="qn-icon" :data-icon="item.icon" aria-hidden="true"></i>
                  <span>{{ item.label }}</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <div v-show="!sidebarCollapsed" class="quality-guide-card">
          <p class="quality-guide-label">操作指引</p>
          <button
            v-for="link in adminGuideLinks"
            :key="link.key"
            type="button"
            class="quality-guide-link"
            @click="openGuide(link)"
          >
            <span>{{ link.label }}</span>
            <em>›</em>
          </button>
        </div>

        <button type="button" class="quality-collapse-btn" @click="toggleSidebar">
          <i class="qn-icon" :data-icon="sidebarCollapsed ? 'expand' : 'collapse'" aria-hidden="true"></i>
          <span v-show="!sidebarCollapsed">收起菜单</span>
        </button>
      </nav>

      <!-- 其他角色：原扁平侧栏 -->
      <nav v-else class="home-nav">
        <button
          v-for="item in activeRole.visible"
          :key="item"
          :class="{ active: currentMenu === item }"
          type="button"
          @click="openMenu(item)"
        >{{ item }}</button>
      </nav>

    </aside>

    <main
      :class="[
        'home-main',
        {
          'home-main-union': isUnionPage,
          'home-main-tabs': showTabs,
          'home-main-receiving': isWarehouseReceivingPage
        }
      ]"
    >
      <div v-if="showTabs" class="workspace-tabs" role="tablist" aria-label="已打开页面">
        <button
          v-for="tab in openTabs"
          :key="tab.path"
          type="button"
          role="tab"
          :class="['workspace-tab', { active: activePath === tab.path }]"
          :aria-selected="activePath === tab.path"
          :title="tab.label"
          @click="activateTab(tab)"
        >
          <span class="workspace-tab-label">{{ tab.label }}</span>
          <span
            v-if="tab.closable"
            class="workspace-tab-close"
            title="关闭"
            @click="closeTab(tab, $event)"
          >×</span>
        </button>
      </div>
      <div class="home-main-body">
        <RouterView v-slot="{ Component }">
          <KeepAlive include="WorkerProcessPage">
            <component :is="Component" />
          </KeepAlive>
        </RouterView>
      </div>
    </main>
  </div>

  <div v-if="locked" class="lock-screen" role="dialog" aria-modal="true">
    <div class="lock-screen-card">
      <span class="lock-screen-avatar">{{ accountInitial }}</span>
      <h2>已锁定</h2>
      <p class="lock-screen-operator">{{ accountName }} · {{ activeRole.label }}</p>
      <p class="lock-screen-hint">空闲超时已锁定，请输入密码重新验证身份，或退出登录。</p>
      <form @submit.prevent="unlock">
        <label class="lock-field"><span>账号密码</span><input v-model="unlockPassword" type="password" autocomplete="current-password" placeholder="输入密码解锁" /></label>
        <p v-if="unlockError" class="lock-error" role="alert">{{ unlockError }}</p>
        <button class="lock-unlock" type="submit" :disabled="!unlockPassword || unlockPending">{{ unlockPending ? '验证中…' : '解锁' }}</button>
      </form>
      <button class="lock-switch" type="button" :disabled="logoutPending" @click="switchOperator">{{ logoutPending ? '正在退出…' : '退出登录' }}</button>
    </div>
  </div>
</template>

<style scoped>
.home-shell {
  --sidebar-width: 246px;
  --topbar-height: 72px;
  grid-template-columns: var(--sidebar-width) minmax(0, 1fr);
  padding-top: var(--topbar-height);
}
.home-shell.sidebar-collapsed { --sidebar-width: 72px; }
.home-sidebar {
  position: sticky;
  top: var(--topbar-height);
  height: calc(100dvh - var(--topbar-height));
  min-height: 0;
  padding-top: 18px;
  overflow-y: auto;
  z-index: 30;
}
.home-main.home-main-tabs { min-height: calc(100dvh - var(--topbar-height)); }
.app-topbar {
  position: fixed;
  inset: 0 0 auto;
  z-index: 100;
  height: var(--topbar-height);
  display: flex;
  align-items: center;
  border-bottom: 1px solid #dfe7e1;
  background: #fff;
  box-shadow: 0 2px 12px rgb(32 59 44 / 3%);
}
.topbar-brand {
  flex: 0 0 var(--sidebar-width);
  height: 100%;
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 0 23px;
  color: #243e31;
  text-decoration: none;
  overflow: hidden;
}
.topbar-brand .brand-mark { flex: 0 0 38px; width: 38px; height: 38px; border-radius: 12px; background: #2f614a; color: #fff; font-size: 23px; }
.topbar-brand-copy { display: grid; gap: 4px; white-space: nowrap; }
.topbar-brand-copy strong { font-size: 19px; letter-spacing: -.5px; }
.topbar-brand-copy em { font-size: 12px; font-style: normal; font-weight: 500; color: #7a8f81; letter-spacing: 1px; }
.topbar-brand-copy small { font-size: 10px; color: #829187; letter-spacing: 2px; }
.sidebar-collapsed .topbar-brand { padding: 0 17px; }
.sidebar-collapsed .topbar-brand-copy { display: none; }
.topbar-location { display: flex; align-items: center; gap: 12px; flex: 1; min-width: 0; padding: 0 20px; font-size: 13px; }
.topbar-workspace { color: #8b978f; white-space: nowrap; }
.breadcrumb-arrow { width: 12px; color: #b0bbb3; flex-shrink: 0; }
.topbar-page-title { color: #344e3f; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.topbar-demo { color: #51739b; background: #f0f5fa; padding: 4px 8px; border-radius: 5px; font-size: 11px; white-space: nowrap; }
.topbar-account { display: flex; align-items: center; gap: 2px; padding: 0 26px 0 12px; }
.topbar-operator-tag { margin-right: 6px; padding: 3px 8px; border-radius: 999px; background: #eef4f0; color: #52705f; font-size: 10px; font-weight: 600; white-space: nowrap; }
.lock-screen { position: fixed; inset: 0; z-index: 999; display: grid; place-items: center; background: rgba(20, 32, 26, 0.55); backdrop-filter: blur(4px); }
.lock-screen-card { width: min(380px, calc(100vw - 40px)); padding: 34px 30px; border-radius: 18px; background: #fff; box-shadow: 0 30px 80px rgba(0, 0, 0, 0.25); text-align: center; }
.lock-screen-avatar { display: grid; place-items: center; width: 64px; height: 64px; margin: 0 auto 14px; border-radius: 50%; background: #e5ecdf; color: #466244; font-size: 26px; font-weight: 700; }
.lock-screen-card h2 { margin: 0 0 6px; font-size: 20px; color: #2c3b34; }
.lock-screen-operator { margin: 0 0 4px; color: #4a5d52; font-size: 14px; }
.lock-screen-hint { margin: 0 0 20px; color: #87938d; font-size: 12px; line-height: 1.7; }
.lock-field { display: block; text-align: left; margin-bottom: 14px; }
.lock-field span { display: block; margin-bottom: 7px; color: #56655f; font-size: 13px; }
.lock-field input { width: 100%; height: 44px; border: 1px solid #dfe6e1; border-radius: 9px; padding: 0 13px; font-size: 14px; color: #3a4742; outline: 0; box-sizing: border-box; }
.lock-field input:focus { border-color: #7d9c8b; box-shadow: 0 0 0 3px rgba(136, 173, 152, 0.22); }
.lock-error { margin: -6px 0 12px; color: #b4553f; font-size: 12px; text-align: left; }
.lock-unlock { width: 100%; height: 46px; border: 0; border-radius: 9px; background: #587766; color: #fff; font-size: 15px; cursor: pointer; }
.lock-unlock:disabled { opacity: 0.6; cursor: not-allowed; }
.lock-switch { margin-top: 14px; border: 0; background: transparent; color: #587766; font-size: 13px; cursor: pointer; text-decoration: underline; text-underline-offset: 3px; }
.lock-switch:disabled { opacity: 0.5; cursor: not-allowed; }
.topbar-profile { display: flex; align-items: center; gap: 11px; padding: 6px 9px; border-radius: 10px; color: #304b3c; text-decoration: none; transition: background .15s; }
.topbar-profile:hover, .topbar-profile.router-link-active { background: #f1f6f2; }
.account-avatar { display: grid; place-items: center; flex: 0 0 38px; width: 38px; height: 38px; border: 3px solid #fff; border-radius: 50%; background: #e5ecdf; box-shadow: 0 0 0 1px #dce5d8; color: #466244; font-size: 15px; font-weight: 700; }
.topbar-user-copy { display: grid; gap: 4px; min-width: 65px; max-width: 160px; }
.topbar-user-copy strong { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.topbar-user-copy small { font-size: 10px; color: #87958c; }
.topbar-icon-button { display: grid; place-items: center; width: 32px; height: 32px; border: 0; border-radius: 7px; color: #73877a; background: transparent; cursor: pointer; }
.topbar-icon-button:hover { background: #edf4ef; color: #2f614a; }
.topbar-icon-button svg { width: 17px; height: 17px; }
.topbar-profile:focus-visible, .topbar-icon-button:focus-visible { outline: 2px solid #5a866c; outline-offset: 3px; }
.account-menu-trigger svg { width: 13px; height: 13px; }
.topbar-logout-error { position: absolute; right: 24px; top: calc(100% + 8px); max-width: min(90vw, 450px); padding: 12px 16px; border: 1px solid #edc9c3; border-radius: 10px; background: #fff4f1; color: #a5372c; font-size: 13px; }
.topbar-logout-error button { margin-left: 12px; color: inherit; border: 0; background: transparent; text-decoration: underline; cursor: pointer; }
.sidebar-backdrop { display: none; }
@media (min-width: 761px) and (max-width: 1180px) {
  .home-shell { --sidebar-width: 220px; }
  .home-shell.sidebar-collapsed { --sidebar-width: 72px; }
  .topbar-brand { padding-left: 18px; }
}
@media (max-width: 760px) {
  .home-shell, .home-shell.sidebar-collapsed { --topbar-height: 64px; --sidebar-width: 64px; grid-template-columns: minmax(0, 1fr); }
  .topbar-brand, .sidebar-collapsed .topbar-brand { padding: 0 13px; }
  .topbar-brand-copy, .topbar-workspace, .breadcrumb-arrow, .topbar-demo { display: none; }
  .topbar-location { padding: 0 8px; gap: 8px; }
  .topbar-account { padding: 0 10px 0 0; }
  .topbar-user-copy { display: none; }
  .home-sidebar { position: fixed; left: 0; bottom: 0; width: 246px; transform: translateX(-100%); background: #f9fcf9; transition: transform .18s; }
  .mobile-sidebar-open .home-sidebar { transform: translateX(0); }
  .sidebar-backdrop { display: block; position: fixed; inset: 64px 0 0; z-index: 25; border: 0; background: rgb(24 43 32 / 30%); }
}

.knowledge-shortcut {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 42px;
  padding: 0 14px;
  border: 1px solid #d7e6dc;
  border-radius: 10px;
  background: #f0f7f2;
  color: #305742;
  font-weight: 600;
  text-decoration: none;
}

.knowledge-shortcut:hover,
.knowledge-shortcut.router-link-active {
  background: #deebe2;
}

.knowledge-shortcut svg {
  flex: 0 0 17px;
  width: 17px;
  height: 17px;
}

.sidebar-collapsed .knowledge-shortcut {
  justify-content: center;
  padding: 0;
}

.account-face-link {
  display: inline-block;
  margin-top: 5px;
  color: #365c48;
  font-size: 13px;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.account-logout-error {
  margin: 14px 0 0;
  color: #a5372c;
  font-size: 12px;
}

/* 收货上架页只铺满侧边栏右侧的主内容区，不使用 100vw。 */
.home-main-receiving {
  flex: 1 1 auto;
  width: auto;
  min-width: 0;
  overflow-x: hidden;
}

.home-main-receiving .home-main-body {
  width: 100%;
  max-width: none;
  min-width: 0;
  margin-right: 0;
  margin-left: 0;
  padding-right: 0;
  padding-top: 0;
  padding-left: 0;
  box-sizing: border-box;
}
</style>
