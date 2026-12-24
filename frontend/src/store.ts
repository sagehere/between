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
  spaces: [] as any[],
  space: null as any,
  spaceId: null as number | null,
  authStatus: null as any,
  assistantOpen: false,
  toasts: [] as Toast[],
});

let toastSeq = 0;

function lastSpaceKey(userId: number): string {
  return `between_last_space_${userId}`;
}

function rememberSpace(id: number): void {
  if (store.user) window.localStorage.setItem(lastSpaceKey(store.user.id), String(id));
}

export function spacePath(suffix = "home"): string {
  return store.spaceId ? `/s/${store.spaceId}/${suffix.replace(/^\/+/, "")}` : "/account";
}

async function loadSpaceDetail(spaceId: number): Promise<void> {
  const data = await api<any>(`/api/spaces/${spaceId}`);
  const changed = store.spaceId !== spaceId;
  store.space = data.space;
  store.spaceId = spaceId;
  rememberSpace(spaceId);
  if (changed) {
    store.assistantOpen = false;
    sessionStorage.removeItem("between_ai_draft");
  }
}

function pickStoredSpace(): number | null {
  if (!store.user) return null;
  const saved = Number(window.localStorage.getItem(lastSpaceKey(store.user.id)) || 0);
  if (saved && store.spaces.some((space: any) => space.id === saved)) return saved;
  return store.spaces[0]?.id || null;
}

export async function bootstrap(): Promise<void> {
  if (store.loaded) return;
  try {
    const me = await api("/api/auth/me");
    store.user = me.user;
    store.spaces = me.spaces || [];
    const id = pickStoredSpace();
    if (id) await loadSpaceDetail(id);
  } catch {
    store.user = null;
    store.spaces = [];
    store.space = null;
    store.spaceId = null;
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
    store.spaces = me.spaces || [];
    if (store.spaceId && store.spaces.some((space: any) => space.id === store.spaceId)) {
      await loadSpaceDetail(store.spaceId);
    } else {
      const id = pickStoredSpace();
      if (id) await loadSpaceDetail(id);
      else {
        store.space = null;
        store.spaceId = null;
      }
    }
  } catch {
    // leave existing state; callers handle auth errors individually
  }
}

export async function ensureSpace(spaceId: number): Promise<boolean> {
  try {
    await loadSpaceDetail(spaceId);
    return true;
  } catch {
    store.space = null;
    store.spaceId = null;
    return false;
  }
}

export function setSession(data: { user: any; spaces?: any[]; space?: any }): void {
  store.user = data.user;
  store.spaces = data.spaces || (data.space ? [data.space] : []);
  store.space = data.space || store.spaces[0] || null;
  store.spaceId = store.space?.id || null;
  if (store.spaceId) rememberSpace(store.spaceId);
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
  store.spaces = [];
  store.space = null;
  store.spaceId = null;
  store.assistantOpen = false;
  sessionStorage.removeItem("between_ai_draft");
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
