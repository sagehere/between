import { reactive } from "vue";
import { api } from "./api";

export interface Toast {
  id: number;
  text: string;
  kind: "info" | "success" | "error";
}

export const store = reactive({
  loaded: false,
  user: null as any,
  space: null as any,
  authStatus: null as any,
  assistantOpen: false,
  toasts: [] as Toast[],
});

let toastSeq = 0;

export async function bootstrap(): Promise<void> {
  if (store.loaded) return;
  try {
    const me = await api("/api/auth/me");
    store.user = me.user;
    store.space = me.space;
  } catch {
    store.user = null;
    store.space = null;
    try {
      store.authStatus = await api("/api/auth/status");
    } catch {
      store.authStatus = null;
    }
  }
  store.loaded = true;
}

export async function refreshMe(): Promise<void> {
  try {
    const me = await api("/api/auth/me");
    store.user = me.user;
    store.space = me.space;
  } catch {
    // leave existing state; callers handle auth errors individually
  }
}

export function setSession(data: { user: any; space: any }): void {
  store.user = data.user;
  store.space = data.space;
  store.loaded = true;
}

export async function refreshAuthStatus(): Promise<void> {
  try {
    store.authStatus = await api("/api/auth/status");
  } catch {
    store.authStatus = null;
  }
}

export async function logout(): Promise<void> {
  try {
    await api("/api/auth/logout", { method: "POST", body: {} });
  } catch {
    // Even if the request fails, clear local session state.
  }
  store.user = null;
  store.space = null;
  store.assistantOpen = false;
  await refreshAuthStatus();
}

export function toast(text: string, kind: Toast["kind"] = "info", duration = 3200): void {
  const item: Toast = { id: ++toastSeq, text, kind };
  store.toasts.push(item);
  window.setTimeout(() => {
    const index = store.toasts.findIndex((t) => t.id === item.id);
    if (index !== -1) store.toasts.splice(index, 1);
  }, duration);
}

export function closeAssistant(): void {
  store.assistantOpen = false;
}

export function openAssistant(): void {
  store.assistantOpen = true;
}
