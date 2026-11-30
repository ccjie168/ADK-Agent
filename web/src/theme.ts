import type { InjectionKey, Ref } from "vue";

export type Theme = "light" | "dark";

export interface ThemeContext {
  theme: Ref<Theme>;
  setTheme: (next: Theme) => void;
}

export const THEME_KEY: InjectionKey<ThemeContext> = Symbol("adk-theme");
