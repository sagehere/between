<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { errorMessage, get, post } from "../api";
import { closeAssistant, spacePath, store, toast } from "../store";
import Icon from "./Icon.vue";

interface AssistantMessage {
  id: number;
  role: "user" | "assistant";
  text: string;
  used?: string[];
  error?: boolean;
  draft?: any;
}

const router = useRouter();
const input = ref("");
const messages = ref<AssistantMessage[]>([]);
const includePrior = ref(false);
const loading = ref(false);
const consents = ref<any>(null);
const status = ref<any>(null);
const boxRef = ref<HTMLElement | null>(null);
const inputRef = ref<HTMLTextAreaElement | null>(null);
let seq = 0;
let previousOverflow = "";

const usableCategories = computed<any[]>(() => (consents.value?.categories || []).filter((c: any) => c.usable));
const allowedButWaiting = computed<any[]>(() =>
  (consents.value?.categories || []).filter((c: any) => c.scope === "joint" && c.allowed && !c.usable),
);

const quickActions = [
  { kind: "recommend", icon: "sparkles", title: "推荐下一步", desc: "根据已授权的共同兴趣与进度，给出温和的建议。" },
  { kind: "plan", icon: "feather", title: "起草计划草案", desc: "双方授权共同兴趣后才会加入匹配创意。不会自动保存或确认。" },
  { kind: "summary", icon: "notebook", title: "阶段总结", desc: "只回顾已分享且双方都授权的记录。" },
];

function labelFor(key: string): string {
  const found = (consents.value?.categories || []).find((c: any) => c.key === key);
  return found?.label || key;
}

async function loadConsents(force = false) {
  if (consents.value && !force) return;
  try {
    consents.value = await get("/api/ai/consents");
  } catch {
    consents.value = null;
  }
}

async function loadStatus(force = false) {
  if (status.value && !force) return;
  try {
    status.value = await get("/api/ai/status");
  } catch {
    status.value = null;
  }
}

function scrollToBottom() {
  nextTick(() => {
    if (boxRef.value) boxRef.value.scrollTop = boxRef.value.scrollHeight;
  });
}

function close() {
  closeAssistant();
}

function goConsents() {
  close();
  router.push({ path: spacePath("me"), query: { section: "ai" } });
}

function pushAssistant(text: string, extra: Partial<AssistantMessage> = {}) {
  messages.value.push({ id: ++seq, role: "assistant", text, ...extra });
  scrollToBottom();
}

async function sendMessage() {
  const text = input.value.trim();
  if (!text || loading.value) return;
  messages.value.push({ id: ++seq, role: "user", text });
  input.value = "";
  scrollToBottom();
  loading.value = true;
  try {
    const prior_questions = includePrior.value
      ? messages.value.slice(0,-1).filter(m => m.role === "user").slice(-6).map(m => m.text.length <= 4000 ? m.text : m.text.slice(0,1950) + "…（中段已省略）…" + m.text.slice(-1950)) : [];
    const data = await post("/api/ai/chat", { message: text, prior_questions });
    pushAssistant(data.reply, { used: data.used_categories || [] });
  } catch (e: any) {
    pushAssistant(errorMessage(e), { error: true });
  } finally {
    loading.value = false;
    void loadStatus(true);
    scrollToBottom();
    nextTick(() => inputRef.value?.focus());
  }
}

function draftToText(draft: any): string {
  const lines: string[] = [];
  if (draft.title) lines.push(`《${draft.title}》`);
  if (draft.description) lines.push("", draft.description);
  if (draft.boundaries?.length) lines.push("", "边界", ...draft.boundaries.map((b: string) => `· ${b}`));
  if (draft.checklist?.length) lines.push("", "准备清单", ...draft.checklist.map((b: string) => `· ${b}`));
  if (draft.activities?.length) lines.push("", "活动", ...draft.activities.map((a: any) => `· ${a.title}`));
  if (draft.note) lines.push("", draft.note);
  return lines.join("\n");
}

