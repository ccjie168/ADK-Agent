<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, provide, ref } from "vue";
import { RouterView } from "vue-router";
import CommandPalette from "./components/CommandPalette.vue";
import NavIcon from "./components/NavIcon.vue";
import { router } from "./router";
import { useAuthStore } from "./stores/auth";
import { THEME_KEY, type Theme } from "./theme";

const auth = useAuthStore();
const tokenInput = ref("");
const navOpen = ref(false);
const paletteOpen = ref(false);

function onKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    paletteOpen.value = !paletteOpen.value;
  }
}
const booting = computed(() => auth.isAuthenticated && !auth.resolved);
const theme = ref<Theme>(
  typeof document !== "undefined" && document.documentElement.dataset.theme === "dark"
    ? "dark"
    : "light",
);

function setTheme(next: Theme) {
  theme.value = next;
  document.documentElement.setAttribute("data-theme", next);
  try {
    localStorage.setItem("adk_theme", next);
  } catch {
    // storage may be unavailable; the in-memory choice still applies
  }
}

function toggleTheme() {
  setTheme(theme.value === "dark" ? "light" : "dark");
}

provide(THEME_KEY, { theme, setTheme });

function closeNav() {
  navOpen.value = false;
}

async function submitToken() {
  await auth.setTokenFromInput(tokenInput.value);
  tokenInput.value = "";
}

async function handleCallback() {
  const params = new URLSearchParams(window.location.search);
  const ok = await auth.finishLogin(params.get("code") ?? "", params.get("state") ?? "");
  if (ok) {
    history.replaceState({}, "", "/");
    await router.replace("/");
  }
}

