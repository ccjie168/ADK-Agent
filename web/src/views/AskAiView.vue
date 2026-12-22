<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { apiFetch, getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";

interface AgentInfo {
  name: string;
  description?: string;
}

interface AskDecision {
  decision?: string;
  reason?: string;
  selected?: { agent_ref?: { id?: string } | null } | null;
  candidates?: { agent_ref?: { id?: string } | null }[];
  selector?: string;
  model_alias?: string | null;
}

interface AskResponse {
  error?: string;
  decision?: AskDecision;
  selector_fallback?: boolean;
}

const FEEDBACK_KINDS = [
  { value: "clarify_choice", label: "澄清选择" },
  { value: "user_correction", label: "纠正路由" },
  { value: "negative_feedback", label: "负反馈" },
];

function resetFeedbackForm() {
  feedbackKind.value = "negative_feedback";
  feedbackAgent.value = "";
  feedbackMsg.value = "";
}

function syncFeedbackKind() {
  if (feedbackKind.value === "negative_feedback") feedbackAgent.value = "";
}

function describeDecision(data: AskResponse): string {
  const decision = data.decision;
  if (!decision?.decision) return "无路由结果";
  const selector = decision.selector ?? "deterministic";
  const alias = decision.model_alias ? `，model_alias=${decision.model_alias}` : "";
  const fallback = data.selector_fallback ? "，已回退确定性结果" : "";
  const mode = `；selector=${selector}${alias}${fallback}`;
  if (decision.decision === "single") {
    return `路由到 ${decision.selected?.agent_ref?.id ?? "unknown"}（single${mode}）`;
  }
  if (decision.decision === "clarify") {
    const names = (decision.candidates ?? [])
      .map((item) => item.agent_ref?.id)
      .filter((name): name is string => Boolean(name));
    return `需要澄清：${names.join(", ")}（${mode.slice(1)}）`;
  }
  return `未路由：${decision.decision}${decision.reason ? `（${decision.reason}）` : ""}${mode}`;
}

const auth = useAuthStore();
const route = useRoute();
const text = ref("");
const result = ref("");
const input = ref<HTMLInputElement | null>(null);
const agents = ref<AgentInfo[]>([]);
const lastDecision = ref<AskDecision | null>(null);
const lastUtterance = ref("");
const feedbackKind = ref("negative_feedback");
const feedbackAgent = ref("");
const feedbackMsg = ref("");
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

onMounted(async () => {
  applyQuery();
  try {
    agents.value = await getJson<AgentInfo[]>("/api/agents");
  } catch {
    agents.value = [];
  }
});
watch(() => route.query.q, applyQuery);

async function runAskAi() {
  if (!text.value.trim()) return;
  const utterance = text.value;
  const response = await apiFetch("/api/ask-ai", {
    method: "POST",
    body: JSON.stringify({ text: utterance, bindings: [] }),
  });
  const data = (await response.json()) as AskResponse;
  if (response.ok) {
    lastDecision.value = data.decision ?? null;
    lastUtterance.value = utterance;
    resetFeedbackForm();
    result.value = `${describeDecision(data)}\n${JSON.stringify(data, null, 2)}`;
  } else {
    lastDecision.value = data.decision ?? null;
    lastUtterance.value = utterance;
    resetFeedbackForm();
    result.value = `ask failed (${response.status}): ${data.error ?? "error"}`;
  }
}

async function submitFeedback() {
  if (!lastUtterance.value.trim()) return;
  const body: Record<string, unknown> = {
    utterance: lastUtterance.value,
    kind: feedbackKind.value,
    source: "ask_ai",
  };
  if (lastDecision.value) body.decision_snapshot = lastDecision.value;
  if (feedbackKind.value === "clarify_choice" && feedbackAgent.value) {
    body.chosen_agent = feedbackAgent.value;
  }
  if (feedbackKind.value === "user_correction" && feedbackAgent.value) {
    body.expected_agent = feedbackAgent.value;
  }
  const response = await apiFetch("/api/routing/feedback", {
    method: "POST",
    body: JSON.stringify(body),
  });
  if (response.ok) {
    feedbackKind.value = "negative_feedback";
    feedbackAgent.value = "";
    feedbackMsg.value = "反馈已提交";
  } else {
    const data = (await response.json()) as { error?: string };
    feedbackMsg.value = `反馈失败：${data.error ?? response.status}`;
  }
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
      <section v-if="lastUtterance">
        <h3>反馈</h3>
        <div class="row">
          <select v-model="feedbackKind" aria-label="反馈类型" @change="syncFeedbackKind">
            <option v-for="item in FEEDBACK_KINDS" :key="item.value" :value="item.value">
              {{ item.label }}
            </option>
          </select>
          <select
            v-model="feedbackAgent"
            aria-label="选择正确 Agent"
            :disabled="feedbackKind === 'negative_feedback'"
          >
            <option value="">不指定 Agent</option>
            <option v-for="agent in agents" :key="agent.name" :value="agent.name">
              {{ agent.name }}
            </option>
          </select>
          <button class="secondary" @click="submitFeedback">提交反馈</button>
        </div>
        <p v-if="feedbackMsg" class="placeholder">{{ feedbackMsg }}</p>
      </section>
    </template>
  </div>
</template>