async function runQuick(kind: string) {
  if (loading.value) return;
  loading.value = true;
  try {
    if (kind === "recommend") {
      messages.value.push({ id: ++seq, role: "user", text: "请根据已授权的信息，给我们下一步的建议。" });
      scrollToBottom();
      const data = await post("/api/ai/recommend", { note: "" });
      pushAssistant(data.reply, { used: data.used_categories || [] });
    } else if (kind === "summary") {
      messages.value.push({ id: ++seq, role: "user", text: "请根据已授权且已分享的记录，做一次阶段总结。" });
      scrollToBottom();
      const data = await post("/api/ai/summary", { focus: "" });
      pushAssistant(data.reply, { used: data.used_categories || [] });
    } else {
      messages.value.push({ id: ++seq, role: "user", text: "请帮我们起草一份计划草案。" });
      scrollToBottom();
      const data = await post("/api/ai/plan-draft", { topic_id: null, wishes: "" });
      pushAssistant(draftToText(data.draft) + "\n\n这是 AI 生成的草案，仅供你们参考。保存后仍需双方分别确认同一版本，并在开始前再次确认。", {
        used: data.used_categories || [],
        draft: data.draft,
      });
    }
  } catch (e: any) {
    pushAssistant(errorMessage(e), { error: true });
  } finally {
    loading.value = false;
    void loadStatus(true);
    scrollToBottom();
  }
}

function useDraft(draft: any) {
  if (!draft) return;
  sessionStorage.setItem("between_ai_draft", JSON.stringify({ draft, savedAt: Date.now() }));
  closeAssistant();
  router.push({ path: spacePath("plans/new"), query: { draft: "ai" } });
  toast("已将 AI 草案填入表单，请逐项检查后再保存。", "info");
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === "Escape" && store.assistantOpen) {
    event.preventDefault();
    close();
  }
}

watch(
  () => store.assistantOpen,
  (open) => {
    if (open) {
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      loadConsents(true);
      loadStatus(true);
      scrollToBottom();
      nextTick(() => inputRef.value?.focus());
    } else {
      includePrior.value = false;
      document.body.style.overflow = previousOverflow || "";
    }
  },
);

onMounted(() => window.addEventListener("keydown", onKeydown));
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
  document.body.style.overflow = previousOverflow || "";
});
</script>

