<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { apiFetch, getJson } from "../api/client";
import { useLiveRefresh } from "../composables/useLiveRefresh";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface ConceptScheme {
  scheme_id: string;
  concepts: unknown[];
}

interface AgentRef {
  id?: string;
  version?: string;
}

interface Binding {
  capability_id: string;
  concept_id: string;
  tool_id: string;
  agent_ref?: AgentRef | null;
  data_classes?: string[] | null;
  required_capability?: string | null;
}

interface RouteCandidate {
  capability_id: string;
  concept_id: string;
  tool_id: string;
  agent_ref?: AgentRef | null;
  matched_label: string;
  score: number;
  reason: string;
}

interface RouteDecision {
  decision: string;
  candidates?: RouteCandidate[];
  selected?: RouteCandidate | null;
  reason: string;
  selector?: string;
  model_alias?: string | null;
}

interface FeedbackSignal {
  signal_id: string;
  utterance: string;
  kind: string;
  source: string;
  chosen_agent?: string | null;
  expected_agent?: string | null;
  review_status?: string;
  created_at?: string;
}

interface Suggestion {
  suggestion_id: string;
  kind: string;
  status: string;
  payload?: Record<string, unknown>;
  evidence_signal_ids?: string[];
  created_at?: string;
}

interface RoutingConfig {
  selector: string;
}

const auth = useAuthStore();
const schemes = ref<ConceptScheme[]>([]);
const bindings = ref<Binding[]>([]);
const config = ref<RoutingConfig>({ selector: "off" });
const selectorDraft = ref("off");
const selectorDirty = ref(false);
const feedback = ref<FeedbackSignal[]>([]);
const suggestions = ref<Suggestion[]>([]);
const error = ref("");
const bindingsJson = ref("");
const bindingsMsg = ref("");
const replayText = ref("");
const replaySchemeId = ref("");
const replayDecision = ref<RouteDecision | null>(null);
const replayMsg = ref("");
const reviewNote = ref("");
const reviewMsg = ref("");
const configMsg = ref("");
const denied = computed(() => !auth.hasCapability("ops.read"));
const canWrite = computed(() => auth.hasCapability("semantics.write"));

const REPLAY_EXAMPLES = [
  { label: "订单查询", text: "帮我查订单物流" },
  { label: "歧义澄清", text: "我要查订单和退款" },
  { label: "无命中", text: "今天天气怎么样" },
];

const BINDING_EXAMPLE = `[
  {
    "capability_id": "support.order",
    "concept_id": "support_order",
    "tool_id": "lookup_order",
    "agent_ref": {
      "id": "order-agent",
      "version": "1.0.0",
      "digest": "sha256:..."
    },
    "data_classes": ["public", "internal"],
    "required_capability": null
  }
]`;

function useReplayExample(example: string) {
  replayText.value = example;
}

function schemeLabel(scheme: ConceptScheme): string {
  return `${scheme.scheme_id} (${scheme.concepts.length} 概念)`;
}

function agentLabel(binding: Binding): string {
  if (!binding.agent_ref?.id) return "-";
  return binding.agent_ref.version
    ? `${binding.agent_ref.id}@${binding.agent_ref.version}`
    : binding.agent_ref.id;
}

function payloadLabel(item: Suggestion): string {
  return JSON.stringify(item.payload ?? {});
}

async function errorCode(response: Response): Promise<string> {
  try {
    const data = (await response.json()) as { error?: string };
    return data.error ?? `error ${response.status}`;
  } catch {
    return `error ${response.status}`;
  }
}

async function loadSemantics() {
  try {
    schemes.value = await getJson<ConceptScheme[]>("/api/semantics");
    error.value = "";
    if (!replaySchemeId.value && schemes.value.length > 0) {
      replaySchemeId.value = schemes.value[0].scheme_id;
    }
  } catch {
    error.value = "术语表存储不可用：配置语义层存储后刷新";
  }
}

async function loadBindings() {
  const response = await apiFetch("/api/bindings");
  if (response.ok) {
    bindings.value = (await response.json()) as Binding[];
    if (bindingsMsg.value !== "绑定已导入") bindingsMsg.value = "";
  } else {
    bindings.value = [];
    bindingsMsg.value = `能力绑定不可用：${await errorCode(response)}`;
  }
}

