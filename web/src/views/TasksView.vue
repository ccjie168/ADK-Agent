<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface RunItem {
  run_id: string;
  trace_id: string;
  agent_id: string;
  subject: string;
  status: string;
  last_at: string;
}

interface ApprovalItem {
  request_id: string;
  run_id: string;
  trace_id: string;
  step_id: string;
  input: string;
  agent_ref: { id: string };
  requested_at: string;
}

interface TaskRow {
  key: string;
  title: string;
  subtitle: string;
  status: string;
  at: string;
  to?: string;
  run_id?: string;
  trace_id?: string;
}

const STATUS_WORDS: Record<string, string> = {
  ok: "已完成",
  error: "失败",
  denied: "失败",
  pending: "进行中",
  running: "进行中",
};

const auth = useAuthStore();
const runs = ref<RunItem[]>([]);
const approvals = ref<ApprovalItem[]>([]);
const runsError = ref("");
const approvalsError = ref("");
const loading = ref(false);
const denied = computed(() => !auth.hasCapability("runs.read"));

function statusWord(status: string): string {
  return STATUS_WORDS[status] ?? "进行中";
}

const tasks = computed<TaskRow[]>(() => {
  const approvalRows: TaskRow[] = approvals.value.map((item) => ({
    key: `approval-${item.request_id}`,
    title: item.step_id,
    subtitle: item.agent_ref?.id ?? "任务",
    status: "等待审批",
    at: item.requested_at,
    to: "/approvals",
    run_id: item.run_id,
    trace_id: item.trace_id,
  }));
  const waiting = new Set(approvals.value.map((item) => item.run_id));
  const runRows: TaskRow[] = runs.value
    .filter((run) => run.subject === auth.principal?.subject && !waiting.has(run.run_id))
    .map((run) => ({
    key: `run-${run.run_id}`,
    title: run.agent_id,
    subtitle: String(run.run_id).slice(0, 12),
    status: statusWord(run.status),
    at: run.last_at,
    run_id: run.run_id,
    trace_id: run.trace_id,
  }));
  return [...approvalRows, ...runRows];
});

onMounted(async () => {
  if (denied.value) return;
  loading.value = true;
  try {
    const rows = await getJson<RunItem[]>("/api/runs?limit=50");
    runs.value = Array.isArray(rows) ? rows : [];
  } catch {
    runsError.value = "任务暂时不可用";
  } finally {
    loading.value = false;
  }
  if (!auth.hasCapability("approvals.read")) return;
  try {
    const rows = await getJson<ApprovalItem[]>("/api/approvals");
    approvals.value = Array.isArray(rows) ? rows : [];
  } catch {
    approvalsError.value = "审批暂时不可用";
  }
});
</script>

<template>
  <div class="panel">
    <PageHeader title="我的任务" description="等待你处理、正在进行与最近完成的任务" />
    <p v-if="denied" class="placeholder">
      无访问权限：需要 runs.read 能力，向管理员申请。
    </p>
    <p v-else-if="loading" class="placeholder">加载中…</p>
    <template v-else>
    <p v-if="runsError" class="login-msg">{{ runsError }}</p>
    <p v-if="approvalsError" class="login-msg">{{ approvalsError }}</p>
    <EmptyState v-if="tasks.length === 0" description="有新任务时会出现在这里">
      还没有任务
    </EmptyState>
    <div v-else class="task-list">
      <article v-for="task in tasks" :key="task.key" class="task-card">
        <header class="task-head">
          <h3>{{ task.title }}</h3>
          <span class="badge">{{ task.status }}</span>
        </header>
        <p class="card-meta">{{ task.subtitle }} · {{ task.at }}</p>
        <router-link v-if="task.to" :to="task.to" class="primary">去处理</router-link>
        <details v-if="task.run_id">
          <summary>技术信息</summary>
          <p>run_id: {{ task.run_id }}</p>
          <p>trace_id: {{ task.trace_id }}</p>
        </details>
      </article>
    </div>
    </template>
  </div>
</template>

<style scoped>
.task-list {
  display: grid;
  gap: 12px;
}

.task-card {
  padding: 16px;
  border: 1px solid var(--border, #e5e5e5);
  border-radius: 8px;
}

.task-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.task-head h3 {
  margin: 0;
}

summary {
  cursor: pointer;
  margin-top: 8px;
  color: var(--text-subtle, #666);
}
</style>
