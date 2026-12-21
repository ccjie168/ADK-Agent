<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { apiFetch } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";

interface AskDecision {
  decision?: string;
  reason?: string;
  selected?: { agent_ref?: { id?: string } | null } | null;
  candidates?: { agent_ref?: { id?: string } | null }[];
}

interface AskResponse {
  error?: string;
  decision?: AskDecision;
}

function describeDecision(data: AskResponse): string {
  const decision = data.decision;
  if (!decision?.decision) return "无路由结果";
  if (decision.decision === "single") {
    return `路由到 ${decision.selected?.agent_ref?.id ?? "unknown"}（single）`;
  }
  if (decision.decision === "clarify") {
    const names = (decision.candidates ?? [])
      .map((item) => item.agent_ref?.id)
      .filter((name): name is string => Boolean(name));
    return `需要澄清：${names.join(", ")}`;
  }
  return `未路由：${decision.decision}${decision.reason ? `（${decision.reason}）` : ""}`;
}

const auth = useAuthStore();
const route = useRoute();
const text = ref("");
const result = ref("");
const input = ref<HTMLInputElement | null>(null);
const denied = computed(() => !auth.hasCapability("chat.run"));

function focusInput() {
  void nextTick(() => input.value?.focus());
}

function applyQuery() {
  const raw = route.query.q;
  const value = Array.isArray(raw) ? raw[0] : raw;
  if (typeof value === "string" && value.trim()) {
    text.value = value;
  }
  focusInput();
}

onMounted(applyQuery);
watch(() => route.query.q, applyQuery);

async function runAskAi() {
  if (!text.value.trim()) return;
  const response = await apiFetch("/api/ask-ai", {
    method: "POST",
    body: JSON.stringify({ text: text.value, bindings: [] }),
  });
  const data = (await response.json()) as AskResponse;
  result.value = response.ok
    ? `${describeDecision(data)}\n${JSON.stringify(data, null, 2)}`
    : `ask failed (${response.status}): ${data.error ?? "error"}`;
}
</script>

<template>
  <div class="panel">
    <PageHeader title="Ask AI" description="用术语表做确定性路由与治理判定" />
    <p v-if="denied" class="placeholder">无访问权限：需要 chat.run 能力，向管理员申请。</p>
    <template v-else>
      <div class="row">
        <input
          ref="input"
          v-model="text"
          class="grow"
          placeholder="用自然语言描述需求..."
          aria-label="Ask AI 问题"
          autocomplete="off"
        />
        <button class="primary" @click="runAskAi">Ask</button>
      </div>
      <pre v-if="result" class="policy-view">{{ result }}</pre>
    </template>
  </div>
</template>
