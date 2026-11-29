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

const auth = useAuthStore();
const router = useRouter();
const items = ref<ScenarioItem[]>([]);
const error = ref("");
const notice = ref("");
const busy = ref("");
const denied = computed(() => !auth.hasCapability("runs.read"));
const canInstantiate = computed(() => auth.hasCapability("registry.compose"));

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
      notice.value = `实例化失败：${data.error ?? response.status}`;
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
    <p v-if="denied" class="placeholder">无访问权限</p>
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
          <button @click="tryRun(item)">试运行</button>
          <button v-if="auth.hasCapability('audit.read')" @click="records(item)">查看记录</button>
          <button
            v-if="canInstantiate"
            class="primary"
            data-capability="registry.compose"
            :disabled="busy === item.id"
            @click="instantiate(item)"
          >
            {{ item.instantiated_at ? "重新安装" : "一键安装" }}
          </button>
        </div>
      </article>
    </div>
  </div>
</template>
