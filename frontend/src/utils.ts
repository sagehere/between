export const CHOICE_LABELS: Record<string, string> = {
  interested: "感兴趣",
  curious: "可以了解",
  not_now: "暂不考虑",
  refuse: "明确拒绝",
};

export const CHOICE_HINTS: Record<string, string> = {
  interested: "我想试试",
  curious: "先了解看看",
  not_now: "现在不想考虑",
  refuse: "这不需要出现",
};

export const ROLE_LABELS: Record<string, string> = {
  lead: "主导方",
  follow: "配合方",
  co: "共同策划",
};

export const INTENSITY_LABELS: Record<number, string> = { 1: "温柔", 2: "进阶", 3: "深入" };

export const EVENT_FLAG_LABELS: Record<string, string> = {
  roles: "分工变化",
  content: "活动内容变化",
  boundaries: "边界变化",
  checklist: "准备清单变化",
  created: "新建计划",
};

export function formatDate(value?: string | null, withTime = true): string {
  if (!value) return "未定时间";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const opts: Intl.DateTimeFormatOptions = withTime
    ? { month: "long", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit" }
    : { year: "numeric", month: "long", day: "numeric" };
  return new Intl.DateTimeFormat("zh-CN", opts).format(d);
}

export function formatDateTimeShort(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

export function formatDay(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "long", day: "numeric" }).format(d);
}

export function toLocalInput(value?: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString();
}

export function splitLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.replace(/^[-*·•]\s*/, "").trim())
    .filter(Boolean);
}

export function excerpt(text: string, max = 80): string {
  const flat = (text || "").replace(/\s+/g, " ").trim();
  return flat.length > max ? flat.slice(0, max) + "…" : flat;
}

export function scrollToReview(): void {
  requestAnimationFrame(() => {
    const el = document.getElementById("review-section");
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  });
}
