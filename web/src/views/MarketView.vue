<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { apiFetch, getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface MarketEntry {
  id: string;
  kind: string;
  version: string;
  owner: string;
  summary: string;
  risk_level: string;
  data_classes: string[];
}

interface MarketCatalog {
  catalog_id: string;
  generated_at: string;
  entries: MarketEntry[];
}

const ERROR_TEXT: Record<string, string> = {
  market_not_configured: "市场未配置：启动参数需要 --market-catalog 与 --market-keys。",
  market_install_requires_file_store: "安装需要本地连接器目录：启动加 --connectors-dir。",
  market_untrusted: "目录签名不受信任，检查 --market-keys。",
  market_invalid: "目录或包校验失败，未写入任何内容。",
  market_unavailable: "目录不可用，无法读取。",
  market_mismatch: "包内容与目录声明不一致，已拒绝。",
  market_revoked: "该版本已被目录撤销，无法安装/升级。",
  market_unsafe: "包路径不安全，已拒绝。",
  market_limit: "包或目录超出大小限制，已拒绝。",
  forbidden: "无操作权限：需要 connectors.manage。",
  invalid_request: "请求无效，未执行安装。",
};

const auth = useAuthStore();
const catalog = ref<MarketCatalog | null>(null);
const error = ref("");
const message = ref("");
const installing = ref("");
const denied = computed(() => !auth.hasCapability("connectors.read"));
const canManage = computed(() => auth.hasCapability("connectors.manage"));

async function load() {
  if (denied.value) return;
  try {
    catalog.value = await getJson<MarketCatalog>("/api/market/catalog");
  } catch {
    error.value = "市场目录不可用：确认启动参数 --market-catalog 与 --market-keys。";
  }
}

async function install(entry: MarketEntry) {
  if (!canManage.value || installing.value) return;
  installing.value = entry.id;
  message.value = "";
  error.value = "";
  try {
    const response = await apiFetch("/api/market/install", {
      method: "POST",
      body: JSON.stringify({ id: entry.id, version: entry.version }),
    });
    if (!response.ok) {
      const body = (await response.json().catch(() => ({}))) as { error?: string };
      error.value = ERROR_TEXT[body.error ?? ""] ?? "安装失败，未写入任何内容。";
      return;
    }
    const installed = (await response.json()) as { connector_id: string; version: string };
    message.value = `已安装 ${installed.connector_id}@${installed.version}，连接器默认停用。`;
  } finally {
    installing.value = "";
  }
}

onMounted(load);
</script>

<template>
  <div class="panel">
    <PageHeader
      title="生态市场"
      description="浏览已签名的连接器目录，安装后默认停用，需在「连接器」页启用"
    />
    <p v-if="denied" class="placeholder">无访问权限：需要 connectors.read 能力，向管理员申请。</p>
    <p v-else-if="error" class="login-msg">{{ error }}</p>
    <p v-else-if="message" class="login-msg">{{ message }}</p>
    <EmptyState
      v-else-if="catalog && catalog.entries.length === 0"
      description="目录为空；维护者用 scripts/build_market.py 生成签名目录后再试。"
    >暂无条目</EmptyState>
    <div v-else-if="catalog" class="table-wrap">
      <p class="placeholder">
        目录 {{ catalog.catalog_id }}，生成于 {{ catalog.generated_at }}
      </p>
      <table class="data-table">
        <thead>
          <tr>
            <th>包</th>
            <th>类型</th>
            <th>版本</th>
            <th>风险</th>
            <th>说明</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in catalog.entries" :key="entry.id + '@' + entry.version">
            <td>{{ entry.id }}</td>
            <td>{{ entry.kind }}</td>
            <td>{{ entry.version }}</td>
            <td>{{ entry.risk_level }}</td>
            <td>{{ entry.summary }}</td>
            <td>
              <button
                v-if="entry.kind === 'connector' && canManage"
                class="primary"
                :disabled="installing !== ''"
                @click="install(entry)"
              >
                {{ installing === entry.id ? "安装中…" : "安装" }}
              </button>
              <span v-else-if="entry.kind !== 'connector'">需在 CLI 安装</span>
              <span v-else>需要 connectors.manage</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
