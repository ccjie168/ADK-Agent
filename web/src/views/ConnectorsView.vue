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

const KINDS = ["http", "openapi"];
const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"];
const MCP_RISK_LEVELS = ["L1", "L2", "L3", "L4"];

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

interface ExampleFields {
  connector_id: string;
  tenant: string | null;
  mcp_transport: string | null;
  base_url: string;
  mcp_command: string | null;
  mcp_args: string[];
  data_classes: string[];
  risk_level: string | null;
  auth_ref: string | null;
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
  fields: ExampleFields | null;
}

interface McpConfig {
  stdio_enabled: boolean;
  allowed_commands: string[];
  risk_floor: string;
}

const examples = ref<ConnectorExample[]>([]);
const preview = ref<ConnectorExample | null>(null);
const previewTools = ref<ExampleTool[]>([]);
const previewing = ref("");
const exampleMessage = ref("");

const mcpConfig = ref<McpConfig>({
  stdio_enabled: false,
  allowed_commands: [],
  risk_floor: "L3",
});
const mcpDraft = ref({
  connector_id: "",
  tenant: "",
  transport: "http",
  base_url: "",
  mcp_command: "",
  mcp_args: "",
  data_classes: "",
  risk_level: "L2",
  auth_ref: "",
  timeout_seconds: 10,
});
const mcpConfirmed = ref(false);
const mcpMessage = ref("");

const mcpCommandAllowed = computed(() => {
  const command = mcpDraft.value.mcp_command.trim();
  return (
    mcpConfig.value.stdio_enabled &&
    command !== "" &&
    mcpConfig.value.allowed_commands.includes(command)
  );
});

const mcpSubmitBlocked = computed(
  () =>
    mcpDraft.value.transport === "stdio" && (!mcpCommandAllowed.value || !mcpConfirmed.value),
);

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

