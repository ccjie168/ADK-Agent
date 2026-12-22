<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { apiFetch, getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";

interface AgentInfo {
  name: string;
  description: string;
}

interface LogLine {
  who: "you" | "agent" | "system";
  text: string;
}

interface SseEvent {
  name: string;
  data: Record<string, unknown>;
}

interface RouteDecision {
  decision?: string;
  reason?: string;
  candidates?: { agent_ref?: { id?: string } | null }[];
  selected?: { agent_ref?: { id?: string } | null } | null;
  selector?: string;
  model_alias?: string | null;
}

interface FeedbackOutcome {
  utterance: string;
  decision: RouteDecision | null;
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

const auth = useAuthStore();
const route = useRoute();
const agents = ref<AgentInfo[]>([]);
const selectedAgent = ref("");
const message = ref("");
const log = ref<LogLine[]>([]);
const lastOutcome = ref<FeedbackOutcome | null>(null);
const feedbackKind = ref("negative_feedback");
const feedbackAgent = ref("");
const feedbackMsg = ref("");
const denied = computed(() => !auth.hasCapability("chat.run"));

function parseEvent(block: string): SseEvent {
  const out: SseEvent = { name: "", data: {} };
  for (const line of block.split("\n")) {
    if (line.startsWith("event: ")) out.name = line.slice(7);
    else if (line.startsWith("data: ")) out.data = JSON.parse(line.slice(6)) as Record<string, unknown>;
  }
  return out;
}

async function submitFeedback() {
  const outcome = lastOutcome.value;
  if (!outcome?.utterance.trim()) return;
  const body: Record<string, unknown> = {
    utterance: outcome.utterance,
    kind: feedbackKind.value,
    source: "console_chat",
  };
  if (outcome.decision) body.decision_snapshot = outcome.decision;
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

async function send() {
  const text = message.value.trim();
  if (!text) return;
  message.value = "";
  log.value.push({ who: "you", text });

  const payload = selectedAgent.value
    ? { agent: selectedAgent.value, message: text }
    : { message: text };
  const response = await apiFetch("/api/chat/stream", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const data = (await response.json()) as { error?: string; decision?: RouteDecision };
    const candidates = (data.decision?.candidates ?? [])
      .map((item) => item.agent_ref?.id)
      .filter((name): name is string => Boolean(name));
    const suffix = candidates.length ? `: ${candidates.join(", ")}` : "";
    log.value.push({
      who: "system",
      text: `${data.error ?? `error ${response.status}`}${suffix}`,
    });
    lastOutcome.value = { utterance: text, decision: data.decision ?? null };
    resetFeedbackForm();
    return;
  }

  const reader = response.body?.getReader();
  if (!reader) return;
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index: number;
    while ((index = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      const event = parseEvent(block);
      if (event.name === "done") {
        const done = event.data as { reply?: string; agent?: string };
        const reply = String(done.reply ?? "(empty)");
        const agent = typeof done.agent === "string" ? done.agent : "";
        log.value.push({ who: "agent", text: agent ? `[${agent}] ${reply}` : reply });
        lastOutcome.value = { utterance: text, decision: null };
        resetFeedbackForm();
      } else if (event.name === "error") {
        const err = String((event.data as { error?: string }).error ?? "agent run failed");
        log.value.push({ who: "system", text: err });
        lastOutcome.value = { utterance: text, decision: null };
        resetFeedbackForm();
      }
    }
  }
}

onMounted(async () => {
  if (denied.value) return;
  try {
    agents.value = await getJson<AgentInfo[]>("/api/agents");
  } catch {
    agents.value = [];
  }
  const wantedAgent = typeof route.query.agent === "string" ? route.query.agent : "";
  if (wantedAgent && agents.value.some((agent) => agent.name === wantedAgent)) {
    selectedAgent.value = wantedAgent;
  }
  const wantedText = typeof route.query.text === "string" ? route.query.text : "";
  if (wantedText) message.value = wantedText;
});
</script>

<template>
  <div class="panel">
    <PageHeader title="聊天" description="与已加载的 Agent 对话（默认自动路由）" />
    <p v-if="denied" class="placeholder">无访问权限：需要 chat.run 能力，向管理员申请。</p>
    <template v-else>
      <div class="chat-log">
        <div v-for="(line, index) in log" :key="index" :class="['chat-line', line.who]">
          <span class="chat-who">{{ line.who }}</span>
          <span>{{ line.text }}</span>
        </div>
        <p v-if="log.length === 0" class="placeholder">开始对话…</p>
      </div>
      <section v-if="lastOutcome">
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
      <div class="row chat-composer">
        <select v-model="selectedAgent">
          <option value="">自动路由</option>
          <option v-for="agent in agents" :key="agent.name" :value="agent.name">
            {{ agent.name }}
          </option>
        </select>
        <input v-model="message" class="grow" placeholder="输入消息…" autocomplete="off" />
        <button class="primary" @click="send">发送</button>
      </div>
    </template>
  </div>
</template>
