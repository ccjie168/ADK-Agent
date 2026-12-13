<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
import { getJson } from "../api/client";
import { useLiveRefresh } from "../composables/useLiveRefresh";
import { findNavItem, visibleNavItems, type NavItem } from "../nav";
import { useAuthStore } from "../stores/auth";

interface Card {
  key: string;
  label: string;
  panel: string;
  value: number | null;
}

interface AuditEvent {
  action: string;
  target?: string;
  status?: string;
  timestamp?: string;
}

interface Sections {
  quick: boolean;
  cards: boolean;
  activity: boolean;
}

interface ApprovalItem {
  request_id: string;
  step_id: string;
  input: string;
  requested_at: string;
  agent_ref: { id: string };
}

interface ScenarioItem {
  id: string;
  title: string;
  instantiated_at: string | null;
  connectors: { connector_id: string; state: string }[];
}

interface RunItem {
  run_id: string;
  agent_id: string;
  status: string;
  last_at: string;
}

const PANEL_ROUTES: Record<string, string> = {
  approvals: "/approvals",
  registry: "/registry",
  tools: "/tools",
  grants: "/grants",
};

const STORAGE_KEY = "adk.home.sections";
const DEFAULT_SECTIONS: Sections = { quick: true, cards: true, activity: true };
const ACTIONS = [
  { label: "注册 Agent", to: "/import", capability: "registry.publish", hint: "从清单创建新版本" },
  { label: "加载版本", to: "/registry", capability: "registry.load", hint: "把已发布版本装进运行时" },
  { label: "处理审批", to: "/approvals", capability: "approvals.read", hint: "待处理的人机确认" },
  { label: "安全视图", to: "/security", capability: "ops.read", hint: "审计链、密钥与扫描" },
];

function loadSections(): Sections {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_SECTIONS };
    const parsed = JSON.parse(raw) as Partial<Sections>;
    return {
      quick: typeof parsed.quick === "boolean" ? parsed.quick : true,
      cards: typeof parsed.cards === "boolean" ? parsed.cards : true,
      activity: typeof parsed.activity === "boolean" ? parsed.activity : true,
    };
  } catch {
    return { ...DEFAULT_SECTIONS };
  }
}

const auth = useAuthStore();
const router = useRouter();
const askText = ref("");
const navItems = computed(() => visibleNavItems((capability) => auth.hasCapability(capability)));
const suggestions = computed<NavItem[]>(() => {
  const preferred = ["/tasks", "/approvals", "/market", "/runs"];
  const picked = preferred
    .map((path) => navItems.value.find((item) => item.to === path))
    .filter((item): item is NavItem => Boolean(item));
  return picked.length ? picked : navItems.value.slice(0, 4);
});
const cards = ref<Card[]>([]);
const events = ref<AuditEvent[]>([]);
const activityError = ref("");
const activityLoading = ref(false);
const overviewError = ref("");
const loading = ref(false);
const customizing = ref(false);
const sections = ref<Sections>(loadSections());
const draft = reactive<Sections>(loadSections());
const businessMode = computed(
  () => !auth.hasCapability("ops.read") && auth.hasCapability("runs.read"),
);
const denied = computed(
  () => !auth.hasCapability("ops.read") && !auth.hasCapability("runs.read"),
);
const canApprove = computed(() => auth.hasCapability("approvals.read"));
const pendingApprovals = ref<ApprovalItem[]>([]);
const notReadyScenarios = ref<ScenarioItem[]>([]);
const failedRuns = ref<RunItem[]>([]);
const approvalsError = ref("");
const scenariosError = ref("");
const runsError = ref("");

function scenarioNeedsAction(item: ScenarioItem): boolean {
  return !item.instantiated_at || item.connectors.some((connector) => connector.state !== "ready");
}

async function loadBusiness() {
  if (canApprove.value) {
    try {
      const approvals = await getJson<ApprovalItem[]>("/api/approvals");
      pendingApprovals.value = Array.isArray(approvals) ? approvals : [];
    } catch {
      approvalsError.value = "审批暂不可用";
    }
  }
  try {
    const payload = await getJson<{ scenarios: ScenarioItem[] }>("/api/scenarios");
    notReadyScenarios.value = (payload.scenarios ?? []).filter(scenarioNeedsAction);
  } catch {
    scenariosError.value = "场景暂不可用";
  }
  try {
    const runs = await getJson<RunItem[]>("/api/runs?limit=50");
    failedRuns.value = (Array.isArray(runs) ? runs : [])
      .filter((run) => run.status === "error" || run.status === "denied")
      .slice(0, 5);
  } catch {
    runsError.value = "运行记录暂不可用";
  }
}
const actions = computed(() => ACTIONS.filter((action) => auth.hasCapability(action.capability)));
const canAudit = computed(() => auth.hasCapability("audit.read"));

