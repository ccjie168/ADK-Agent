<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { apiFetch, getJson } from "../api/client";
import { useAuthStore } from "../stores/auth";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";

interface ConnectorSpec {
  connector_id: string;
  tenant?: string | null;
  kind: string;
  base_url: string;
  methods: string[];
  enabled: boolean;
}

const KINDS = ["http", "openapi", "mcp"];
const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"];

const auth = useAuthStore();
const connectors = ref<ConnectorSpec[]>([]);
const draft = ref({
  connector_id: "",
  tenant: "",
  kind: "http",
  base_url: "",
  path_prefixes: "/",
  auth_ref: "",
  timeout_seconds: 10,
});
const draftMethods = ref<string[]>(["GET"]);
const message = ref("");
const error = ref("");
const denied = computed(() => !auth.hasCapability("connectors.read"));
const canManage = computed(() => auth.hasCapability("connectors.manage"));

interface ExampleTool {
  tool_id: string;
  risk_level: string | null;
  data_classes: string[];
  write: boolean;
  requires_approval: boolean;
}

interface ConnectorExample {
  name: string;
  kind: string;
  connector_id: string;
  title: string;
  description: string;
  illustrative: boolean;
  importable: boolean;
  server: string | null;
  transport: string | null;
  risk_level: string | null;
  tools: ExampleTool[];
  note: string;
}

const examples = ref<ConnectorExample[]>([]);
const preview = ref<ConnectorExample | null>(null);
const previewTools = ref<ExampleTool[]>([]);
const previewing = ref("");
const exampleMessage = ref("");

async function loadExamples() {
  try {
    examples.value = await getJson<ConnectorExample[]>("/api/connector-examples");
  } catch {
    examples.value = [];
  }
}

async function previewExample(example: ConnectorExample) {
  previewing.value = example.name;
  exampleMessage.value = "";
  try {
    const response = await apiFetch("/api/connectors/import-openapi", {
      method: "POST",
      body: JSON.stringify({ example: example.name, dry_run: true }),
    });
    if (!response.ok) {
      exampleMessage.value = `预览失败: ${response.status}`;
      return;
    }
    const body = (await response.json()) as { tools: ExampleTool[] };
    preview.value = example;
    previewTools.value = body.tools;
  } catch {
    exampleMessage.value = "预览失败: 网络错误";
  } finally {
    previewing.value = "";
  }
}

async function importExample() {
  if (preview.value === null) return;
  try {
    const response = await apiFetch("/api/connectors/import-openapi", {
      method: "POST",
      body: JSON.stringify({ example: preview.value.name }),
    });
    if (response.ok) {
      exampleMessage.value = `已导入 ${preview.value.connector_id}`;
      preview.value = null;
      await reload();
      return;
    }
    const codes: Record<string, string> = {
      connector_conflict: "同名连接器已存在且定义不同",
      tool_id_conflict: "工具 ID 与其他连接器冲突",
    };
    const code = await errorCode(response);
    exampleMessage.value = `导入失败: ${codes[code] ?? response.status}`;
  } catch {
    exampleMessage.value = "导入失败: 网络错误";
  }
}

function tenantLabel(connector: ConnectorSpec): string {
  return connector.tenant ?? "global";
}

function methodsLabel(connector: ConnectorSpec): string {
  return connector.methods.join(", ");
}

function toggleMethod(method: string) {
  const index = draftMethods.value.indexOf(method);
  if (index >= 0) draftMethods.value.splice(index, 1);
  else draftMethods.value.push(method);
}

async function reload() {
  try {
    connectors.value = await getJson<ConnectorSpec[]>("/api/connectors");
  } catch {
    error.value = "连接器存储不可用：配置 --connectors-dir 或注册表连接器接口后刷新";
  }
}

async function register() {
  const prefixes = draft.value.path_prefixes
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  const body: Record<string, unknown> = {
    connector_id: draft.value.connector_id.trim(),
    kind: draft.value.kind,
    base_url: draft.value.base_url.trim(),
    methods: draftMethods.value,
    path_prefixes: prefixes.length ? prefixes : ["/"],
    timeout_seconds: Number(draft.value.timeout_seconds),
  };
  if (draft.value.tenant.trim()) body.tenant = draft.value.tenant.trim();
  if (draft.value.auth_ref.trim()) body.auth_ref = draft.value.auth_ref.trim();
  let response: Response;
  try {
    response = await apiFetch("/api/connectors", {
      method: "POST",
      body: JSON.stringify(body),
    });
  } catch {
    message.value = "注册失败: 网络错误";
    return;
  }
  if (response.ok) {
    message.value = `已注册 ${String(body.connector_id)}`;
    await reload();
    return;
  }
  const codes: Record<string, string> = {
    invalid_connector: "连接器定义无效",
    connector_conflict: "同名连接器已存在且定义不同",
    credential_unbound: "引用的凭据未绑定或已禁用",
  };
  const code = await errorCode(response);
  message.value = `注册失败: ${codes[code] ?? response.status}`;
}

async function errorCode(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { error?: string };
    return body.error ?? "";
  } catch {
    return "";
  }
}

