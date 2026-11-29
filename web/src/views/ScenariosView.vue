<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { apiFetch, getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface ScenarioAgent {
  name: string;
  description: string | null;
}

interface ScenarioStep {
  id: string;
  agent: string;
  approval: boolean;
}

interface ScenarioConnector {
  connector_id: string;
  kind: string;
  state: "ready" | "pending" | "missing";
}

interface ScenarioItem {
  id: string;
  version: string;
  title: string;
  description: string;
  audience: string;
  agents: ScenarioAgent[];
  steps: ScenarioStep[];
  connectors: ScenarioConnector[];
  examples: string[];
  instantiated_at: string | null;
  approvals: string[];
}

const READINESS: Record<ScenarioConnector["state"], string> = {
  ready: "已就绪",
  pending: "待填密钥",
  missing: "未登记",
};

const ERROR_COPY: Record<string, string> = {
  scenarios_not_configured: "控制台没有开启场景功能，请用 --scenarios-dir 启动",
  scenario_not_found: "找不到这个场景，刷新后再试",
  scenario_invalid: "场景模板有误，请联系管理员",
  scenario_conflict: "这个版本之前安装失败被退役，请升级场景版本",
  connector_conflict: "已有同名但定义不同的连接器，请管理员检查",
  scenario_store_unavailable: "场景记录暂时不可读，请稍后重试",
  scenario_instantiate_failed: "安装失败，请查看控制台日志后重试",
  invalid_connector: "场景里的外部系统配置不完整，请联系管理员",
  credential_conflict: "该密钥名称已被别的引用占用，请联系管理员",
  credential_disabled: "这把密钥被管理员停用了，请联系管理员重新启用",
  secret_backend_unavailable: "控制台没有配置密钥后端，无法保存密钥",
  credential_store_unavailable: "密钥库暂时不可用，请稍后重试",
  connector_not_found: "场景还没有安装，先点「一键安装」",
  unsafe_tenant: "租户名不合法，请联系管理员",
  invalid_request: "请求不合法（密钥为空、含换行或过长）",
};

function humanError(code: string | undefined, status: number): string {
  if (!code) return `操作失败（${status}）`;
  return ERROR_COPY[code] ?? `操作失败（${code}）`;
}

const auth = useAuthStore();
const router = useRouter();
const items = ref<ScenarioItem[]>([]);
const error = ref("");
const notice = ref("");
const busy = ref("");
const denied = computed(() => !auth.hasCapability("runs.read"));
const canInstantiate = computed(() => auth.hasCapability("registry.compose"));
const activeId = ref("");
const secret = ref("");
const provisioning = ref(false);
const active = computed(() => items.value.find((item) => item.id === activeId.value) ?? null);

function approvalSteps(item: ScenarioItem): ScenarioStep[] {
  return item.steps.filter((step) => step.approval);
}

async function load() {
  if (denied.value) return;
  try {
    const payload = await getJson<{ scenarios: ScenarioItem[] }>("/api/scenarios");
    items.value = payload.scenarios;
  } catch {
    error.value = "场景来源不可用：检查 console 的 --scenarios-dir 与模板目录";
  }
}

async function instantiate(item: ScenarioItem) {
  busy.value = item.id;
  notice.value = "";
  try {
    const response = await apiFetch(`/api/scenarios/${encodeURIComponent(item.id)}/instantiate`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    const data = (await response.json()) as { error?: string };
    if (!response.ok) {
      notice.value = `实例化失败：${humanError(data.error, response.status)}`;
      return;
    }
    notice.value = `${item.title} 已安装`;
    await load();
  } catch {
    notice.value = "实例化失败：网络错误";
  } finally {
    busy.value = "";
  }
}

function toggleWizard(item: ScenarioItem) {
  activeId.value = activeId.value === item.id ? "" : item.id;
  secret.value = "";
}

function allReady(item: ScenarioItem): boolean {
  return item.connectors.every((connector) => connector.state === "ready");
}

async function provision(item: ScenarioItem) {
  const value = secret.value.trim();
  if (!value) {
    notice.value = "先粘贴外部系统的密钥";
    return;
  }
  provisioning.value = true;
  notice.value = "";
  try {
    for (const connector of item.connectors) {
      const response = await apiFetch(
        `/api/scenarios/${encodeURIComponent(item.id)}/connectors/${encodeURIComponent(connector.connector_id)}/provision`,
        { method: "POST", body: JSON.stringify({ secret: value }) },
      );
      const data = (await response.json()) as { error?: string };
      if (!response.ok) {
        notice.value = `密钥保存失败：${humanError(data.error, response.status)}`;
        return;
      }
    }
    secret.value = "";
    notice.value = `${item.title} 已就绪`;
    await load();
  } catch {
    notice.value = "密钥保存失败：网络错误";
  } finally {
    provisioning.value = false;
  }
}

function tryRun(item: ScenarioItem) {
  void router.push({
    path: "/chat",
    query: {
      agent: item.agents[0]?.name ?? "",
      text: item.examples[0] ?? "",
    },
  });
}

function records(item: ScenarioItem) {
  void router.push({ path: "/audit", query: { template: item.id } });
}

onMounted(load);
</script>

<template>
  <div class="panel">
    <PageHeader
      title="场景"
      description="用业务语言挑选场景：看它解决什么问题、依赖什么系统、哪些步骤需要审批"
    />
    <p v-if="denied" class="placeholder">无访问权限：需要 runs.read 能力，向管理员申请。</p>
    <p v-else-if="error" class="login-msg">{{ error }}</p>
    <p v-else-if="notice" class="login-msg">{{ notice }}</p>
    <EmptyState v-else-if="items.length === 0" description="模板随仓库发布在 templates/scenarios/">
      暂无场景
    </EmptyState>
    <div v-else class="card-grid">
      <article v-for="item in items" :key="item.id" class="card">
        <header class="card-head">
          <h3>{{ item.title }}</h3>
          <span class="badge muted">{{ item.audience }}</span>
        </header>
        <p class="card-desc">{{ item.description }}</p>
        <dl>
          <dt>谁会收到</dt>
          <dd>{{ item.agents.map((agent) => agent.name).join("、") }}</dd>
          <dt>需要审批的步骤</dt>
          <dd v-if="approvalSteps(item).length">
            {{ approvalSteps(item).map((step) => step.id).join("、") }}
          </dd>
          <dd v-else>无</dd>
          <dt>依赖的外部系统</dt>
          <dd>
            <span
              v-for="connector in item.connectors"
              :key="connector.connector_id"
              :class="[
                'badge',
                connector.state === 'ready' ? '' : connector.state === 'pending' ? 'warn' : 'bad',
              ]"
            >
              {{ connector.connector_id }}（{{ READINESS[connector.state] }}）
            </span>
            <span v-if="item.connectors.length === 0">无</span>
          </dd>
        </dl>
        <p v-if="item.instantiated_at" class="card-meta">
          已安装于 {{ item.instantiated_at }}
        </p>
        <div class="row">
          <button
            v-if="canInstantiate"
            class="primary"
            data-capability="registry.compose"
            @click="toggleWizard(item)"
          >
            {{ activeId === item.id ? "收起" : "开始使用" }}
          </button>
          <button @click="tryRun(item)">试运行</button>
          <button v-if="auth.hasCapability('audit.read')" @click="records(item)">查看记录</button>
        </div>
        <section v-if="activeId === item.id && active" class="scenario-wizard">
          <h4>开始使用 {{ item.title }}</h4>
          <ol>
            <li :data-step="item.instantiated_at ? 'done' : 'todo'">
              <strong>1. 安装</strong>
              <span v-if="item.instantiated_at">已安装</span>
              <button
                v-else
                class="primary"
                data-capability="registry.compose"
                :disabled="busy === item.id"
                @click="instantiate(item)"
              >
                一键安装
              </button>
            </li>
            <li :data-step="allReady(item) ? 'done' : 'todo'">
              <strong>2. 填密钥</strong>
              <span v-if="allReady(item)">外部系统已就绪</span>
              <template v-else>
                <input
                  v-model="secret"
                  type="password"
                  autocomplete="off"
                  placeholder="粘贴外部系统的密钥"
                  aria-label="外部系统密钥"
                  :disabled="!item.instantiated_at || provisioning"
                />
                <button
                  class="primary"
                  data-capability="registry.compose"
                  :disabled="!item.instantiated_at || provisioning"
                  @click="provision(item)"
                >
                  保存密钥
                </button>
              </template>
            </li>
            <li :data-step="item.instantiated_at ? 'todo' : 'blocked'">
              <strong>3. 试运行</strong>
              <button :disabled="!item.instantiated_at" @click="tryRun(item)">开始对话</button>
            </li>
          </ol>
        </section>
      </article>
    </div>
  </div>
</template>

<style scoped>
.scenario-wizard {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border, #e5e5e5);
}

.scenario-wizard ol {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
}

.scenario-wizard li {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.scenario-wizard li[data-step="done"] strong::after {
  content: " ✓";
  color: var(--accent, #c2410c);
}
</style>