function openCustomize() {
  Object.assign(draft, sections.value);
  customizing.value = true;
}

function saveSections() {
  sections.value = { ...draft };
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sections.value));
  } catch {
    // Private mode can refuse storage; the in-memory choice still applies.
  }
  customizing.value = false;
}

function resetSections() {
  Object.assign(draft, DEFAULT_SECTIONS);
  saveSections();
}

function displayValue(value: number | null): string {
  return value === null ? "未配置" : String(value);
}

function submitAsk() {
  const text = askText.value.trim();
  if (!text) return;
  const target = findNavItem(text, (capability) => auth.hasCapability(capability));
  if (target) {
    askText.value = "";
    void router.push(target.to);
    return;
  }
  void router.push({ path: "/ask-ai", query: { q: text } });
}

function pickSuggestion(item: NavItem) {
  askText.value = item.label;
  submitAsk();
}

function openPanel(panel: string) {
  void router.push(PANEL_ROUTES[panel] ?? "/");
}

function timeOf(event: AuditEvent): string {
  if (!event.timestamp) return "—";
  const parsed = new Date(event.timestamp);
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString("zh-CN");
}

async function loadOverviewCards() {
  try {
    const data = await getJson<{ cards: Card[] }>("/api/overview");
    cards.value = data.cards ?? [];
    overviewError.value = "";
  } catch {
    cards.value = [];
    overviewError.value = "概览数据不可用";
  }
}

onMounted(async () => {
  if (businessMode.value) {
    await loadBusiness();
    return;
  }
  if (denied.value) return;
  loading.value = true;
  await loadOverviewCards();
  loading.value = false;
  if (!canAudit.value) return;
  activityLoading.value = true;
  try {
    const rows = await getJson<AuditEvent[]>("/api/audit?limit=6");
    events.value = rows.slice(0, 6).reverse();
    activityError.value = "";
  } catch {
    activityError.value = "审计事件不可用";
  } finally {
    activityLoading.value = false;
  }
});

useLiveRefresh(loadOverviewCards, { enabled: () => auth.hasCapability("ops.read") });
</script>