async function disable(connector: ConnectorSpec) {
  let response: Response;
  try {
    response = await apiFetch(`/api/connectors/${encodeURIComponent(connector.connector_id)}/disable`, {
      method: "POST",
    });
  } catch {
    message.value = "禁用失败: 网络错误";
    return;
  }
  message.value = response.ok
    ? `已禁用 ${connector.connector_id}`
    : `禁用失败: ${response.status}`;
  await reload();
}

onMounted(async () => {
  if (denied.value) return;
  await reload();
  await loadExamples();
});
</script>

<template>
  <div class="panel">
    <PageHeader title="连接器" description="出站连接器与凭据引用" />
    <p v-if="denied" class="placeholder">无访问权限：需要 connectors.read 能力，向管理员申请。</p>
    <template v-else>
      <p v-if="message" class="login-msg">{{ message }}</p>
      <p v-if="error" class="login-msg">{{ error }}</p>
      <div v-if="connectors.length > 0" class="table-wrap">
  <table class="data-table">
        <thead>
          <tr>
            <th>连接器 ID</th>
            <th>租户</th>
            <th>类型</th>
            <th>Base URL</th>
            <th>方法</th>
            <th>启用</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="connector in connectors" :key="connector.connector_id">
            <td>{{ connector.connector_id }}</td>
            <td>{{ tenantLabel(connector) }}</td>
            <td>{{ connector.kind }}</td>
            <td>{{ connector.base_url }}</td>
            <td>{{ methodsLabel(connector) }}</td>
            <td>{{ connector.enabled ? "yes" : "no" }}</td>
            <td>
              <button
                v-if="canManage && connector.enabled"
                class="link"
                @click="disable(connector)"
              >
                禁用
              </button>
            </td>
          </tr>
                  </tbody>
        </table>
      </div>
      <EmptyState v-else-if="!error" description="连接器登记外部 API 的访问方式；用下方表单登记，或运行 adk-agent connectors register。">暂无连接器</EmptyState>

      <h2>内置示例</h2>
      <p class="muted">
        示例来自 examples/connectors；OpenAPI 可预览后导入，MCP 记录请按提示用 CLI 登记。
        标注“示意，非厂商认证”的文档需按官方规格核对后再用于生产。
      </p>
      <p v-if="exampleMessage" class="login-msg">{{ exampleMessage }}</p>
      <div v-if="examples.length > 0" class="capability-grid">
        <div v-for="example in examples" :key="example.name" class="panel">
          <strong>{{ example.title }}</strong>
          <span class="badge">{{ example.kind }}</span>
          <span v-if="example.illustrative" class="badge muted">示意，非厂商认证</span>
          <p class="muted">
            {{ example.connector_id }} · {{ example.tools.length }} 个工具
            <template v-if="example.transport"> · {{ example.transport }}</template>
          </p>
          <p v-if="example.kind === 'mcp'" class="muted">{{ example.note }}</p>
          <button
            v-if="example.importable && canManage"
            class="link"
            :disabled="previewing === example.name"
            @click="previewExample(example)"
          >
            预览
          </button>
        </div>
      </div>
      <div v-if="preview !== null">
        <h3>预览 {{ preview.connector_id }}</h3>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>工具</th>
                <th>风险</th>
                <th>数据分级</th>
                <th>写</th>
                <th>审批</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="tool in previewTools" :key="tool.tool_id">
                <td>{{ tool.tool_id }}</td>
                <td>{{ tool.risk_level }}</td>
                <td>{{ tool.data_classes.join(", ") }}</td>
                <td>{{ tool.write ? "yes" : "no" }}</td>
                <td>{{ tool.requires_approval ? "yes" : "no" }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="row">
          <button class="primary" @click="importExample">导入</button>
          <button class="link" @click="preview = null">取消</button>
        </div>
      </div>

      <template v-if="canManage && !error">
        <h2>注册连接器</h2>
        <div class="row">
          <input v-model="draft.connector_id" class="grow" placeholder="连接器 ID" />
          <input v-model="draft.tenant" class="grow" placeholder="租户（留空为全局）" />
          <select v-model="draft.kind">
            <option v-for="kind in KINDS" :key="kind" :value="kind">{{ kind }}</option>
          </select>
        </div>
        <div class="row">
          <input v-model="draft.base_url" class="grow" placeholder="https://api.example.com" />
          <input v-model="draft.path_prefixes" class="grow" placeholder="路径前缀，逗号分隔" />
        </div>
        <div class="row">
          <input v-model="draft.auth_ref" class="grow" placeholder="secret://tenant/name（可选）" />
          <input
            v-model.number="draft.timeout_seconds"
            class="grow"
            type="number"
            min="1"
            max="60"
            placeholder="超时秒"
          />
        </div>
        <div class="capability-grid">
          <label v-for="method in METHODS" :key="method">
            <input
              type="checkbox"
              :checked="draftMethods.includes(method)"
              @change="toggleMethod(method)"
            />
            <span>{{ method }}</span>
          </label>
        </div>
        <div class="row">
          <button class="primary" @click="register">注册</button>
        </div>
      </template>
    </template>
  </div>
</template>
