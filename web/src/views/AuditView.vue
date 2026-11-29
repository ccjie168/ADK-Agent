<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface AuditEvent {
  action: string;
  target?: string;
  status?: string;
  latency_ms?: number | null;
  run_id?: string;
  trace_id?: string;
  template_id?: string | null;
}

const auth = useAuthStore();
const route = useRoute();
const template = computed(() =>
  typeof route.query.template === "string" ? route.query.template : "",
);
const events = ref<AuditEvent[]>([]);
const error = ref("");
const denied = computed(() => !auth.hasCapability("audit.read"));
const visible = computed(() =>
  template.value ? events.value.filter((event) => event.template_id === template.value) : events.value,
);

function lineOf(event: AuditEvent): string {
  const latency = event.latency_ms ?? "-";
  const run = String(event.run_id ?? "").slice(0, 8);
  const trace = String(event.trace_id ?? "").slice(0, 8);
  return `${event.action} ${event.target ?? ""} ${event.status ?? ""} ${latency}ms run=${run} trace=${trace}`;
}

onMounted(async () => {
  if (denied.value) return;
  try {
    const rows = await getJson<AuditEvent[]>("/api/audit?limit=100");
    events.value = rows.slice().reverse();
  } catch {
    error.value = "审计来源不可用：检查 --audit-file 或审计服务";
  }
});
</script>

<template>
  <div class="panel">
    <PageHeader title="审计" description="共享审计事件" />
    <p v-if="denied" class="placeholder">无访问权限：需要 audit.read 能力，向管理员申请。</p>
    <p v-if="!denied && error" class="login-msg">{{ error }}</p>
    <p v-if="!denied && !error && template" class="card-meta">
      只显示模板 {{ template }} 的记录
    </p>
    <EmptyState
      v-if="!denied && !error && visible.length === 0"
      description="审计事件在运行、工具调用与配置变更时写入；用 --audit-file 或审计服务收集后在此查看。"
    >暂无审计事件</EmptyState>
    <div v-if="!denied && !error && visible.length > 0" class="audit-log">
      <div v-for="(event, index) in visible" :key="index" class="audit-line">
        {{ lineOf(event) }}
      </div>
    </div>
  </div>
</template>