async function loadConfig() {
  const response = await apiFetch("/api/routing/config");
  if (response.ok) {
    config.value = (await response.json()) as RoutingConfig;
    if (!selectorDirty.value) {
      selectorDraft.value = config.value.selector;
      if (configMsg.value !== "路由设置已保存") configMsg.value = "";
    } else if (configMsg.value === "路由设置已保存") {
      configMsg.value = "";
    }
  } else {
    configMsg.value = `路由配置不可用：${await errorCode(response)}`;
  }
}

function markSelectorDirty() {
  selectorDirty.value = true;
  if (configMsg.value === "路由设置已保存") configMsg.value = "";
}

async function loadReview() {
  if (!canWrite.value) {
    feedback.value = [];
    suggestions.value = [];
    return;
  }
  try {
    feedback.value = await getJson<FeedbackSignal[]>("/api/routing/feedback");
  } catch {
    feedback.value = [];
  }
  try {
    suggestions.value = await getJson<Suggestion[]>("/api/routing/suggestions");
  } catch {
    suggestions.value = [];
  }
}

async function refreshAll() {
  await loadSemantics();
  await loadBindings();
  await loadConfig();
  await loadReview();
}

async function importBindings() {
  const raw = bindingsJson.value.trim();
  if (!raw) return;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    bindingsMsg.value = "invalid json";
    return;
  }
  const response = await apiFetch("/api/import/bindings", {
    method: "POST",
    body: JSON.stringify(parsed),
  });
  if (response.ok) {
    bindings.value = (await response.json()) as Binding[];
    bindingsJson.value = "";
    bindingsMsg.value = "绑定已导入";
  } else {
    bindingsMsg.value = `导入失败：${await errorCode(response)}`;
  }
}

async function runReplay() {
  if (!replayText.value.trim() || !replaySchemeId.value) return;
  const response = await apiFetch("/api/semantics/decide", {
    method: "POST",
    body: JSON.stringify({
      scheme_id: replaySchemeId.value,
      text: replayText.value,
    }),
  });
  if (response.ok) {
    replayDecision.value = (await response.json()) as RouteDecision;
    replayMsg.value = "";
  } else {
    replayDecision.value = null;
    replayMsg.value = `试算失败：${await errorCode(response)}`;
  }
}

async function aggregateSuggestions() {
  const response = await apiFetch("/api/routing/suggestions/aggregate", { method: "POST" });
  if (response.ok) {
    suggestions.value = (await response.json()) as Suggestion[];
    reviewMsg.value = "已聚合反馈生成建议";
    await loadReview();
  } else {
    reviewMsg.value = `聚合失败：${await errorCode(response)}`;
  }
}

async function decideSuggestion(suggestionId: string, decision: "accept" | "reject") {
  const body: { decision: string; note?: string } = { decision };
  if (reviewNote.value.trim()) body.note = reviewNote.value.trim();
  const response = await apiFetch(
    `/api/routing/suggestions/${encodeURIComponent(suggestionId)}/decide`,
    {
      method: "POST",
      body: JSON.stringify(body),
    },
  );
  if (response.ok) {
    reviewMsg.value = decision === "accept" ? "已接受建议" : "已拒绝建议";
    reviewNote.value = "";
    await loadReview();
  } else {
    reviewMsg.value = `审核失败：${await errorCode(response)}`;
  }
}

async function saveConfig() {
  const response = await apiFetch("/api/routing/config", {
    method: "PUT",
    body: JSON.stringify({ selector: selectorDraft.value }),
  });
  if (response.ok) {
    config.value = (await response.json()) as RoutingConfig;
    selectorDraft.value = config.value.selector;
    selectorDirty.value = false;
    configMsg.value = "路由设置已保存";
  } else {
    configMsg.value = `保存失败：${await errorCode(response)}`;
  }
}

onMounted(async () => {
  if (denied.value) return;
  await refreshAll();
});

useLiveRefresh(refreshAll, { enabled: () => auth.hasCapability("ops.read") });
</script>