<template>
  <Teleport to="body">
    <Transition name="assistant-fade">
      <div v-if="store.assistantOpen" class="assistant-layer">
        <div class="assistant-backdrop" @click="close"></div>
        <section class="assistant-panel" role="dialog" aria-modal="true" aria-label="之间助手">
          <header class="assistant-head">
            <div class="assistant-orb"><Icon name="sparkle" :size="22" /></div>
            <div class="grow">
              <h2 class="assistant-title">之间助手</h2>
              <p class="assistant-sub">只在你主动发送时，读取已授权的必要摘要</p>
            </div>
            <button class="btn btn-icon" type="button" aria-label="关闭助手" @click="close">
              <Icon name="x" :size="18" />
            </button>
          </header>

          <div class="assistant-context">
            <div v-if="usableCategories.length" class="context-line">
              <span class="faint">本次可用摘要</span>
              <span v-for="cat in usableCategories" :key="cat.key" class="tag tag-gold">{{ cat.label }}</span>
            </div>
            <div v-else class="context-line">
              <span class="faint">本次没有可用授权摘要 · 只提供通用建议</span>
              <button type="button" class="link small" @click="goConsents">去设置授权</button>
            </div>
            <div v-if="allowedButWaiting.length" class="context-waiting">
              等待伴侣也授权：{{ allowedButWaiting.map((c: any) => c.label).join("、") }}
            </div>
            <div v-if="status && !status.configured" class="context-offline">
              <Icon name="info" :size="14" /> AI 接口尚未配置，核心功能仍可正常使用。
            </div>
            <div v-else-if="status?.quota" class="context-line faint" role="status">
              今日剩余 {{ status.quota.remaining }} / {{ status.quota.daily_limit }} 次 · 每日 0 时（{{ status.quota.timezone }}）重置
            </div>
          </div>

          <div ref="boxRef" class="assistant-body">
            <template v-if="messages.length === 0">
              <div class="assistant-empty">
                <div class="empty-star"><Icon name="moon" :size="32" /></div>
                <h3>今晚想聊点什么？</h3>
                <p>
                  打开助手不会发送页面全文、草稿或日记。只有你主动输入的问题，以及双方都同意提供的必要摘要，才会离开这台服务器。
                </p>
                <div class="quick-cards">
                  <button
                    v-for="action in quickActions"
                    :key="action.kind"
                    type="button"
                    class="quick-card"
                    :disabled="loading"
                    @click="runQuick(action.kind)"
                  >
                    <span class="quick-icon"><Icon :name="action.icon === 'sparkles' ? 'sparkle' : action.icon" :size="19" /></span>
                    <span class="grow">
                      <strong>{{ action.title }}</strong>
                      <small>{{ action.desc }}</small>
                    </span>
                    <Icon name="chevron-right" :size="16" />
                  </button>
                </div>
                <p class="assistant-disclaimer">AI 建议仅供参考，不替代医疗、心理或法律专业意见。网站始终独立执行同意与确认规则。</p>
              </div>
            </template>

            <div v-for="msg in messages" :key="msg.id" class="assistant-msg" :class="msg.role">
              <div v-if="msg.role === 'assistant'" class="msg-label">
                <Icon name="sparkle" :size="13" /> {{ msg.error ? "暂时无法回答" : "AI 建议" }}
              </div>
              <div class="msg-bubble" :class="{ error: msg.error }">
                <div class="msg-text">{{ msg.text }}</div>
                <button v-if="msg.draft" type="button" class="btn btn-primary btn-sm mt-12" @click="useDraft(msg.draft)">
                  <Icon name="feather" :size="15" /> 用这份草案新建计划
                </button>
              </div>
              <div v-if="msg.role === 'assistant' && msg.used && msg.used.length && !msg.error" class="msg-used">
                使用了已授权摘要：
                <span v-for="key in msg.used" :key="key" class="tag tag-muted">{{ labelFor(key) }}</span>
              </div>
            </div>

            <div v-if="loading" class="assistant-msg assistant">
              <div class="msg-label"><Icon name="sparkle" :size="13" /> AI 建议</div>
              <div class="msg-bubble thinking"><span class="spinner"></span> 正在想一想…</div>
            </div>
          </div>

          <div v-if="messages.length" class="assistant-quickbar">
            <button type="button" class="chip" :disabled="loading" @click="runQuick('recommend')">推荐下一步</button>
            <button type="button" class="chip" :disabled="loading" @click="runQuick('plan')">起草计划</button>
            <button type="button" class="chip" :disabled="loading" @click="runQuick('summary')">阶段总结</button>
          </div>

          <div v-if="messages.length" class="row between small">
            <label><input type="checkbox" v-model="includePrior" /> 附带最近 6 条提问（长文节选，不含回复）</label>
            <button class="link" :disabled="loading" @click="messages = []; includePrior = false">清空对话</button>
          </div>
          <form class="assistant-composer" @submit.prevent="sendMessage">
            <textarea
              ref="inputRef"
              v-model="input"
              rows="1"
              maxlength="1000000"
              placeholder="问点什么，或请它帮你们想一想下一步…"
              aria-label="向之间助手提问"
              @keydown.enter.exact.prevent="sendMessage"
            ></textarea>
            <button type="submit" class="send-btn" :disabled="loading || !input.trim()" aria-label="发送问题">
              <Icon name="send" :size="19" />
            </button>
          </form>
          <p class="assistant-foot">聊天记录只保留在当前页面内存中，关闭或刷新后不会保存在服务器。</p>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.assistant-layer {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: flex;
  align-items: flex-end;
  justify-content: center;
}
.assistant-backdrop {
  position: absolute;
  inset: 0;
  background: rgba(4, 5, 18, 0.62);
  backdrop-filter: blur(4px);
}
.assistant-panel {
  position: relative;
  width: 100%;
  max-width: 680px;
  height: min(88dvh, 820px);
  display: flex;
  flex-direction: column;
  border-radius: 28px 28px 0 0;
  border: 1px solid rgba(188, 179, 240, 0.18);
  border-bottom: none;
  background:
    radial-gradient(600px 240px at 80% -10%, rgba(146, 108, 208, 0.28), transparent 70%),
    linear-gradient(180deg, #231e4c 0%, #151432 60%, #101029 100%);
  box-shadow: 0 -20px 80px rgba(2, 3, 14, 0.62);
  overflow: hidden;
  animation: assistant-rise 0.32s cubic-bezier(0.22, 0.8, 0.3, 1) both;
}
@keyframes assistant-rise {
  from { opacity: 0.7; transform: translateY(36px); }
  to { opacity: 1; transform: translateY(0); }
}
.assistant-fade-enter-active, .assistant-fade-leave-active { transition: opacity 0.22s ease; }
.assistant-fade-enter-from, .assistant-fade-leave-to { opacity: 0; }

.assistant-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 17px 17px 11px;
  flex: none;
}
.assistant-orb {
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: 50%;
  display: grid;
  place-items: center;
  color: #2c1c10;
  background: radial-gradient(circle at 32% 26%, #fff8dc, #f3c776 55%, #b57d3f);
  box-shadow: 0 0 28px rgba(245, 206, 134, 0.38), inset 0 1px 2px rgba(255, 255, 255, 0.6);
}
.assistant-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 19px;
  font-weight: 600;
  letter-spacing: 0.05em;
  color: #fff6e2;
}
.assistant-sub {
  margin: 2px 0 0;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.45;
}
.assistant-context {
  margin: 0 17px 8px;
  padding: 8px 12px;
  border-radius: 13px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.03);
  font-size: 11.5px;
  line-height: 1.6;
  flex: none;
}
.context-line { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.context-line .tag { padding: 1px 7px; font-size: 10.5px; }
.context-waiting { color: #e5c58e; margin-top: 3px; }
.context-offline { color: #f0c8d0; margin-top: 3px; display: flex; align-items: center; gap: 5px; }

.assistant-body {
  flex: 1;
  overflow-y: auto;
  padding: 6px 17px 14px;
  overscroll-behavior: contain;
}
.assistant-empty {
  text-align: center;
  padding: 10px 4px 6px;
  animation: page-in 0.4s ease both;
}
.empty-star {
  width: 66px;
  height: 66px;
  margin: 4px auto 12px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  color: var(--gold);
  background: radial-gradient(circle at 50% 40%, rgba(245, 206, 134, 0.2), rgba(143, 121, 224, 0.08) 65%, transparent);
  border: 1px solid rgba(245, 206, 134, 0.2);
  box-shadow: 0 0 44px rgba(245, 206, 134, 0.14);
}
.assistant-empty h3 {
  margin: 0 0 6px;
  font-family: var(--font-serif);
  font-weight: 500;
  font-size: 19px;
  color: #fff5df;
  letter-spacing: 0.04em;
}
.assistant-empty > p {
  margin: 0 auto 14px;
  max-width: 42ch;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.75;
}
.quick-cards { display: grid; gap: 8px; text-align: left; margin-top: 4px; }
.quick-card {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  padding: 10px 12px;
  border-radius: 15px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.035);
  color: var(--ink);
  text-align: left;
  transition: border-color 0.2s ease, background 0.2s ease, transform 0.2s ease;
}
.quick-card:hover:not(:disabled) {
  border-color: rgba(245, 206, 134, 0.35);
  background: rgba(245, 206, 134, 0.055);
  transform: translateY(-1px);
}
.quick-card strong { display: block; font-size: 13px; font-weight: 500; color: #f7edda; }
.quick-card small { display: block; font-size: 11.5px; color: var(--muted); line-height: 1.5; margin-top: 1px; }
.quick-icon {
  width: 34px; height: 34px; flex: none; border-radius: 11px;
  display: grid; place-items: center;
  color: var(--gold); background: rgba(245, 206, 134, 0.09);
}
.assistant-disclaimer { color: var(--faint); font-size: 11px !important; margin-top: 13px !important; line-height: 1.6 !important; }

.assistant-msg { display: flex; flex-direction: column; margin: 12px 0; max-width: 92%; }
.assistant-msg.user { align-items: flex-end; margin-left: auto; }
.msg-label {
  display: flex; align-items: center; gap: 4px;
  font-size: 10.5px; color: var(--gold); letter-spacing: 0.08em; margin: 0 0 4px 4px;
}
.msg-bubble {
  padding: 10px 14px;
  border-radius: 16px 16px 16px 5px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.045);
  color: #ece8fa;
  font-size: 13.5px;
  line-height: 1.78;
  width: fit-content;
}
.assistant-msg.user .msg-bubble {
  border-radius: 16px 16px 5px 16px;
  border-color: rgba(245, 206, 134, 0.24);
  background: linear-gradient(135deg, rgba(245, 206, 134, 0.18), rgba(143, 121, 224, 0.16));
  color: #fff4dd;
}
.msg-bubble.error { border-color: rgba(243, 163, 181, 0.3); background: rgba(243, 163, 181, 0.07); color: #f2c7cf; }
.msg-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.msg-bubble.thinking { display: flex; align-items: center; gap: 8px; color: var(--muted); }
.msg-used {
  display: flex; align-items: center; gap: 5px; flex-wrap: wrap;
  margin: 5px 0 0 3px; font-size: 10.5px; color: var(--faint);
}
.msg-used .tag { font-size: 10px; padding: 1px 6px; }

.assistant-quickbar {
  flex: none;
  display: flex;
  gap: 7px;
  padding: 6px 17px 4px;
  overflow-x: auto;
}
.assistant-quickbar .chip { padding: 5px 11px; font-size: 11.5px; flex: none; }

.assistant-composer {
  flex: none;
  display: flex;
  align-items: flex-end;
  gap: 8px;
  margin: 8px 13px 0;
  padding: 7px 7px 7px 13px;
  border-radius: 22px;
  border: 1px solid rgba(188, 179, 240, 0.22);
  background: rgba(8, 8, 26, 0.65);
  box-shadow: inset 0 1px 4px rgba(0, 0, 0, 0.25);
}
.assistant-composer:focus-within { border-color: rgba(245, 206, 134, 0.5); }
.assistant-composer textarea {
  flex: 1;
  background: transparent;
  border: none;
  box-shadow: none !important;
  padding: 7px 0;
  min-height: 36px;
  max-height: 110px;
  resize: none;
  font-size: 14px;
  line-height: 1.55;
}
.send-btn {
  width: 38px; height: 38px; flex: none; border-radius: 50%;
  display: grid; place-items: center;
  color: #2b1b0d;
  background: linear-gradient(135deg, #ffe7b0, #e7b96b);
  box-shadow: 0 4px 16px rgba(225, 167, 86, 0.28);
  transition: transform 0.16s ease, opacity 0.2s;
}
.send-btn:hover:not(:disabled) { transform: scale(1.05); }
.assistant-foot {
  flex: none;
  margin: 0;
  padding: 7px 16px calc(11px + env(safe-area-inset-bottom));
  text-align: center;
  font-size: 10.5px;
  color: var(--faint);
}

@media (min-width: 760px) {
  .assistant-layer { align-items: flex-end; pointer-events: none; }
  .assistant-backdrop { pointer-events: auto; }
  .assistant-panel {
    pointer-events: auto;
    position: absolute;
    right: max(20px, calc((100vw - 820px) / 2));
    bottom: 104px;
    width: 430px;
    max-width: calc(100vw - 40px);
    height: min(700px, calc(100dvh - 136px));
    border-radius: 26px;
    border-bottom: 1px solid rgba(188, 179, 240, 0.18);
    margin: 0 0 0 auto;
  }
}
</style>
