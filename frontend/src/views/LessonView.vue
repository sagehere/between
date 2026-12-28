<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { errorMessage, get, put } from "../api";
import { toast } from "../store";
import SpaceNotes from "../components/SpaceNotes.vue";
import Icon from "../components/Icon.vue";

const route = useRoute();
const lesson = ref<any>(null);
const loading = ref(true);
const error = ref("");
const saving = ref(false);

const paragraphs = computed<string[]>(() =>
  (lesson.value?.content || "")
    .split(/\n{2,}/)
    .map((p: string) => p.trim())
    .filter(Boolean),
);
const progressLabel = computed(() => {
  if (lesson.value?.progress === "completed") return "已完成";
  if (lesson.value?.progress === "started") return "学习中";
  return "尚未开始";
});

const directory = computed(() => ({path: "/explore", query: {tab:"courses", category: route.query.category, focus:route.params.id as string}}));
const catalog = ref<any[]>([]);
const sequence = computed(() => {
  const category = route.query.category;
  const groups = new Map<string,any[]>();
  for (const item of catalog.value) {
    if (!groups.has(item.category)) groups.set(item.category, []);
    groups.get(item.category)!.push(item);
  }
  return category && category === lesson.value?.category ? groups.get(String(category)) || [] : Array.from(groups.values()).flat();
});
const position = computed(() => sequence.value.findIndex(item => item.id === lesson.value?.id));
let version = 0;
async function load(id: string) {
  const request = ++version;
  window.scrollTo(0,0);
  loading.value = true;
  error.value = "";
  lesson.value = null;
  try {
    const result = await get(`/api/lessons/${encodeURIComponent(id)}`);
    if (request !== version) return;
    lesson.value = result;
    get("/api/lessons").then(data => { if (request === version) catalog.value = data.items; })
      .catch(() => toast("课程目录加载失败，请刷新重试", "error"));
  } catch (e: any) {
    if (request !== version) return;
    error.value = errorMessage(e);
  } finally {
    if (request === version) loading.value = false;
  }
}

async function setProgress(status: "started" | "completed") {
  if (!lesson.value || saving.value) return;
  const original = lesson.value;
  saving.value = true;
  try {
    const data = await put(`/api/lessons/${encodeURIComponent(lesson.value.id)}/progress`, { status });
    if (original !== lesson.value) return;
    lesson.value.progress = data.status;
    lesson.value.completed_at = data.completed_at;
    toast(
      status === "completed" ? "已完成这一节。学完课程不会自动改变你的偏好。" : "已标记为学习中。",
      "success",
    );
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    saving.value = false;
  }
}

function paragraphClass(p: string): string {
  if (p.startsWith("练习：")) return "practice";
  return "";
}

onMounted(() => load(String(route.params.id)));
watch(
  () => route.params.id,
  (id) => {
    if (id) load(String(id));
  },
);
</script>