<template>
  <div class="panel">
    <PageHeader title="语义层" description="术语表、能力绑定、路由试算、反馈审核与选择器设置" />
    <p v-if="denied" class="placeholder">无访问权限：需要 ops.read 能力，向管理员申请。</p>
    <template v-else>
      <section class="usage-guide">
        <h3>使用说明</h3>
        <p class="placeholder">
          语义层把自然语言意图转换为业务概念、能力与 Agent；按以下流程配置、使用与持续改进。
        </p>
        <p>
          <strong>流程：</strong>术语表 → 能力绑定 → 路由试算 → 对话/Ask AI 使用 → 反馈与建议人工审核 → 路由设置与评估
        </p>
        <ol>
          <li>
            <strong>术语表</strong>：定义业务概念与标签（首选/别名/隐藏词），是意图识别基础；本页只读
            查看，更新通过导入或审核建议写回。
          </li>
          <li>
            <strong>能力绑定</strong>：把概念绑定到工具和 Agent，声明 data_classes 与
            required_capability；导入为租户级原子替换，导入前确认 Agent 已加载。
          </li>
          <li>
            <strong>路由试算</strong>：选择术语表并输入需求，查看 decision、候选、score 与 reason；
            点击下方示例按钮只填充文本，仍需点“试算”。
          </li>
          <li>
            <strong>对话/Ask AI 使用</strong>：聊天默认自动路由；澄清或未路由时选择/纠正 Agent 或提交
            负反馈；Ask AI 显示 selector、model_alias 与回退标记。
          </li>
          <li>
            <strong>反馈与建议审核</strong>：反馈只生成待审核建议；只有人工接受后才写回术语表、能力
            绑定或评估集，拒绝保留记录与备注。
          </li>
          <li>
            <strong>路由设置与评估</strong>：selector 默认 off，clarify_only 仅在 clarify/none 调用
            封闭候选模型选择器；调整后用 route-eval 跑评估集，越界与回退率受门槛约束。
          </li>
        </ol>
        <p class="placeholder">
          权限：查看本页需要 ops.read；导入绑定、审核建议与修改路由设置需要 semantics.write。
        </p>
        <details>
          <summary>路由试算示例</summary>
          <div class="row">
            <button
              v-for="example in REPLAY_EXAMPLES"
              :key="example.text"
              class="secondary"
              @click="useReplayExample(example.text)"
            >
              {{ example.label }}：{{ example.text }}
            </button>
          </div>
        </details>
        <details>
          <summary>能力绑定 JSON 示例</summary>
          <pre class="policy-view">{{ BINDING_EXAMPLE }}</pre>
          <p class="placeholder">
            示例仅展示字段结构；实际导入前请确认 agent_ref.id 与当前已加载的 Agent 名称一致，
            tool_id 与概念/工具目录匹配。
          </p>
        </details>
      </section>
      <p v-if="error" class="login-msg">{{ error }}</p>
      <section>
        <h3>术语表</h3>
        <div class="metric-grid">
          <div v-for="scheme in schemes" :key="scheme.scheme_id" class="stat-card">
            <div class="stat-label">术语表</div>
            <div class="stat-value">{{ schemeLabel(scheme) }}</div>
          </div>
          <EmptyState
            v-if="schemes.length === 0"
            description="术语表用于检索与语义层；导入术语表后在此查看。"
          >暂无术语表</EmptyState>
        </div>
      </section>

      <section>
        <h3>能力绑定</h3>
        <p v-if="bindingsMsg" class="placeholder">{{ bindingsMsg }}</p>
        <div v-if="bindings.length" class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>capability_id</th>
                <th>concept_id</th>
                <th>tool_id</th>
                <th>agent_ref</th>
                <th>data_classes</th>
                <th>required_capability</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="binding in bindings" :key="binding.capability_id">
                <td>{{ binding.capability_id }}</td>
                <td>{{ binding.concept_id }}</td>
                <td>{{ binding.tool_id }}</td>
                <td>{{ agentLabel(binding) }}</td>
                <td>{{ (binding.data_classes ?? []).join(", ") || "-" }}</td>
                <td>{{ binding.required_capability ?? "-" }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <EmptyState
          v-else
          description="通过导入绑定数组建立概念、能力与 Agent 的映射。"
        >暂无能力绑定</EmptyState>
        <template v-if="canWrite">
          <textarea
            v-model="bindingsJson"
            class="policy-view"
            rows="4"
            placeholder="粘贴 CapabilityBinding 数组 JSON"
            aria-label="能力绑定 JSON"
          ></textarea>
          <div class="row">
            <button class="primary" @click="importBindings">导入绑定</button>
          </div>
        </template>
        <p v-else class="placeholder">需要 semantics.write 能力才能导入绑定。</p>
      </section>

      <section>
        <h3>路由试算</h3>
        <div class="row">
          <select v-model="replaySchemeId" aria-label="术语表">
            <option v-for="scheme in schemes" :key="scheme.scheme_id" :value="scheme.scheme_id">
              {{ scheme.scheme_id }}
            </option>
          </select>
          <input
            v-model="replayText"
            class="grow"
            placeholder="输入需求文本..."
            aria-label="路由试算文本"
            autocomplete="off"
          />
          <button class="primary" @click="runReplay">试算</button>
        </div>
        <p v-if="replayMsg" class="login-msg">{{ replayMsg }}</p>
        <template v-if="replayDecision">
          <p>
            决策：{{ replayDecision.decision }}；selector={{ replayDecision.selector ?? "deterministic" }}；
            model_alias={{ replayDecision.model_alias ?? "-" }}；原因：{{ replayDecision.reason }}
          </p>
          <div v-if="replayDecision.candidates?.length" class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>capability_id</th>
                  <th>agent</th>
                  <th>score</th>
                  <th>reason</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="candidate in replayDecision.candidates"
                  :key="candidate.capability_id"
                >
                  <td>{{ candidate.capability_id }}</td>
                  <td>{{ candidate.agent_ref?.id ?? "-" }}</td>
                  <td>{{ candidate.score }}</td>
                  <td>{{ candidate.reason }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </section>

      <section>
        <h3>反馈与建议</h3>
        <template v-if="canWrite">
          <div class="row">
            <button class="primary" @click="aggregateSuggestions">聚合建议</button>
            <input
              v-model="reviewNote"
              class="grow"
              placeholder="审核备注（可选）"
              aria-label="审核备注"
              autocomplete="off"
            />
          </div>
          <p v-if="reviewMsg" class="placeholder">{{ reviewMsg }}</p>
          <h4>反馈列表</h4>
          <div v-if="feedback.length" class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>kind</th>
                  <th>utterance</th>
                  <th>source</th>
                  <th>chosen_agent</th>
                  <th>expected_agent</th>
                  <th>status</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="signal in feedback" :key="signal.signal_id">
                  <td>{{ signal.kind }}</td>
                  <td>{{ signal.utterance }}</td>
                  <td>{{ signal.source }}</td>
                  <td>{{ signal.chosen_agent ?? "-" }}</td>
                  <td>{{ signal.expected_agent ?? "-" }}</td>
                  <td>{{ signal.review_status ?? "pending" }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <EmptyState v-else description="对话与 Ask AI 提交的反馈会在此处显示。"
            >暂无反馈</EmptyState
          >
          <h4>建议队列</h4>
          <div v-if="suggestions.length" class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>kind</th>
                  <th>status</th>
                  <th>payload</th>
                  <th>evidence</th>
                  <th>审核</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in suggestions" :key="item.suggestion_id">
                  <td>{{ item.kind }}</td>
                  <td>{{ item.status }}</td>
                  <td>{{ payloadLabel(item) }}</td>
                  <td>{{ (item.evidence_signal_ids ?? []).join(", ") }}</td>
                  <td>
                    <button
                      v-if="item.status === 'pending'"
                      class="primary"
                      @click="decideSuggestion(item.suggestion_id, 'accept')"
                    >
                      接受
                    </button>
                    <button
                      v-if="item.status === 'pending'"
                      class="secondary"
                      @click="decideSuggestion(item.suggestion_id, 'reject')"
                    >
                      拒绝
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <EmptyState v-else description="聚合反馈后生成待审核建议，采纳才会写回语义资产。"
            >暂无建议</EmptyState
          >
        </template>
        <p v-else class="placeholder">需要 semantics.write 能力才能查看与审核反馈建议。</p>
      </section>

      <section>
        <h3>路由设置</h3>
        <div class="row">
          <select
            v-model="selectorDraft"
            :disabled="!canWrite"
            aria-label="路由选择器"
            @change="markSelectorDirty"
          >
            <option value="off">off</option>
            <option value="clarify_only">clarify_only</option>
          </select>
          <button v-if="canWrite" class="primary" @click="saveConfig">保存路由设置</button>
        </div>
        <p v-if="configMsg" class="placeholder">{{ configMsg }}</p>
      </section>
    </template>
  </div>
</template>