async function loadMcpConfig() {
  try {
    mcpConfig.value = await getJson<McpConfig>("/api/connectors/mcp-config");
  } catch {
    mcpConfig.value = { stdio_enabled: false, allowed_commands: [], risk_floor: "L3" };
  }
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function examplePrefillable(example: ConnectorExample): boolean {
  if (example.fields === null) return false;
  if (example.fields.mcp_transport === "stdio") {
    const command = example.fields.mcp_command ?? "";
    return (
      mcpConfig.value.stdio_enabled && command !== "" && mcpConfig.value.allowed_commands.includes(command)
    );
  }
  return true;
}

function useMcpExample(example: ConnectorExample) {
  if (example.fields === null) return;
  const fields = example.fields;
  mcpDraft.value = {
    connector_id: fields.connector_id,
    tenant: fields.tenant ?? "",
    transport: fields.mcp_transport ?? "http",
    base_url: fields.base_url,
    mcp_command: fields.mcp_command ?? "",
    mcp_args: (fields.mcp_args ?? []).join(","),
    data_classes: (fields.data_classes ?? []).join(","),
    risk_level: fields.risk_level ?? "L2",
    auth_ref: fields.auth_ref ?? "",
    timeout_seconds: 10,
  };
  mcpConfirmed.value = false;
  mcpMessage.value = `已填入示例 ${example.title}`;
}

async function registerMcp() {
  mcpMessage.value = "";
  const transport = mcpDraft.value.transport;
  if (transport === "stdio") {
    if (!mcpCommandAllowed.value) {
      mcpMessage.value =
        "stdio 命令未放行：控制台需加 --allow-mcp-stdio，并把命令加入 --mcp-allow-command";
      return;
    }
    if (!mcpConfirmed.value) {
      mcpMessage.value = "请先确认这会在工具网关启动时执行本地代码";
      return;
    }
  }
  const body: Record<string, unknown> = {
    connector_id: mcpDraft.value.connector_id.trim(),
    kind: "mcp",
    mcp_transport: transport,
    base_url: mcpDraft.value.base_url.trim(),
    data_classes: splitList(mcpDraft.value.data_classes),
    timeout_seconds: Number(mcpDraft.value.timeout_seconds),
  };
  if (mcpDraft.value.tenant.trim()) body.tenant = mcpDraft.value.tenant.trim();
  if (mcpDraft.value.auth_ref.trim()) body.auth_ref = mcpDraft.value.auth_ref.trim();
  if (transport === "stdio") {
    body.mcp_command = mcpDraft.value.mcp_command.trim();
    body.mcp_args = splitList(mcpDraft.value.mcp_args);
    body.risk_level = "L3";
    body.confirm_stdio = true;
  } else {
    body.risk_level = mcpDraft.value.risk_level;
  }
  let response: Response;
  try {
    response = await apiFetch("/api/connectors", {
      method: "POST",
      body: JSON.stringify(body),
    });
  } catch {
    mcpMessage.value = "注册失败: 网络错误";
    return;
  }
  if (response.ok) {
    mcpMessage.value = `已注册 ${String(body.connector_id)}`;
    await reload();
    return;
  }
  const codes: Record<string, string> = {
    invalid_connector: "连接器定义无效",
    mcp_stdio_disabled: "控制台未开启 --allow-mcp-stdio",
    mcp_command_not_allowed: "命令不在 --mcp-allow-command 白名单",
    mcp_stdio_risk_floor: "stdio 风险必须为 L3",
    confirmation_required: "缺少 stdio 确认",
    credential_unbound: "引用的凭据未绑定或已禁用",
  };
  const code = await errorCode(response);
  mcpMessage.value = `注册失败: ${codes[code] ?? response.status}`;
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
  if (canManage.value) await loadMcpConfig();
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
        示例来自 examples/connectors；OpenAPI 可预览后导入，MCP 示例可填入下方表单。
        无法放行的 MCP 记录请按提示用 CLI 登记。标注“示意，非厂商认证”的文档需按官方
        规格核对后再用于生产。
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
          <button
            v-if="example.kind === 'mcp' && canManage && examplePrefillable(example)"
            class="link"
            @click="useMcpExample(example)"
          >
            填入表单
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

        <h2>注册 MCP 连接器</h2>
        <p class="muted">
          HTTP MCP 直接登记；stdio 等同本地代码执行，控制台需以
          <code>--allow-mcp-stdio</code> 启动，且命令在
          <code>--mcp-allow-command</code> 白名单中。登记只写记录，不启动 MCP 服务。
        </p>
        <p v-if="mcpMessage" class="login-msg">{{ mcpMessage }}</p>
        <div class="row">
          <input v-model="mcpDraft.connector_id" class="grow" placeholder="连接器 ID" />
          <input v-model="mcpDraft.tenant" class="grow" placeholder="租户（留空为全局）" />
          <select v-model="mcpDraft.transport">
            <option value="http">http</option>
            <option value="stdio">stdio</option>
          </select>
        </div>
        <div class="row">
          <input
            v-model="mcpDraft.base_url"
            class="grow"
            :placeholder="
              mcpDraft.transport === 'stdio' ? 'stdio://files' : 'https://mcp.example.com/mcp'
            "
          />
          <input v-model="mcpDraft.data_classes" class="grow" placeholder="数据分级，逗号分隔" />
        </div>
        <div class="row">
          <input v-model="mcpDraft.auth_ref" class="grow" placeholder="secret://tenant/name（可选）" />
          <input
            v-model.number="mcpDraft.timeout_seconds"
            class="grow"
            type="number"
            min="1"
            max="60"
            placeholder="超时秒"
          />
        </div>
        <template v-if="mcpDraft.transport === 'stdio'">
          <div class="row">
            <input
              v-model="mcpDraft.mcp_command"
              class="grow"
              placeholder="可执行文件，例如 npx"
              :disabled="!mcpConfig.stdio_enabled"
            />
          </div>
          <div class="row">
            <input
              v-model="mcpDraft.mcp_args"
              class="grow"
              placeholder="参数，逗号分隔"
              :disabled="!mcpConfig.stdio_enabled"
            />
          </div>
          <p class="muted">将执行 {{ mcpDraft.mcp_command || "(未填写)" }} {{ mcpDraft.mcp_args }}</p>
          <p class="muted">
            stdio 固定登记为 L3（需要审批）。
            <template v-if="!mcpConfig.stdio_enabled">
              当前控制台未开启 stdio 登记，请用 --allow-mcp-stdio 启动。
            </template>
            <template v-else-if="mcpDraft.mcp_command && !mcpCommandAllowed">
              命令 {{ mcpDraft.mcp_command }} 不在 --mcp-allow-command 白名单（{{
                mcpConfig.allowed_commands.join(", ") || "空"
              }}）。
            </template>
          </p>
          <label class="row">
            <input v-model="mcpConfirmed" type="checkbox" :disabled="!mcpConfig.stdio_enabled" />
            <span>这会在工具网关启动时执行本地代码</span>
          </label>
        </template>
        <div v-else class="row">
          <select v-model="mcpDraft.risk_level">
            <option v-for="level in MCP_RISK_LEVELS" :key="level" :value="level">{{ level }}</option>
          </select>
        </div>
        <div class="row">
          <button class="primary" :disabled="mcpSubmitBlocked" @click="registerMcp">
            注册 MCP
          </button>
        </div>
      </template>
    </template>
  </div>
</template>
