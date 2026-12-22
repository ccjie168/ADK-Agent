<script setup lang="ts">
import { computed, ref } from "vue";
import { apiFetch } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";

const auth = useAuthStore();
const kind = ref("terminology");
const payload = ref("");
const result = ref("");
const denied = computed(() => !auth.hasCapability("runs.read"));

async function runImport() {
  const raw = payload.value.trim();
  if (!raw) return;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    result.value = "invalid json";
    return;
  }
  const response = await apiFetch(`/api/import/${kind.value}`, {
    method: "POST",
    body: JSON.stringify(parsed),
  });
  const data = (await response.json()) as { error?: string };
  result.value = response.ok
    ? JSON.stringify(data)
    : `import failed (${response.status}): ${data.error ?? "error"}`;
}
</script>

<template>
  <div class="panel">
    <PageHeader title="导入" description="导入术语表、能力绑定或 Agent 清单" />
    <p v-if="denied" class="placeholder">无访问权限：需要 runs.read 能力，向管理员申请。</p>
    <template v-else>
      <div class="row">
        <select v-model="kind">
          <option value="terminology">术语表</option>
          <option value="bindings">能力绑定</option>
          <option value="agent">Agent 定义</option>
        </select>
        <input
          v-model="payload"
          class="grow"
          placeholder="粘贴 JSON（ConceptScheme、CapabilityBinding 数组或 manifest）"
          autocomplete="off"
        />
        <button class="primary" @click="runImport">Import</button>
      </div>
      <pre v-if="result" class="policy-view">{{ result }}</pre>
    </template>
  </div>
</template>
