import { onUnmounted } from "vue";
import { apiFetch } from "../api/client";

/**
 * Subscribe to the console's `/api/live` SSE stream.
 *
 * The endpoint requires a bearer token and the browser `EventSource` API cannot
 * attach an `Authorization` header, so this mirrors the legacy shell and
 * `/api/chat/stream`: read the stream with `fetch` + ReadableStream. Dropped
 * streams retry with exponential backoff; a definitive HTTP failure (401, 403)
 * stops instead of hammering the endpoint.
 */
export interface LiveRefreshOptions {
  /** Capability gate; no connection is opened while this returns false. */
  enabled?: () => boolean;
  /** First reconnect delay, in milliseconds. */
  reconnectDelayMs?: number;
  /** Upper bound for the reconnect delay, in milliseconds. */
  maxReconnectDelayMs?: number;
}

const DEFAULT_RECONNECT_MS = 3000;
const MAX_RECONNECT_MS = 30000;

export function useLiveRefresh(
  onTick: () => void | Promise<void>,
  options: LiveRefreshOptions = {},
): void {
  const enabled = options.enabled ?? (() => true);
  const baseDelay = options.reconnectDelayMs ?? DEFAULT_RECONNECT_MS;
  const maxDelay = options.maxReconnectDelayMs ?? MAX_RECONNECT_MS;
  let delay = baseDelay;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let controller: AbortController | undefined;

  function scheduleReconnect(): void {
    if (stopped) return;
    timer = setTimeout(connect, delay);
    delay = Math.min(delay * 2, maxDelay);
  }

  async function connect(): Promise<void> {
    if (stopped || !enabled()) return;
    if (typeof AbortController === "undefined" || typeof fetch !== "function") return;
    controller = new AbortController();
    let retry = true;
    try {
      const response = await apiFetch("/api/live", {
        signal: controller.signal,
        headers: { Accept: "text/event-stream" },
      });
      if (!response.ok || !response.body) {
        retry = false;
        return;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (!stopped) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buffer += decoder.decode(chunk.value, { stream: true });
        let match = /\r?\n\r?\n/.exec(buffer);
        while (match) {
          const block = buffer.slice(0, match.index);
          buffer = buffer.slice(match.index + match[0].length);
          const eventLine = block.split(/\r?\n/).find((line) => line.startsWith("event:"));
          if (eventLine?.slice(6).trim() === "tick") {
            delay = baseDelay;
            await onTick();
          }
          match = /\r?\n\r?\n/.exec(buffer);
        }
      }
    } catch {
      // A dropped stream or network error is retryable unless we are unmounting.
      retry = !stopped;
    } finally {
      if (retry && !stopped) scheduleReconnect();
    }
  }

  connect();

  onUnmounted(() => {
    stopped = true;
    controller?.abort();
    if (timer !== undefined) clearTimeout(timer);
  });
}
