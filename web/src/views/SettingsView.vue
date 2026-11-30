<script setup lang="ts">
import { computed, inject } from "vue";
import pkg from "../../package.json";
import PageHeader from "../components/PageHeader.vue";
import { useAuthStore } from "../stores/auth";
import { THEME_KEY } from "../theme";

const auth = useAuthStore();
const { theme, setTheme } = inject(THEME_KEY)!;
const principal = computed(() => auth.principal);
const capabilities = computed(() => auth.capabilities);
const version = pkg.version;
</script>

<template>
  <div class="panel">
    <PageHeader title="设置" description="外观、身份与版本信息。" />

    <section class="settings-section">
      <h2>外观</h2>
      <div class="theme-choices">
        <button
          type="button"
          class="theme-choice"
          :aria-pressed="theme === 'light'"
          @click="setTheme('light')"
        >
          浅色
        </button>
        <button
          type="button"
          class="theme-choice"
          :aria-pressed="theme === 'dark'"
          @click="setTheme('dark')"
        >
          深色
        </button>
      </div>
    </section>

    <section class="settings-section">
      <h2>身份</h2>
      <dl v-if="principal" class="settings-grid">
        <div>
          <dt>租户</dt>
          <dd>{{ principal.tenant }}</dd>
        </div>
        <div>
          <dt>主体</dt>
          <dd>{{ principal.subject }}</dd>
        </div>
        <div>
          <dt>角色</dt>
          <dd>{{ principal.roles.join("、") || "—" }}</dd>
        </div>
      </dl>
      <p v-else class="placeholder">尚未获取身份信息。</p>
      <h3>能力（{{ capabilities.length }}）</h3>
      <ul class="capability-list">
        <li v-for="capability in capabilities" :key="capability">{{ capability }}</li>
      </ul>
    </section>

    <section class="settings-section">
      <h2>关于</h2>
      <p>ADK Console · Vue，版本 {{ version }}。</p>
    </section>
  </div>
</template>

<style scoped>
.settings-section {
  margin-bottom: 1.5rem;
}

.settings-section h2 {
  font-size: 0.9rem;
  letter-spacing: 0.04em;
  margin: 0 0 0.75rem;
  text-transform: uppercase;
  color: var(--text-muted);
}

.theme-choices {
  display: flex;
  gap: 0.75rem;
}

.theme-choice {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 0.5rem;
  color: var(--text);
  cursor: pointer;
  min-height: 44px;
  min-width: 6rem;
  padding: 0.5rem 1rem;
}

.theme-choice[aria-pressed="true"] {
  border-color: var(--accent);
  color: var(--accent);
}

.settings-grid {
  display: grid;
  gap: 0.75rem;
  grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
  margin: 0 0 1rem;
}

.settings-grid dt {
  color: var(--text-muted);
  font-size: 0.8rem;
}

.settings-grid dd {
  margin: 0.2rem 0 0;
}

.capability-list {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  list-style: none;
  margin: 0;
  padding: 0;
}

.capability-list li {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 999px;
  font-size: 0.8rem;
  padding: 0.2rem 0.6rem;
}
</style>
