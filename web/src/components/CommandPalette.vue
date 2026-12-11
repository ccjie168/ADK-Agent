<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";
import NavIcon from "./NavIcon.vue";
import { NAV_GROUPS, type NavItem } from "../nav";
import { useAuthStore } from "../stores/auth";

type PaletteEntry =
  | { kind: "page"; item: NavItem }
  | { kind: "ask"; query: string };

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ close: [] }>();

const router = useRouter();
const auth = useAuthStore();
const query = ref("");
const active = ref(0);
const input = ref<HTMLInputElement | null>(null);
let returnFocus: HTMLElement | null = null;

const entries = computed<NavItem[]>(() => {
  const items: NavItem[] = [];
  for (const group of NAV_GROUPS) {
    for (const section of group.sections) {
      for (const item of section.items) {
        if (item.external) continue;
        if (item.capabilities && !item.capabilities.some((cap) => auth.hasCapability(cap))) {
          continue;
        }
        items.push(item);
      }
    }
  }
  return items;
});

const pageResults = computed<NavItem[]>(() => {
  const needle = query.value.trim().toLowerCase();
  if (!needle) return entries.value;
  return entries.value.filter(
    (item) =>
      item.label.toLowerCase().includes(needle) || item.to.toLowerCase().includes(needle),
  );
});

// Free text always gets an Ask AI fallback; when no page matches it is the only
// result and Enter routes the whole query to /ask-ai?q=.
const results = computed<PaletteEntry[]>(() => {
  const items: PaletteEntry[] = pageResults.value.map((item) => ({ kind: "page", item }));
  const needle = query.value.trim();
  if (needle) {
    items.push({ kind: "ask", query: needle });
  }
  return items;
});

watch(results, () => {
  active.value = 0;
});

function lockScroll(locked: boolean) {
  if (typeof document === "undefined") return;
  document.body.style.overflow = locked ? "hidden" : "";
}

watch(
  () => props.open,
  async (open) => {
    lockScroll(open);
    if (!open) {
      returnFocus?.focus();
      returnFocus = null;
      return;
    }
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    query.value = "";
    active.value = 0;
    await nextTick();
    input.value?.focus();
  },
);

onBeforeUnmount(() => {
  lockScroll(false);
});

function move(delta: number) {
  const count = results.value.length;
  if (!count) return;
  active.value = (active.value + delta + count) % count;
}

function choose(index: number = active.value) {
  const entry = results.value[index];
  if (!entry) return;
  if (entry.kind === "ask") {
    void router.push({ path: "/ask-ai", query: { q: entry.query } });
  } else {
    void router.push(entry.item.to);
  }
  emit("close");
}

function entryKey(entry: PaletteEntry): string {
  return entry.kind === "ask" ? "ask" : entry.item.to;
}

function onKey(event: KeyboardEvent) {
  if (event.key === "ArrowDown") {
    event.preventDefault();
    move(1);
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    move(-1);
  } else if (event.key === "Enter") {
    event.preventDefault();
    choose();
  } else if (event.key === "Escape") {
    event.preventDefault();
    emit("close");
  } else if (event.key === "Tab") {
    event.preventDefault();
  }
}
</script>

<template>
  <div v-if="open" class="palette-scrim" @click.self="emit('close')">
    <div class="palette" role="dialog" aria-modal="true" aria-label="命令面板">
      <input
        ref="input"
        v-model="query"
        class="palette-input"
        type="text"
        placeholder="跳转到页面，或输入问题后按 Enter 问 AI"
        aria-label="跳转到页面"
        aria-controls="palette-list"
        :aria-activedescendant="results.length ? `palette-item-${active}` : undefined"
        @keydown="onKey"
      />
      <ul id="palette-list" class="palette-list" role="listbox" aria-label="页面">
        <li
          v-for="(entry, index) in results"
          :id="`palette-item-${index}`"
          :key="entryKey(entry)"
          role="option"
          :aria-selected="index === active"
          :class="{ active: index === active }"
          @mousemove="active = index"
          @click="choose(index)"
        >
          <template v-if="entry.kind === 'ask'">
            <NavIcon name="sparkles" />
            <span>问 AI：{{ entry.query }}</span>
            <span class="palette-path">/ask-ai</span>
          </template>
          <template v-else>
            <NavIcon :name="entry.item.icon" />
            <span>{{ entry.item.label }}</span>
            <span class="palette-path">{{ entry.item.to }}</span>
          </template>
        </li>
      </ul>
      <p v-if="!results.length" class="palette-empty">没有匹配的页面</p>
      <p class="palette-hint">↑ ↓ 选择 · Enter 打开 · 自由文本问 AI · Esc 关闭</p>
    </div>
  </div>
</template>
