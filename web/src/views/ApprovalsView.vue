<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { apiFetch, getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface ApprovalRequest {
  request_id: string;
  run_id: string;
  trace_id: string;
  step_id: string;
  input?: string;
  principal?: { subject: string; tenant: string } | null;
  agent_ref?: { id: string } | null;
  reason?: string;
  requested_at?: string | null;
  expires_at?: string | null;
}

interface ExpiryLabel {
  text: string;
  soon: boolean;
}

const auth = useAuthStore();
const approvals = ref<ApprovalRequest[]>([]);
const reason = ref("");
const message = ref("");
const error = ref("");
const denied = computed(() => !auth.hasCapability("approvals.read"));
const canDecide = computed(() => auth.hasCapability("approvals.decide"));

function expiryLabel(value: string | null | undefined): ExpiryLabel {
  if (!value) return { text: "无截止时间", soon: false };
  const left = Date.parse(value) - Date.now();
  if (Number.isNaN(left)) return { text: value, soon: false };
  if (left <= 0) return { text: "已过期", soon: true };
  const minutes = Math.ceil(left / 60000);
  if (minutes < 60) return { text: `剩 ${minutes} 分钟`, soon: minutes <= 10 };
  const hours = Math.floor(minutes / 60);
  return { text: `剩 ${hours} 小时 ${minutes % 60} 分`, soon: false };
}

function requestedLabel(value: string | null | undefined): string {
  return String(value ?? "").replace("T", " ").slice(0, 19);
}

async function reload() {
  try {
    approvals.value = await getJson<ApprovalRequest[]>("/api/approvals");
  } catch {
    error.value = "审批存储未配置：用 --approval-dir 或 --approval-db 启用后刷新";
  }
}

async function decide(request: ApprovalRequest, approved: boolean) {
  let response: Response;
  try {
    response = await apiFetch(`/api/approvals/${encodeURIComponent(request.request_id)}`, {
      method: "POST",
      body: JSON.stringify({ approved, reason: reason.value }),
    });
  } catch {
    message.value = "决定失败：网络错误";
    return;
  }
  if (response.ok) {
    message.value = approved ? "已同意" : "已拒绝";
    reason.value = "";
    await reload();
    return;
  }
  const codes: Record<string, string> = {
    approval_not_found: "审批不存在",
    approval_unavailable: "审批存储不可用",
    tenant_forbidden: "租户不允许",
    policy_denied: "策略拒绝该决定",
    reason_required: "拒绝必须填写原因",
  };
  message.value = `决定失败：${codes[await errorCode(response)] ?? response.status}`;
}

async function deny(request: ApprovalRequest) {
  if (!reason.value.trim()) {
    message.value = "拒绝必须填写原因";
    return;
  }
  await decide(request, false);
}

async function errorCode(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { error?: string };
    return body.error ?? "";
  } catch {
    return "";
  }
}

onMounted(async () => {
  if (denied.value) return;
  await reload();
});
</script>

<template>
  <div class="panel">
    <PageHeader title="审批" description="谁发起、要做什么、为什么需要审批、批准后会发生什么" />
    <p v-if="denied" class="placeholder">无访问权限：需要 approvals.read 能力，向管理员申请。</p>
    <p v-else-if="error" class="login-msg">{{ error }}</p>
    <template v-else>
      <p v-if="message" class="login-msg">{{ message }}</p>
      <div v-if="canDecide" class="row">
        <input
          v-model="reason"
          class="grow"
          placeholder="拒绝时必须填写原因"
          autocomplete="off"
          aria-label="审批原因"
        />
      </div>
      <EmptyState
        v-if="approvals.length === 0"
        description="审批来自需要人工确认的工具调用与计划步骤；可在「策略」页调整风险分级与阈值。"
      >
        没有待决审批
      </EmptyState>
      <div v-else class="table-wrap">
      <div class="approval-list">
        <article
          v-for="request in approvals"
          :key="request.request_id"
          class="approval-card"
        >
          <header class="approval-head">
            <h3>{{ request.step_id }}</h3>
            <span :class="['expiry', { soon: expiryLabel(request.expires_at).soon }]">
              {{ expiryLabel(request.expires_at).text }}
            </span>
          </header>
          <dl>
            <dt>谁发起</dt>
            <dd>{{ request.principal?.subject ?? "—" }}</dd>
            <dt>要做什么</dt>
            <dd>{{ request.step_id }} · {{ request.input || "—" }}</dd>
            <dt>为什么需要审批</dt>
            <dd>{{ request.reason || "该步骤被标记为需要人工确认" }}</dd>
            <dt>批准后会发生什么</dt>
            <dd>按该步骤继续执行，并写入审计记录。</dd>
          </dl>
          <details>
            <summary>技术信息</summary>
            <p>request_id: {{ request.request_id }}</p>
            <p>run_id: {{ request.run_id }}</p>
            <p>trace_id: {{ request.trace_id }}</p>
            <p>提交时间: {{ requestedLabel(request.requested_at) }}</p>
          </details>
          <div v-if="canDecide" class="row">
            <button class="primary" @click="decide(request, true)">同意</button>
            <button class="secondary" @click="deny(request)">拒绝</button>
          </div>
        </article>
      </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.approval-list {
  display: grid;
  gap: 12px;
}

.approval-card {
  padding: 16px;
  border: 1px solid var(--border, #e5e5e5);
  border-radius: 8px;
}

.approval-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.approval-head h3 {
  margin: 0;
}

dl {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 4px 12px;
}

dt {
  color: var(--text-subtle, #666);
}

dd {
  margin: 0;
}

summary {
  cursor: pointer;
  margin-top: 8px;
  color: var(--text-subtle, #666);
}
</style>
