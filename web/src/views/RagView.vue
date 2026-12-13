<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { getJson } from "../api/client";
import { useLiveRefresh } from "../composables/useLiveRefresh";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface RagSummary {
  recent_retrievals: number;
  last_top_k: number | null;
  last_returned: number | null;
}

const auth = useAuthStore();
const rag = ref<RagSummary | null>(null);
const error = ref("");
const denied = computed(() => !auth.hasCapability("ops.read"));

function nullableLabel(value: number | null): string {
  return value === null ? "—" : String(value);
}

async function loadRag() {
  try {
    rag.value = await getJson<RagSummary>("/api/rag");
    error.value = "";
  } catch {
    error.value = "检索统计不可用：配置检索服务后刷新";
  }
}

onMounted(async () => {
  if (denied.value) return;
  await loadRag();
});

useLiveRefresh(loadRag, { enabled: () => auth.hasCapability("ops.read") });
</script>

<template>
  <div class="panel">
    <PageHeader title="检索" description="检索调用与返回统计" />
    <p v-if="denied" class="placeholder">无访问权限：需要 ops.read 能力，向管理员申请。</p>
    <p v-else-if="error" class="login-msg">{{ error }}</p>
    <div v-else-if="rag" class="metric-grid">
      <div class="stat-card">
        <div class="stat-label">最近检索</div>
        <div class="stat-value">{{ rag.recent_retrievals }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">最近 top_k</div>
        <div class="stat-value">{{ nullableLabel(rag.last_top_k) }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">最近返回</div>
        <div class="stat-value">{{ nullableLabel(rag.last_returned) }}</div>
      </div>
    </div>
    <EmptyState v-else description="检索统计来自 RAG 服务的调用记录；配置 --rag-db 与模型后开始记录。">暂无检索数据</EmptyState>
  </div>
</template>