onMounted(async () => {
  window.addEventListener("keydown", onKeydown);
  await auth.init();
  if (window.location.pathname === "/auth/callback") {
    await handleCallback();
  }
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <div class="shell">
    <header class="topbar">
      <div class="topbar-left">
        <button
          v-if="auth.isAuthenticated"
          class="nav-toggle"
          :aria-label="navOpen ? '关闭导航' : '打开导航'"
          :aria-expanded="navOpen"
          aria-controls="console-nav"
          @click="navOpen = !navOpen"
        >
          <NavIcon name="menu" />
        </button>
        <span class="brand"><span class="brand-mark">A</span>ADK Console</span>
      </div>
      <div class="topbar-right">
        <button
          v-if="auth.hasCapability('chat.run')"
          class="ask-ai-pill"
          type="button"
          @click="router.push('/ask-ai')"
        >
          <NavIcon name="sparkles" /><span>问 AI</span>
        </button>
        <button
          class="theme-toggle"
          :aria-label="theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          :aria-pressed="theme === 'dark'"
          @click="toggleTheme"
        >
          {{ theme === "dark" ? "浅色" : "深色" }}
        </button>
        <template v-if="auth.isAuthenticated">
          <span class="tenant-chip">{{ auth.principal?.tenant ?? "本地" }}</span>
          <span class="subject">{{ auth.principal?.subject }}</span>
          <button class="logout" @click="auth.logout()">退出</button>
        </template>
      </div>
    </header>

    <div v-if="auth.isAuthenticated" class="body">
      <div v-if="navOpen" class="nav-scrim" @click="closeNav"></div>
      <nav id="console-nav" class="sidebar" :class="{ open: navOpen }">
        <button
          type="button"
          class="search-trigger"
          aria-label="快速搜索（Ctrl K）"
          @click="paletteOpen = true"
        >
          <NavIcon name="rag" />
          <span class="search-trigger-label">快速搜索…</span>
          <kbd>Ctrl K</kbd>
        </button>
        <div class="nav-area-label">业务</div>
        <div v-if="auth.hasCapability('runs.read') ||
          auth.hasCapability('chat.run') ||
          auth.hasCapability('approvals.read') ||
          auth.hasCapability('audit.read')" class="nav-group">
          <router-link v-if="auth.hasCapability('runs.read')" to="/" class="nav-item" @click="closeNav">
            <NavIcon name="home" /><span>总览</span>
          </router-link>
          <router-link v-if="auth.hasCapability('runs.read')" to="/scenarios" class="nav-item" @click="closeNav">
            <NavIcon name="plans" /><span>场景</span>
          </router-link>
          <router-link v-if="auth.hasCapability('runs.read')" to="/tasks" class="nav-item" @click="closeNav">
            <NavIcon name="runs" /><span>我的任务</span>
          </router-link>
          <router-link v-if="auth.hasCapability('chat.run')" to="/chat" class="nav-item" @click="closeNav">
            <NavIcon name="chat" /><span>对话</span>
          </router-link>
          <router-link v-if="auth.hasCapability('approvals.read')" to="/approvals" class="nav-item" @click="closeNav">
            <NavIcon name="approvals" /><span>审批</span>
          </router-link>
          <router-link v-if="auth.hasCapability('audit.read')" to="/audit" class="nav-item" @click="closeNav">
            <NavIcon name="audit" /><span>记录</span>
          </router-link>
        </div>
        <div class="nav-area-label">管理</div>
        <div v-if="auth.hasCapability('registry.read')" class="nav-group">
          <div class="nav-group-label">概览</div>
          <router-link v-if="auth.hasCapability('registry.read')" to="/agents" class="nav-item" @click="closeNav">
            <NavIcon name="agent" /><span>Agent</span>
          </router-link>
          <router-link v-if="auth.hasCapability('registry.read')" to="/registry" class="nav-item" @click="closeNav">
            <NavIcon name="registry" /><span>注册表</span>
          </router-link>
        </div>
        <div v-if="auth.hasCapability('runs.read') ||
          auth.hasCapability('sessions.read') ||
          auth.hasCapability('chat.run')" class="nav-group">
          <div class="nav-group-label">运行</div>
          <router-link v-if="auth.hasCapability('runs.read')" to="/runs" class="nav-item" @click="closeNav">
            <NavIcon name="runs" /><span>运行</span>
          </router-link>
          <router-link v-if="auth.hasCapability('runs.read')" to="/plans" class="nav-item" @click="closeNav">
            <NavIcon name="plans" /><span>计划</span>
          </router-link>
          <router-link v-if="auth.hasCapability('sessions.read')" to="/sessions" class="nav-item" @click="closeNav">
            <NavIcon name="sessions" /><span>会话</span>
          </router-link>
          <router-link v-if="auth.hasCapability('chat.run')" to="/ask-ai" class="nav-item" @click="closeNav">
            <NavIcon name="sparkles" /><span>Ask AI</span>
          </router-link>
        </div>
        <div v-if="auth.hasCapability('ops.read') ||
          auth.hasCapability('policy.read') ||
          auth.hasCapability('roles.read') ||
          auth.hasCapability('tools.read') ||
          auth.hasCapability('grants.read') ||
          auth.hasCapability('connectors.read') ||
          auth.hasCapability('peers.read')" class="nav-group">
          <div class="nav-group-label">治理</div>
          <div class="nav-sub-label">访问控制</div>
          <router-link v-if="auth.hasCapability('policy.read')" to="/policy" class="nav-item" @click="closeNav">
            <NavIcon name="policy" /><span>策略</span>
          </router-link>
          <router-link v-if="auth.hasCapability('roles.read')" to="/roles" class="nav-item" @click="closeNav">
            <NavIcon name="roles" /><span>角色</span>
          </router-link>
          <router-link v-if="auth.hasCapability('roles.read')" to="/users" class="nav-item" @click="closeNav">
            <NavIcon name="users" /><span>用户</span>
          </router-link>
          <router-link v-if="auth.hasCapability('grants.read')" to="/grants" class="nav-item" @click="closeNav">
            <NavIcon name="grants" /><span>授权</span>
          </router-link>
          <div class="nav-sub-label">审计与合规</div>
          <router-link v-if="auth.hasCapability('ops.read')" to="/security" class="nav-item" @click="closeNav">
            <NavIcon name="shield" /><span>安全</span>
          </router-link>
          <div class="nav-sub-label">集成与配额</div>
          <router-link v-if="auth.hasCapability('tools.read')" to="/tools" class="nav-item" @click="closeNav">
            <NavIcon name="tools" /><span>工具</span>
          </router-link>
          <router-link v-if="auth.hasCapability('connectors.read')" to="/connectors" class="nav-item" @click="closeNav">
            <NavIcon name="connectors" /><span>连接器</span>
          </router-link>
          <router-link v-if="auth.hasCapability('connectors.read')" to="/market" class="nav-item" @click="closeNav">
            <NavIcon name="registry" /><span>市场</span>
          </router-link>
          <router-link v-if="auth.hasCapability('connectors.read')" to="/credentials" class="nav-item" @click="closeNav">
            <NavIcon name="credentials" /><span>凭据</span>
          </router-link>
          <router-link v-if="auth.hasCapability('peers.read')" to="/peers" class="nav-item" @click="closeNav">
            <NavIcon name="peers" /><span>对端</span>
          </router-link>
          <router-link v-if="auth.hasCapability('ops.read')" to="/semantics" class="nav-item" @click="closeNav">
            <NavIcon name="semantics" /><span>语义层</span>
          </router-link>
          <router-link v-if="auth.hasCapability('ops.read')" to="/rag" class="nav-item" @click="closeNav">
            <NavIcon name="rag" /><span>检索</span>
          </router-link>
          <router-link v-if="auth.hasCapability('ops.read')" to="/quota" class="nav-item" @click="closeNav">
            <NavIcon name="quota" /><span>配额</span>
          </router-link>
        </div>
        <div v-if="auth.hasCapability('registry.publish') ||
          auth.hasCapability('registry.compose') ||
          auth.hasCapability('model.read') ||
          auth.hasCapability('tools.read') ||
          auth.hasCapability('connectors.read') ||
          auth.hasCapability('peers.read') ||
          auth.hasCapability('runs.read')" class="nav-group">
          <div class="nav-group-label">开发</div>
          <router-link
            v-if="
              auth.hasCapability('registry.publish') ||
              auth.hasCapability('registry.compose')
            "
            to="/agents/new"
            class="nav-item"
            @click="closeNav"
          >
            <NavIcon name="agent" /><span>新建 Agent</span>
          </router-link>
          <router-link v-if="auth.hasCapability('model.read')" to="/model" class="nav-item" @click="closeNav">
            <NavIcon name="model" /><span>模型</span>
          </router-link>
          <router-link
            v-if="
              auth.hasCapability('tools.read') ||
              auth.hasCapability('connectors.read') ||
              auth.hasCapability('peers.read')
            "
            to="/ecosystem"
            class="nav-item"
            @click="closeNav"
          >
            <NavIcon name="network" /><span>生态</span>
          </router-link>
          <router-link v-if="auth.hasCapability('runs.read')" to="/import" class="nav-item" @click="closeNav">
            <NavIcon name="import" /><span>导入</span>
          </router-link>
        </div>
        <div class="nav-group">
          <div class="nav-group-label">设置</div>
          <router-link to="/settings" class="nav-item" @click="closeNav">
            <NavIcon name="settings" /><span>设置</span>
          </router-link>
          <a href="/guide" target="_blank" rel="noopener" class="nav-item" @click="closeNav">
            <NavIcon name="policy" /><span>使用说明</span>
          </a>
        </div>
      </nav>
      <main class="main">
        <div v-if="booting" class="boot">正在加载权限…</div>
        <template v-else>
          <p v-if="auth.meError" class="me-error">{{ auth.meError }}</p>
          <RouterView />
        </template>
      </main>
      <nav class="bottom-nav" aria-label="快捷导航">
        <router-link v-if="auth.hasCapability('runs.read')" to="/" class="bottom-item">
          总览
        </router-link>
        <router-link v-if="auth.hasCapability('runs.read')" to="/tasks" class="bottom-item">
          我的任务
        </router-link>
        <router-link
          v-if="auth.hasCapability('approvals.read')"
          to="/approvals"
          class="bottom-item"
        >
          审批
        </router-link>
        <button
          type="button"
          class="bottom-item bottom-more"
          aria-controls="console-nav"
          :aria-expanded="navOpen"
          @click="navOpen = true"
        >
          更多
        </button>
      </nav>
    </div>

    <div v-else-if="auth.ready" class="login">
      <h1>登录</h1>
      <button v-if="auth.oidc.enabled" class="primary" @click="auth.startLogin()">
        使用单点登录
      </button>
      <form v-if="!auth.oidc.enabled" class="token-form" @submit.prevent="submitToken">
        <input
          v-model="tokenInput"
          type="password"
          placeholder="Bearer token"
          aria-label="Bearer token"
        />
        <button type="submit" class="primary">使用 token 登录</button>
      </form>
      <p v-if="auth.loginError" class="login-msg">{{ auth.loginError }}</p>
    </div>
    <div v-else class="boot">正在加载…</div>
    <CommandPalette
      v-if="auth.isAuthenticated"
      :open="paletteOpen"
      @close="paletteOpen = false"
    />
  </div>
</template>
