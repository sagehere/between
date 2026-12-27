export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface ApiOptions {
  method?: string;
  body?: any;
  signal?: AbortSignal;
}

export async function api<T = any>(path: string, options: ApiOptions = {}): Promise<T> {
  const { method = "GET", body, signal } = options;
  const headers: Record<string, string> = { Accept: "application/json" };
  const init: RequestInit = {
    method,
    credentials: "same-origin",
    headers,
    signal,
    cache: "no-store",
  };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let requestPath = path;
  const spaceMatch = window.location.pathname.match(/^\/s\/(\d+)(?:\/|$)/);
  const exempt = [
    "/api/auth", "/api/admin", "/api/spaces", "/api/invitations",
    "/api/privacy", "/api/push", "/api/health",
  ];
  if (
    spaceMatch &&
    path.startsWith("/api/") &&
    !exempt.some((prefix) => path === prefix || path.startsWith(prefix + "/") || path.startsWith(prefix + "?"))
  ) {
    const split = path.indexOf("?");
    const tail = split === -1 ? path.slice(4) : path.slice(4, split);
    const query = split === -1 ? "" : path.slice(split);
    requestPath = `/api/spaces/${spaceMatch[1]}${tail}${query}`;
  }
  let res: Response;
  try {
    res = await fetch(requestPath, init);
  } catch (e: any) {
    if (e?.name === "AbortError") throw e;
    throw new ApiError(0, "网络连接失败，请检查网络后再试");
  }
  const text = await res.text();
  let data: any = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    let detail = data && typeof data === "object" ? data.detail : null;
    if (Array.isArray(detail)) detail = detail.map((item: any) => item.msg || "").join("；");
    const message =
      typeof detail === "string" && detail
        ? detail
        : res.status === 401
          ? "请先登录"
          : `请求失败（${res.status}）`;
    throw new ApiError(res.status, message);
  }
  return data as T;
}

export const get = <T = any>(path: string, signal?: AbortSignal) => api<T>(path, { signal });
export const post = <T = any>(path: string, body: any = {}) => api<T>(path, { method: "POST", body });
export const put = <T = any>(path: string, body: any = {}) => api<T>(path, { method: "PUT", body });
export const patch = <T = any>(path: string, body: any = {}) => api<T>(path, { method: "PATCH", body });
export const del = <T = any>(path: string) => api<T>(path, { method: "DELETE" });

export function errorMessage(error: any): string {
  if (error instanceof ApiError) return error.message;
  if (error?.name === "AbortError") return "";
  if (error?.message) return String(error.message);
  return "操作失败，请稍后再试";
}

export const pushNames = { pushplus: "PushPlus", telegram: "Telegram" };