<template>
  <div class="panel">
    <PageHeader title="总览" description="现在要做什么">
      <span v-if="!denied">
        <button v-if="!businessMode" class="secondary" @click="openCustomize">
          自定义首页
        </button>
      </span>
    </PageHeader>

    <section v-if="!denied" class="ai-workspace">
      <div class="ai-hero">
        <span class="ai-eyebrow">AI 工作台</span>
        <h2>今天想做什么？</h2>
        <p>输入页面名直达，或把问题交给 AI；两者都在同一个输入框里。</p>
      </div>
      <form class="ai-composer" @submit.prevent="submitAsk">
        <input
          v-model="askText"
          class="ai-composer-input"
          type="text"
          placeholder="搜索页面，或直接问 AI…"
          aria-label="搜索页面或问 AI"
          autocomplete="off"
        />
        <button type="submit" class="ai-composer-submit">问 AI</button>
      </form>
      <div class="ai-chips" aria-label="建议">
        <button
          v-for="item in suggestions"
          :key="item.to"
          type="button"
          class="ai-chip"
          @click="pickSuggestion(item)"
        >
          {{ item.label }}
        </button>
      </div>
    </section>

    <p v-if="denied" class="placeholder">无访问权限：需要 ops.read 能力，向管理员申请。</p>
    <template v-else-if="businessMode">
      <section class="todo-list home-secondary">
        <h2>现在要做什么</h2>
        <div v-if="canApprove" class="todo-card">
          <h3>待我审批</h3>
          <p v-if="approvalsError" class="login-msg">{{ approvalsError }}</p>
          <EmptyState v-else-if="pendingApprovals.length === 0" description="没有等待你的审批">
            没有待办
          </EmptyState>
          <template v-else>
            <p>{{ pendingApprovals.length }} 条等待你确认</p>
            <p class="card-meta">
              {{ pendingApprovals[0].agent_ref?.id }} · {{ pendingApprovals[0].step_id }}
            </p>
            <router-link to="/approvals" class="primary">去审批</router-link>
          </template>
        </div>
        <div class="todo-card">
          <h3>未就绪场景</h3>
          <p v-if="scenariosError" class="login-msg">{{ scenariosError }}</p>
          <EmptyState v-else-if="notReadyScenarios.length === 0" description="所有场景都可用">
            没有待办
          </EmptyState>
          <template v-else>
            <p>{{ notReadyScenarios.length }} 个场景还需要设置</p>
            <p class="card-meta">
              {{ notReadyScenarios.map((item) => item.title).join("、") }}
            </p>
            <router-link to="/scenarios" class="primary">去设置</router-link>
          </template>
        </div>
        <div class="todo-card">
          <h3>最近失败</h3>
          <p v-if="runsError" class="login-msg">{{ runsError }}</p>
          <EmptyState v-else-if="failedRuns.length === 0" description="最近没有失败的任务">
            没有待办
          </EmptyState>
          <template v-else>
            <p>{{ failedRuns.length }} 个任务需要有人处理</p>
            <router-link to="/tasks" class="primary">看任务</router-link>
          </template>
        </div>
      </section>
    </template>
    <template v-else>
      <section v-if="customizing" class="customize">
        <h2>首页区块</h2>
        <label><input v-model="draft.quick" type="checkbox" /> 快捷操作</label>
        <label><input v-model="draft.cards" type="checkbox" /> 指标卡</label>
        <label><input v-model="draft.activity" type="checkbox" /> 最近活动</label>
        <div class="customize-actions">
          <button class="primary" @click="saveSections">保存</button>
          <button class="secondary" @click="resetSections">恢复默认</button>
          <button class="link" @click="customizing = false">取消</button>
        </div>
      </section>

      <section v-if="sections.quick && actions.length" class="quick-actions">
        <router-link v-for="action in actions" :key="action.to" :to="action.to" class="quick-action">
          <span class="quick-label">{{ action.label }}</span>
          <span class="quick-hint">{{ action.hint }}</span>
        </router-link>
      </section>

      <div v-if="sections.cards" class="home-secondary">
        <p v-if="loading" class="placeholder">加载中…</p>
        <p v-else-if="overviewError" class="login-msg">{{ overviewError }}</p>
        <div v-else-if="cards.length" class="metric-grid">
          <div
            v-for="card in cards"
            :key="card.key"
            class="stat-card"
            role="button"
            tabindex="0"
            @click="openPanel(card.panel)"
            @keydown.enter="openPanel(card.panel)"
            @keydown.space.prevent="openPanel(card.panel)"
          >
            <div class="stat-label">{{ card.label }}</div>
            <div
              class="stat-value"
              :class="{ 'stat-value-text': card.value === null }"
            >
              {{ displayValue(card.value) }}
            </div>
          </div>
        </div>
        <EmptyState v-else>暂无可展示的指标</EmptyState>
      </div>

      <section v-if="sections.activity" class="recent-activity home-secondary">
        <h2>最近活动</h2>
        <p v-if="!canAudit" class="placeholder">无权查看审计事件</p>
        <p v-else-if="activityLoading" class="placeholder">加载中…</p>
        <p v-else-if="activityError" class="login-msg">{{ activityError }}</p>
        <div v-else-if="events.length" class="table-wrap">
          <table class="data-table">
          <thead>
            <tr>
              <th>时间</th>
              <th>动作</th>
              <th>对象</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(event, index) in events" :key="index">
              <td>{{ timeOf(event) }}</td>
              <td>{{ event.action }}</td>
              <td>{{ event.target ?? "—" }}</td>
              <td>{{ event.status ?? "—" }}</td>
            </tr>
          </tbody>
          </table>
        </div>
        <EmptyState v-else>暂无审计事件</EmptyState>
      </section>
    </template>
  </div>
</template>

<style scoped>
.todo-list {
  display: grid;
  gap: 12px;
}

.todo-card {
  padding: 16px;
  border: 1px solid var(--border, #e5e5e5);
  border-radius: 8px;
}

.todo-card h3 {
  margin-top: 0;
}
</style>