<template>
  <div class="page lesson-page">
    <RouterLink :to="directory" class="back-link"><Icon name="chevron-left" :size="16" /> 返回课程</RouterLink>

    <div v-if="loading" class="loading-line"><span class="spinner"></span> 正在翻开这一页…</div>
    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>没有找到这节课程</h3>
      <p>{{ error }}</p>
      <RouterLink :to="directory" class="btn btn-primary btn-sm">回到课程列表</RouterLink>
    </div>

    <article v-else-if="lesson">
      <header class="lesson-head">
        <div class="lesson-tags">
          <span class="tag tag-gold">{{ lesson.category }}</span>
          <span class="tag tag-muted">第 {{ lesson.level }} 阶 · 循序渐进</span>
          <span class="tag tag-muted"><Icon name="clock" :size="12" /> 约 {{ lesson.duration_min }} 分钟</span>
          <span class="tag" :class="lesson.is_builtin ? 'tag-lilac' : 'tag-rose'">
            {{ lesson.is_builtin ? "内置内容" : lesson.ai_assisted ? "AI 辅助 · 人工审核收录" : "网站内容" }}
          </span>
          <span v-if="lesson.is_safety" class="tag tag-green"><Icon name="shield" :size="12" /> 安全内容 · 来源已核对</span>
          <span v-if="lesson.progress === 'completed'" class="tag tag-green"><Icon name="check" :size="12" /> 已完成</span>
          <span v-else-if="lesson.progress === 'started'" class="tag tag-gold">学习中</span>
        </div>
        <h1 class="lesson-title">{{ lesson.title }}</h1>
        <p v-if="lesson.summary" class="lesson-summary">{{ lesson.summary }}</p>
      </header>

      <section class="card lesson-content">
        <div class="prose">
          <p v-for="(p, i) in paragraphs" :key="i" :class="paragraphClass(p)">{{ p }}</p>
        </div>
      </section>

      <section v-if="lesson.discussion_prompt" class="card discussion-card">
        <p class="eyebrow"><Icon name="message" :size="14" /> 一起聊聊</p>
        <p class="discussion-q">{{ lesson.discussion_prompt }}</p>
        <p class="small muted mt-8">没有标准答案。可以先各自想一想，再选择愿意分享的部分。</p>
      </section>

      <section v-if="lesson.safety_note" class="notice notice-green safety-box">
        <Icon name="shield" :size="19" />
        <div>
          <strong>安全提示</strong>
          <p class="mt-4 safety-text">{{ lesson.safety_note }}</p>
        </div>
      </section>

      <section v-if="lesson.sources?.length" class="card sources-card">
        <p class="eyebrow"><Icon name="layers" :size="14" /> 参考来源</p>
        <ul class="source-list">
          <li v-for="(source, i) in lesson.sources" :key="i">
            <a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title || source.url }}</a>
            <span class="source-url">{{ source.url }}</span>
          </li>
        </ul>
        <p v-if="lesson.reviewed_by" class="small faint mt-8">
          来源核对：{{ lesson.reviewed_by }}<template v-if="lesson.reviewed_at"> · {{ lesson.reviewed_at.slice(0, 10) }}</template>
        </p>
        <p class="small faint mt-4">科普内容不能替代医生、心理咨询师或其他专业人员的建议。</p>
      </section>

      <SpaceNotes :key="lesson.id" kind="lesson" :target="lesson.id" />

      <section class="lesson-actions card">
        <div class="grow">
          <p class="small muted">当前状态</p>
          <p class="status-line">{{ progressLabel }}</p>
        </div>
        <div class="row wrap">
          <button
            v-if="lesson.progress !== 'completed'"
            type="button"
            class="btn btn-ghost"
            :disabled="saving || lesson.progress === 'started'"
            @click="setProgress('started')"
          >
            <Icon name="book" :size="16" /> 标记为学习中
          </button>
          <button
            v-if="lesson.progress !== 'completed'"
            type="button"
            class="btn btn-primary"
            :disabled="saving"
            @click="setProgress('completed')"
          >
            <span v-if="saving" class="spinner"></span>
            <Icon v-else name="check" :size="17" /> 完成本节
          </button>
          <button v-else type="button" class="btn btn-ghost" :disabled="saving" @click="setProgress('started')">
            <Icon name="refresh" :size="16" /> 重新标记为学习中
          </button>
        </div>
      </section>
      <p class="small faint mt-12 lesson-foot-note">
        学完课程不会自动改变偏好选择。双方都把某个主题改为「感兴趣」后，网站才会推荐该主题的创意。
      </p>
      <nav v-if="position >= 0" class="steps" aria-label="连续学习">
        <template v-for="offset in [-1,1]" :key="offset">
          <RouterLink v-if="sequence[position+offset]" class="card-soft" :to="{path:'/lessons/'+encodeURIComponent(sequence[position+offset].id), query:route.query}">
            {{ offset < 0 ? '‹ 上节课' : '下节课 ›' }}
            <small>{{ sequence[position+offset].title }}</small>
          </RouterLink>
          <button v-else disabled class="btn btn-ghost">{{ offset < 0 ? '上节课' : '下节课' }}</button>
        </template>
        <RouterLink class="link" :to="directory">课程目录 · 第 {{ position+1 }} / {{ sequence.length }} 节</RouterLink>
      </nav>
    </article>
  </div>
</template>

<style scoped>
.steps { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin:24px 0; text-align:center }
.steps small { display:block; margin-top:6px; color:var(--muted) }
.steps .link { grid-column:span 2 }
.lesson-head { margin-bottom: 18px; }
.lesson-tags { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.lesson-title {
  margin: 0 0 8px;
  font-family: var(--font-serif);
  font-size: clamp(26px, 5.5vw, 36px);
  line-height: 1.35;
  letter-spacing: 0.03em;
  color: #fff7e8;
  font-weight: 600;
}
.lesson-summary { margin: 0; color: var(--muted); font-size: 14px; line-height: 1.8; max-width: 62ch; }
.lesson-content { padding: 24px 24px 22px; border-color: rgba(255, 255, 255, 0.1); }
.discussion-card { margin-top: 16px; border-color: rgba(188, 179, 240, 0.22); background: linear-gradient(150deg, rgba(52, 35, 86, 0.68), rgba(22, 20, 54, 0.8)); }
.discussion-q { margin: 4px 0 0; font-family: var(--font-serif); font-size: 19px; line-height: 1.65; color: #f6edff; }
.safety-box { margin-top: 16px; }
.safety-text { margin: 0; line-height: 1.75; }
.sources-card { margin-top: 16px; }
.source-list { list-style: none; margin: 4px 0 0; padding: 0; display: grid; gap: 10px; }
.source-list li { display: flex; flex-direction: column; gap: 2px; }
.source-list a { color: var(--gold); font-size: 13px; text-decoration: underline; text-decoration-color: rgba(245, 206, 134, 0.3); text-underline-offset: 3px; overflow-wrap: anywhere; }
.source-url { display: block; color: var(--faint); font-size: 11px; overflow-wrap: anywhere; }
.lesson-actions { margin-top: 18px; display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.status-line { margin: 2px 0 0; font-family: var(--font-serif); font-size: 18px; color: #f7efdf; }
.lesson-foot-note { text-align: center; line-height: 1.7; }
@media (max-width: 480px) {
  .lesson-content { padding: 18px 17px; }
  .lesson-actions { align-items: stretch; flex-direction: column; }
}
</style>
