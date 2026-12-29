<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import { errorMessage, get, put } from "../api";
import { store, toast } from "../store";
import { CHOICE_HINTS, CHOICE_LABELS, INTENSITY_LABELS } from "../utils";
import SpaceNotes from "../components/SpaceNotes.vue";
import Icon from "../components/Icon.vue";

type TabKey = "courses" | "creatives" | "preferences" | "map" | "matches";
const VALID_TABS: TabKey[] = ["courses", "creatives", "preferences", "map", "matches"];

const route = useRoute();
const router = useRouter();

const tabs: { key: TabKey; label: string; icon: string }[] = [
  { key: "courses", label: "课程", icon: "book" },
  { key: "preferences", label: "偏好与创意", icon: "layers" },
  { key: "map", label: "探索地图", icon: "compass" },
  { key: "matches", label: "共同发现", icon: "heart" },
];

function normalizeTab(value: unknown): TabKey {
  return VALID_TABS.includes(value as TabKey) ? (value as TabKey) : "courses";
}

const tab = ref<TabKey>(normalizeTab(route.query.tab));

function setTab(next: TabKey) {
  if (tab.value === next) return;
  router.replace({ name: "explore", query: { tab: next } });
}

// ------------------------------ courses ------------------------------
const lessonsData = ref<any>(null);
const lessonsLoading = ref(false);
const lessonsError = ref("");
const lessonCategory = ref(String(route.query.category || "全部"));

async function loadLessons(force = false) {
  if (lessonsData.value && !force) return;
  lessonsLoading.value = true;
  lessonsError.value = "";
  try {
    lessonsData.value = await get("/api/lessons");
    const anchor = route.query.focus;
    if (anchor) requestAnimationFrame(() => document.getElementById("lesson-" + anchor)?.scrollIntoView({block:"center"}));
  } catch (e: any) {
    lessonsError.value = errorMessage(e);
  } finally {
    lessonsLoading.value = false;
  }
}

const lessonCategories = computed<string[]>(() => ["全部", ...(lessonsData.value?.categories || [])]);
const filteredLessons = computed<any[]>(() => {
  const items = lessonsData.value?.items || [];
  return lessonCategory.value === "全部" ? items : items.filter((i: any) => i.category === lessonCategory.value);
});
const lessonGroups = computed<{ category: string; items: any[] }[]>(() => {
  const groups: { category: string; items: any[] }[] = [];
  for (const item of filteredLessons.value) {
    let group = groups.find((g) => g.category === item.category);
    if (!group) {
      group = { category: item.category, items: [] };
      groups.push(group);
    }
    group.items.push(item);
  }
  return groups;
});

// ------------------------------ creatives ------------------------------
const creativesData = ref<any>(null);
const creativesLoading = ref(false);
const creativesError = ref("");
const creativeQuery = ref("");
const creativeCategory = ref("全部");
const creativeIntensity = ref(0);

async function loadCreatives(force = false) {
  if (creativesData.value && !force) return;
  creativesLoading.value = true;
  creativesError.value = "";
  try {
    creativesData.value = await get("/api/creatives");
  } catch (e: any) {
    creativesError.value = errorMessage(e);
  } finally {
    creativesLoading.value = false;
  }
}

const filteredCreatives = computed<any[]>(() => {
  const items = creativesData.value?.items || [];
  const needle = creativeQuery.value.trim().toLowerCase();
  return items.filter((item: any) => {
    if (creativeCategory.value !== "全部" && item.category !== creativeCategory.value) return false;
    if (creativeIntensity.value && item.intensity !== creativeIntensity.value) return false;
    if (needle) {
      const haystack = `${item.title} ${item.description} ${(item.tags || []).join(" ")}`.toLowerCase();
      if (!haystack.includes(needle)) return false;
    }
    return true;
  });
});

// ------------------------------ preferences ------------------------------
const topicsData = ref<any[] | null>(null);
const prefsMap = ref<Record<string, string>>({});
const prefsLoading = ref(false);
const prefsError = ref("");
const topicIndex = ref(0);
const submittingChoice = ref(false);
const currentTopic = computed<any | null>(() => topicsData.value?.[topicIndex.value] || null);
const answeredCount = computed(() => topicsData.value?.filter(t => prefsMap.value[t.id]).length || 0);
const related = computed(() => (creativesData.value?.items || []).filter(
  (item: any) => item.topic_ids.includes(currentTopic.value?.id)
));
const totalTopics = computed(() => topicsData.value?.length || 0);
const unansweredCount = computed(() => Math.max(0, totalTopics.value - answeredCount.value));
const progressPercent = computed(() => (totalTopics.value ? Math.round((answeredCount.value / totalTopics.value) * 100) : 0));
const currentChoice = computed(() => (currentTopic.value ? prefsMap.value[currentTopic.value.id] || "" : ""));
const listing = ref(false);
const dates = ref<Record<string,string>>({});
const keyword = ref("");
const category = ref("");
const status = ref("");
const draft = ref("");
const dirty = computed(() => !!draft.value && draft.value !== currentChoice.value);
const filteredTopics = computed(() => (topicsData.value || []).filter(t => {
  const choice = prefsMap.value[t.id];
  return (!category.value || t.category === category.value) &&
    (t.title + t.intro).toLowerCase().includes(keyword.value.toLowerCase()) &&
    (!status.value || status.value === choice || status.value === (choice ? "answered" : "empty"));
}));
function discard() {
  if (submittingChoice.value || (dirty.value && !window.confirm("放弃未保存的偏好修改？"))) return false;
  draft.value = "";
  return true;
}
onBeforeRouteLeave(discard);
onBeforeRouteUpdate(discard);

async function loadPreferences(force = false) {
  if (topicsData.value && !force) return;
  prefsLoading.value = true;
  prefsError.value = "";
  try {
    const [topics, mine] = await Promise.all([get("/api/topics"), get("/api/preferences/me")]);
    topicsData.value = topics.items;
    const map: Record<string, string> = {};
    for (const item of mine.items || []) { map[item.topic_id] = item.choice; dates.value[item.topic_id] = item.updated_at; }
    prefsMap.value = map;
    const firstUnanswered = topics.items.findIndex((t: any) => !map[t.id]);
    topicIndex.value = firstUnanswered >= 0 ? firstUnanswered : 0;
  } catch (e: any) {
    prefsError.value = errorMessage(e);
  } finally {
    prefsLoading.value = false;
  }
}

function goTopic(delta: number) {
  if (!topicsData.value?.length || !discard()) return;
  const len = topicsData.value.length;
  topicIndex.value = (topicIndex.value + delta + len) % len;
}

function jumpToUnanswered() {
  if (!topicsData.value?.length || !discard()) return;
  const idx = topicsData.value.findIndex((t: any) => !prefsMap.value[t.id]);
  if (idx >= 0) topicIndex.value = idx;
  else toast("全部卡片都已作答，可以继续回看或修改。", "info");
}

function advanceAfterAnswer(answeredId: string) {
  const topics = topicsData.value || [];
  if (!topics.length) return;
  const next = topics.findIndex((t: any, i: number) => i > topicIndex.value && !prefsMap.value[t.id]);
  if (next >= 0) {
    topicIndex.value = next;
    return;
  }
  const any = topics.findIndex((t: any) => t.id !== answeredId && !prefsMap.value[t.id]);
  if (any >= 0) topicIndex.value = any;
}

async function saveChoice() {
  const topic = currentTopic.value;
  if (!topic || submittingChoice.value || !dirty.value) return;
  const first = !currentChoice.value;
  submittingChoice.value = true;
  try {
    const data = await put(`/api/preferences/${encodeURIComponent(topic.id)}`, { choice: draft.value });
    prefsMap.value[topic.id] = data.choice;
    dates.value[topic.id] = data.updated_at;
    draft.value = "";
    mapData.value = matchesData.value = null;
    toast("偏好已保存", "success");
    if (first) advanceAfterAnswer(topic.id);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    submittingChoice.value = false;
  }
}

// ------------------------------ map ------------------------------
const mapData = ref<any>(null);
const mapLoading = ref(false);
const mapError = ref("");
const mapFilter = ref("all");
const MAP_STATUSES = ["learned", "interested", "experienced", "revisit"];

async function loadMap() {
  mapLoading.value = true;
  mapError.value = "";
  try {
    mapData.value = await get("/api/exploration-map");
  } catch (e: any) {
    mapError.value = errorMessage(e);
  } finally {
    mapLoading.value = false;
  }
}

const mapStatusLabels = computed<Record<string, string>>(
  () => mapData.value?.status_labels || { learned: "已了解", interested: "感兴趣", experienced: "已体验", revisit: "希望重温" },
);
const mapCounts = computed<Record<string, number>>(() => {
  const counts: Record<string, number> = { all: mapData.value?.items?.length || 0 };
  for (const key of MAP_STATUSES) counts[key] = (mapData.value?.items || []).filter((i: any) => i.statuses.includes(key)).length;
  return counts;
});
const filteredMap = computed<any[]>(() => {
  const items = mapData.value?.items || [];
  return mapFilter.value === "all" ? items : items.filter((item: any) => item.statuses.includes(mapFilter.value));
});
const mapGroups = computed<{ category: string; items: any[] }[]>(() => {
  const groups: { category: string; items: any[] }[] = [];
  for (const item of filteredMap.value) {
    let group = groups.find((g) => g.category === item.category);
    if (!group) {
      group = { category: item.category, items: [] };
      groups.push(group);
    }
    group.items.push(item);
  }
  return groups;
});

async function toggleRevisit(item: any) {
  try {
    await put(`/api/map/revisit/${encodeURIComponent(item.topic_id)}`, { marked: !item.revisit_marked });
    toast(item.revisit_marked ? "已取消「希望重温」标记" : "已标记为「希望重温」", "success");
    await loadMap();
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

// ------------------------------ matches ------------------------------
const matchesData = ref<any>(null);
const matchesLoading = ref(false);
const matchesError = ref("");

async function loadMatches() {
  matchesLoading.value = true;
  matchesError.value = "";
  try {
    matchesData.value = await get("/api/matches");
  } catch (e: any) {
    matchesError.value = errorMessage(e);
  } finally {
    matchesLoading.value = false;
  }
}

async function loadActive() {
  if (tab.value === "courses") await loadLessons();
  else if (tab.value === "creatives") await loadCreatives();
  else if (tab.value === "preferences") await Promise.all([loadPreferences(), loadCreatives()]);
  else if (tab.value === "map") await loadMap();
  else if (tab.value === "matches") await loadMatches();
}

watch(
  () => route.query.tab,
  (value) => {
    const next = normalizeTab(value);
    if (next !== tab.value) {
      tab.value = next;
    }
  },
);
watch(tab, () => loadActive());

onMounted(() => {
  loadActive();
});
</script>

<template>
  <div class="page explore-page">
    <div class="page-head">
      <div>
        <h1 class="page-title">探索</h1>
      </div>
    </div>

    <div class="chip-scroll explore-tabs" role="tablist" aria-label="探索分类">
      <button
        v-for="t in tabs"
        :key="t.key"
        type="button"
        role="tab"
        class="chip chip-soft"
        :class="{ active: (tab === 'creatives' ? 'preferences' : tab) === t.key }"
        :aria-selected="(tab === 'creatives' ? 'preferences' : tab) === t.key"
        @click="setTab(t.key)"
      >
        <Icon :name="t.icon" :size="15" /> {{ t.label }}
      </button>
    </div>

    <div v-if="tab === 'preferences' || tab === 'creatives'" class="row between mb-12">
      <strong>{{ tab === 'preferences' ? "偏好卡" : "全部创意" }}</strong>
      <button class="btn btn-soft btn-sm" @click="setTab(tab === 'preferences' ? 'creatives' : 'preferences')">
        {{ tab === 'preferences' ? "搜索全部创意" : "返回偏好卡" }}
      </button>
    </div>

    <!-- ================= courses ================= -->
    <section v-if="tab === 'courses'" class="tab-panel" role="tabpanel">
      <div v-if="lessonsLoading && !lessonsData" class="loading-line"><span class="spinner"></span> 正在整理课程…</div>
      <div v-else-if="lessonsError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>课程暂时没有加载出来</h3>
        <p>{{ lessonsError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadLessons(true)">重新加载</button>
      </div>
      <template v-else-if="lessonsData">
        <div class="course-progress card-soft">
          <div class="row between">
            <span class="small muted">你的学习进度</span>
            <span class="small gold">已完成 {{ lessonsData.completed_count }} / {{ lessonsData.items.length }} 节</span>
          </div>
          <div class="progress-track"><div class="progress-fill" :style="{ width: `${(lessonsData.completed_count / lessonsData.items.length) * 100}%` }"></div></div>
          <p class="small faint mt-8">进度只属于你自己。学完课程不会自动改变偏好；只有所有当前成员都明确改为「感兴趣」，才会推荐该主题的创意。</p>
        </div>
        <div class="chip-scroll mt-12">
          <button
            v-for="cat in lessonCategories"
            :key="cat"
            type="button"
            class="chip"
            :class="{ active: lessonCategory === cat }"
            @click="lessonCategory = cat"
          >{{ cat }}</button>
        </div>
        <div v-if="lessonGroups.length === 0" class="empty-state mt-16">
          <h3>这一类暂时没有课程</h3>
        </div>
        <section v-for="group in lessonGroups" :key="group.category" class="lesson-group">
          <h2 class="section-title">{{ group.category }} <small>{{ group.items.length }} 节 · 循序渐进</small></h2>
          <div class="lesson-grid">
            <RouterLink
              v-for="lesson in group.items"
              :key="lesson.id"
              :id="'lesson-' + lesson.id" :to="{name: 'lesson', params: { id: lesson.id }, query: {category: lessonCategory}}"
              class="lesson-card"
              :class="{ done: lesson.progress === 'completed', started: lesson.progress === 'started' }"
            >
              <div class="lesson-card-top">
                <span class="lesson-level">第 {{ lesson.level }} 阶</span>
                <span v-if="lesson.progress === 'completed'" class="tag tag-green"><Icon name="check" :size="12" /> 已完成</span>
                <span v-else-if="lesson.progress === 'started'" class="tag tag-gold">学习中</span>
              </div>
              <h3 class="lesson-card-title">{{ lesson.title }}</h3>
              <p class="lesson-card-summary">{{ lesson.summary }}</p>
              <div class="lesson-card-foot">
                <span><Icon name="clock" :size="13" /> {{ lesson.duration_min }} 分钟</span>
                <span v-if="lesson.is_safety" class="tag tag-green">安全内容</span>
                <span v-if="lesson.ai_assisted" class="tag tag-rose">AI 辅助 · 已审核</span>
                <span class="lesson-arrow"><Icon name="arrow-right" :size="15" /></span>
              </div>
            </RouterLink>
          </div>
        </section>
      </template>
    </section>

    <!-- ================= creatives ================= -->
    <section v-if="tab === 'creatives'" class="tab-panel" role="tabpanel">
      <div class="notice notice-gold mb-12">
        <Icon name="info" :size="18" />
        <div><strong>自由浏览，不预设任何人的偏好。</strong> 看到创意只代表「可以了解」，不代表同意实践；任何实践都需要所有参与者在计划里分别确认。</div>
      </div>
      <div v-if="creativesLoading && !creativesData" class="loading-line"><span class="spinner"></span> 正在打开创意库…</div>
      <div v-else-if="creativesError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>创意库暂时没有加载出来</h3>
        <p>{{ creativesError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadCreatives(true)">重新加载</button>
      </div>
      <template v-else-if="creativesData">
        <div class="creative-toolbar">
          <label class="search-box">
            <Icon name="search" :size="17" />
            <input v-model="creativeQuery" type="search" placeholder="搜索标题、描述或标签…" aria-label="搜索创意" />
          </label>
        </div>
        <details class="mb-14">
          <summary>筛选创意 <small>{{ creativeCategory }} · {{ creativeIntensity ? INTENSITY_LABELS[creativeIntensity] : '全部强度' }} · {{ filteredCreatives.length }} 项</small></summary>
        <div class="chip-scroll mt-8">
          <button
            v-for="cat in ['全部', ...creativesData.categories]"
            :key="cat"
            type="button"
            class="chip"
            :class="{ active: creativeCategory === cat }"
            @click="creativeCategory = cat"
          >{{ cat }}</button>
        </div>
        <div class="chip-row mt-8">
          <button type="button" class="chip chip-soft" :class="{ active: creativeIntensity === 0 }" @click="creativeIntensity = 0">全部强度</button>
          <button
            v-for="level in [1, 2, 3]"
            :key="level"
            type="button"
            class="chip chip-soft"
            :class="{ active: creativeIntensity === level }"
            @click="creativeIntensity = level"
          >{{ INTENSITY_LABELS[level] }} · {{ level }}</button>
        </div>
        </details>
        <div v-if="filteredCreatives.length === 0" class="empty-state mt-16">
          <div class="empty-icon"><Icon name="search" :size="24" /></div>
          <h3>没有找到符合条件的创意</h3>
          <p>换一个关键词，或把筛选放宽一些。</p>
          <button type="button" class="btn btn-ghost btn-sm" @click="creativeQuery = ''; creativeCategory = '全部'; creativeIntensity = 0">清除筛选</button>
        </div>
        <div v-else class="creative-grid">
          <article v-for="item in filteredCreatives" :key="item.id" class="creative-card">
            <div class="creative-top">
              <span class="tag tag-lilac">{{ item.category }}</span>
              <span class="tag" :class="item.intensity === 1 ? 'tag-green' : item.intensity === 2 ? 'tag-gold' : 'tag-rose'">
                强度 {{ item.intensity }} · {{ INTENSITY_LABELS[item.intensity] }}
              </span>
            </div>
            <h3 class="creative-title">{{ item.title }}</h3>
            <p class="creative-desc">{{ item.description }}</p>
            <p v-if="item.caution" class="creative-caution"><Icon name="shield" :size="14" /> {{ item.caution }}</p>
            <RouterLink class="small link guide-entry" :to="{ name: 'guides', query: { target_kind: 'creative', target_id: item.id } }">获取玩法指导</RouterLink>
            <div class="creative-foot">
              <div class="chip-row">
                <span v-for="t in item.tags" :key="t" class="hashtag">#{{ t }}</span>
              </div>
              <span class="creative-source" :class="{ ai: item.ai_assisted }">
                {{ item.ai_assisted ? "AI 辅助 · 人工收录" : "内置内容" }}
              </span>
            </div>
          </article>
        </div>
      </template>
    </section>

    <!-- ================= preferences ================= -->
    <section v-if="tab === 'preferences'" class="tab-panel" role="tabpanel">
      <div v-if="prefsLoading && !topicsData" class="loading-line"><span class="spinner"></span> 正在洗牌偏好卡…</div>
      <div v-else-if="prefsError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>偏好卡暂时没有加载出来</h3>
        <p>{{ prefsError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadPreferences(true)">重新加载</button>
      </div>
      <template v-else-if="topicsData && currentTopic">
        <div class="prefs-status">
          <div class="row between">
            <span class="small muted">你的回答只属于你。未作答、暂不考虑或拒绝的主题不会进入共同推荐。</span>
            <span class="small gold nowrap">{{ answeredCount }} / {{ totalTopics }}</span>
          </div>
          <div class="progress-track"><div class="progress-fill" :style="{ width: `${progressPercent}%` }"></div></div>
        </div>

        <div class="row between">
          <strong>{{ listing ? '全部偏好' : '卡片模式' }}</strong>
          <button class="btn btn-ghost btn-sm" @click="discard() && (listing = !listing)">{{ listing ? '返回卡片' : '全部偏好' }}</button>
        </div>
        <div v-if="listing" class="pref-list">
          <input v-model.trim="keyword" type="search" placeholder="搜索偏好主题" aria-label="搜索偏好主题" />
          <select v-model="category" aria-label="主题分类"><option value="">全部分类</option>
            <option v-for="c in new Set(topicsData.map(t => t.category))" :key="c">{{ c }}</option>
          </select>
          <select v-model="status" aria-label="回答状态"><option value="">全部状态</option>
            <option value="answered">已回答</option><option value="empty">未回答</option>
            <option v-for="(label,key) in CHOICE_LABELS" :key="key" :value="key">{{ label }}</option>
          </select>
          <button v-for="t in filteredTopics" :key="t.id" class="card-soft" @click="topicIndex = topicsData.indexOf(t); listing = false">
            <span class="row between">{{ t.title }} <span class="tag tag-gold">{{ CHOICE_LABELS[prefsMap[t.id]] || '未回答' }}</span></span>
            <small>{{ t.category }} {{ dates[t.id] ? ' · ' + new Date(dates[t.id]).toLocaleString() : '' }}</small>
          </button>
          <p v-if="!filteredTopics.length">没有符合条件的主题</p>
        </div>
        <div v-else class="swipe-wrap">
          <div class="swipe-stage">
            <button type="button" class="btn btn-ghost btn-sm" :disabled="submittingChoice" @click="goTopic(-1)"><Icon name="chevron-left" :size="15" /> 上一张</button>
            <div
              :key="currentTopic.id"
              class="swipe-card card"
              :class="`choice-${currentChoice}`"
            >
              <div class="swipe-head">
                <span class="tag tag-lilac">{{ currentTopic.category }}</span>
                <span class="swipe-index">第 {{ topicIndex + 1 }} / {{ totalTopics }} 张</span>
              </div>
              <h2 class="swipe-title">{{ currentTopic.title }}</h2>
              <p class="swipe-intro">{{ currentTopic.intro }}</p>
              <div class="swipe-caution">
                <Icon name="shield" :size="15" />
                <span>{{ currentTopic.caution }}</span>
              </div>
              <div v-if="currentChoice" class="swipe-current">
                你已选择：<span class="tag tag-gold">{{ CHOICE_LABELS[currentChoice] }}</span>
                <span class="small faint">可以随时改主意</span>
              </div>
              <RouterLink
                class="small link guide-entry"
                :to="{ name: 'guides', query: { target_kind: 'topic', target_id: currentTopic.id } }"
                @pointerdown.stop
              >获取这个主题的玩法指导</RouterLink>
              <p class="swipe-tip">点选后请保存，翻页不会修改偏好</p>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" :disabled="submittingChoice" @click="goTopic(1)">下一张 <Icon name="chevron-right" :size="15" /></button>
          </div>

          <div class="choice-buttons">
            <button type="button" class="choice-btn interested" :disabled="submittingChoice" :aria-pressed="(draft || currentChoice) === 'interested'" @click="draft = 'interested'">
              <span class="choice-icon"><Icon name="heart" :size="19" /></span>
              <span><strong>{{ CHOICE_LABELS.interested }}</strong><small>{{ CHOICE_HINTS.interested }}</small></span>
            </button>
            <button type="button" class="choice-btn curious" :disabled="submittingChoice" :aria-pressed="(draft || currentChoice) === 'curious'" @click="draft = 'curious'">
              <span class="choice-icon"><Icon name="compass" :size="19" /></span>
              <span><strong>{{ CHOICE_LABELS.curious }}</strong><small>{{ CHOICE_HINTS.curious }}</small></span>
            </button>
            <button type="button" class="choice-btn not_now" :disabled="submittingChoice" :aria-pressed="(draft || currentChoice) === 'not_now'" @click="draft = 'not_now'">
              <span class="choice-icon"><Icon name="clock" :size="19" /></span>
              <span><strong>{{ CHOICE_LABELS.not_now }}</strong><small>{{ CHOICE_HINTS.not_now }}</small></span>
            </button>
            <button type="button" class="choice-btn refuse" :disabled="submittingChoice" :aria-pressed="(draft || currentChoice) === 'refuse'" @click="draft = 'refuse'">
              <span class="choice-icon"><Icon name="x" :size="19" /></span>
              <span><strong>{{ CHOICE_LABELS.refuse }}</strong><small>{{ CHOICE_HINTS.refuse }}</small></span>
            </button>
          </div>

          <button class="btn btn-primary save-pref" :disabled="!dirty || submittingChoice" @click="saveChoice">
            {{ submittingChoice ? '保存中…' : dirty ? '保存偏好 · ' + CHOICE_LABELS[draft] : '保存偏好' }}
          </button>
          <div class="swipe-nav">
            <button v-if="!currentChoice" class="link" @click="goTopic(1)">跳过</button>
            <button v-if="unansweredCount > 0" type="button" class="link small" @click="jumpToUnanswered">还有 {{ unansweredCount }} 张未作答 · 跳过去</button>
            <span v-else class="small faint">全部完成，可以回看修改</span>
          </div>
          <SpaceNotes :key="currentTopic.id" kind="topic" :target="currentTopic.id" />
          <div class="mt-16">
            <h3>相关创意</h3>
            <p class="small muted">按主题展示，仅供自由浏览，不代表共同匹配。</p>
            <button v-if="creativesError" class="link" @click="loadCreatives(true)">加载失败，重新获取</button>
            <p v-else-if="creativesLoading">正在读取创意…</p>
            <p v-else-if="!related.length" class="small muted">该主题暂无关联创意</p>
            <details v-for="idea in related" :key="idea.id" class="card-soft mt-8">
              <summary>{{ idea.title }} · {{ INTENSITY_LABELS[idea.intensity] }}</summary>
              <p class="creative-desc">{{ idea.description }}</p>
              <p v-if="idea.caution" class="creative-caution">{{ idea.caution }}</p>
              <RouterLink class="small link guide-entry" :to="{ name: 'guides', query: { target_kind: 'creative', target_id: idea.id } }">获取玩法指导</RouterLink>
            </details>
          </div>
          <p class="prefs-note small faint">
            「感兴趣」= 我想试试；「可以了解」= 先学习讨论；「暂不考虑」= 现在不想；「明确拒绝」= 永远不会进入共同推荐。<br class="desktop-br" />
            同一主题不必等整套问卷完成，只要所有当前成员都明确作答并出现共同匹配，推荐就会出现。可随时从「全部偏好」查看和修改。
          </p>
        </div>
      </template>
    </section>

    <!-- ================= exploration map ================= -->
    <section v-if="tab === 'map'" class="tab-panel" role="tabpanel">
      <div v-if="mapLoading && !mapData" class="loading-line"><span class="spinner"></span> 正在绘制你的探索地图…</div>
      <div v-else-if="mapError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>地图暂时没有加载出来</h3>
        <p>{{ mapError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadMap">重新加载</button>
      </div>
      <template v-else-if="mapData">
        <div class="notice notice-lilac mb-12"><Icon name="compass" :size="18" /><div>{{ mapData.note }}</div></div>
        <div class="chip-row map-filters">
          <button type="button" class="chip" :class="{ active: mapFilter === 'all' }" @click="mapFilter = 'all'">全部 {{ mapCounts.all || 0 }}</button>
          <button
            v-for="key in MAP_STATUSES"
            :key="key"
            type="button"
            class="chip"
            :class="[`chip-${key}`, { active: mapFilter === key }]"
            @click="mapFilter = key"
          >{{ mapStatusLabels[key] }} {{ mapCounts[key] || 0 }}</button>
        </div>
        <div v-if="filteredMap.length === 0" class="empty-state mt-16">
          <div class="empty-icon"><Icon name="compass" :size="26" /></div>
          <h3>这一栏还空着</h3>
          <p>去完成几节课程、回答一些偏好卡，或一起结束一次计划，地图会慢慢亮起来。</p>
          <button type="button" class="btn btn-primary btn-sm" @click="setTab('courses')">去学习</button>
        </div>
        <section v-for="group in mapGroups" :key="group.category" class="map-group">
          <h2 class="section-title">{{ group.category }} <small>{{ group.items.length }} 个主题</small></h2>
          <div class="map-grid">
            <article v-for="item in group.items" :key="item.topic_id" class="map-item card-soft">
              <div class="row between">
                <h3 class="map-title">{{ item.title }}</h3>
                <button
                  type="button"
                  class="map-revisit"
                  :class="{ marked: item.revisit_marked }"
                  :aria-pressed="item.revisit_marked"
                  @click="toggleRevisit(item)"
                >
                  <Icon name="star" :size="15" /> {{ item.revisit_marked ? "已标记重温" : "希望重温" }}
                </button>
              </div>
              <div class="map-statuses">
                <span
                  v-for="status in item.statuses"
                  :key="status"
                  class="tag"
                  :class="status === 'learned' ? 'tag-green' : status === 'interested' ? 'tag-gold' : status === 'experienced' ? 'tag-lilac' : 'tag-rose'"
                >{{ mapStatusLabels[status] }}</span>
              </div>
              <p v-if="item.learned_lessons?.length" class="small muted mt-8">已学：{{ item.learned_lessons.join("、") }}</p>
            </article>
          </div>
        </section>
      </template>
    </section>

    <!-- ================= matches ================= -->
    <section v-if="tab === 'matches'" class="tab-panel" role="tabpanel">
      <div v-if="matchesLoading && !matchesData" class="loading-line"><span class="spinner"></span> 正在寻找共同的方向…</div>
      <div v-else-if="matchesError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>共同发现暂时没有加载出来</h3>
        <p>{{ matchesError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadMatches">重新加载</button>
      </div>
      <template v-else-if="matchesData">
        <div class="notice notice-gold mb-12"><Icon name="eye" :size="18" /><div>{{ matchesData.note }}</div></div>
        <div v-if="!matchesData.partner_present" class="empty-state">
          <div class="empty-icon"><Icon name="heart" :size="26" /></div>
          <h3>等更多成员加入后，这里才会亮起来</h3>
          <p>目前只有你一个人在这个空间。邀请成员加入后，所有当前成员都愿意的主题会出现在这里。</p>
          <RouterLink :to="`/s/${store.spaceId}/settings`" class="btn btn-primary btn-sm">前往邀请成员</RouterLink>
        </div>
        <div v-else-if="matchesData.items.length === 0" class="empty-state">
          <div class="empty-icon"><Icon name="sparkle" :size="26" /></div>
          <h3>还没有共同匹配的主题</h3>
          <p>不用着急。各自凭真实感受回答偏好卡，当双方的选择出现匹配，这里就会出现可以一起了解或探索的方向。</p>
          <button type="button" class="btn btn-primary btn-sm" @click="setTab('preferences')">去回答偏好卡</button>
        </div>
        <div v-else class="match-list">
          <article v-for="item in matchesData.items" :key="item.topic.id" class="match-card card" :class="`match-${item.level}`">
            <div class="match-head">
              <div class="row wrap">
                <span class="tag" :class="item.level === 'creative' ? 'tag-gold' : 'tag-lilac'">
                  <Icon :name="item.level === 'creative' ? 'heart' : 'compass'" :size="12" /> {{ item.level_label }}
                </span>
                <span class="tag tag-muted">{{ item.topic.category }}</span>
              </div>
              <span v-if="item.level === 'learn'" class="learn-lock"><Icon name="lock" :size="13" /> 创意尚未解锁</span>
            </div>
            <h2 class="match-title">{{ item.topic.title }}</h2>
            <p class="match-intro">{{ item.topic.intro }}</p>
            <p class="match-caution"><Icon name="shield" :size="14" /> {{ item.topic.caution }}</p>

            <details class="match-discussion">
              <summary>讨论话题</summary>
              <p class="match-question">{{ item.discussion }}</p>
            </details>
            <template v-if="item.level === 'learn'">
              <h4 class="match-subtitle"><Icon name="book" :size="15" /> 推荐入门课程</h4>
              <div class="linked-lessons">
                <RouterLink v-for="lesson in item.lessons" :key="lesson.id" :to="{ name: 'lesson', params: { id: lesson.id } }" class="linked-lesson">
                  <span class="grow">
                    <strong>{{ lesson.title }}</strong>
                    <small>{{ lesson.summary }}</small>
                  </span>
                  <span class="small faint nowrap">{{ lesson.duration_min }} 分钟</span>
                  <Icon name="chevron-right" :size="16" />
                </RouterLink>
              </div>
              <p class="match-note"><Icon name="info" :size="15" /> {{ item.note }}</p>
            </template>

            <template v-else>
              <h4 class="match-subtitle"><Icon name="sparkle" :size="15" /> 可以探索的创意</h4>
              <div class="rec-creatives">
                <div v-for="creative in item.creatives" :key="creative.id" class="rec-creative">
                  <div class="row between wrap">
                    <strong>{{ creative.title }}</strong>
                    <span class="tag" :class="creative.intensity === 1 ? 'tag-green' : 'tag-gold'">强度 {{ creative.intensity }} · {{ INTENSITY_LABELS[creative.intensity] }}</span>
                  </div>
                  <p>{{ creative.description }}</p>
                  <small v-if="creative.caution"><Icon name="shield" :size="12" /> {{ creative.caution }}</small>
                </div>
              </div>
              <RouterLink :to="{ name: 'plan-new', query: { topic: item.topic.id } }" class="btn btn-primary btn-sm mt-12">
                <Icon name="calendar" :size="15" /> 用这个主题新建计划
              </RouterLink>
              <p class="match-note"><Icon name="info" :size="15" /> {{ item.note }}</p>
            </template>
          </article>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.explore-tabs { margin: 0 -2px 15px; }
.progress-track {
  height: 6px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.07);
  overflow: hidden;
  margin-top: 8px;
}
.progress-fill {
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, #b295ff, #f5ce86);
  box-shadow: 0 0 14px rgba(245, 206, 134, 0.45);
  transition: width 0.4s ease;
}
.course-progress { padding: 15px 17px; }

.lesson-group { margin-bottom: 8px; }
.lesson-grid { display: grid; gap: 11px; grid-template-columns: 1fr; }
@media (min-width: 640px) {
  .lesson-grid { grid-template-columns: 1fr 1fr; }
}
.lesson-card {
  display: flex;
  flex-direction: column;
  padding: 16px 17px;
  border-radius: 20px;
  border: 1px solid var(--line);
  background: linear-gradient(155deg, rgba(43, 37, 88, 0.62), rgba(19, 18, 46, 0.8));
  transition: transform 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
  min-height: 160px;
}
.lesson-card:hover {
  transform: translateY(-2px);
  border-color: rgba(245, 206, 134, 0.3);
  box-shadow: 0 14px 34px rgba(2, 3, 14, 0.3);
}
.lesson-card.done { border-color: rgba(159, 227, 194, 0.22); background: linear-gradient(155deg, rgba(33, 55, 72, 0.55), rgba(18, 20, 45, 0.8)); }
.lesson-card-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; min-height: 22px; }
.lesson-level { font-size: 11px; letter-spacing: 0.12em; color: var(--faint); }
.lesson-card-title { margin: 0 0 5px; font-family: var(--font-serif); font-size: 17.5px; font-weight: 600; line-height: 1.5; color: #fff5e4; }
.lesson-card-summary { margin: 0 0 12px; color: var(--muted); font-size: 12.5px; line-height: 1.7; flex: 1; }
.lesson-card-foot { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 11.5px; color: var(--faint); }
.lesson-card-foot > span { display: inline-flex; align-items: center; gap: 4px; }
.lesson-arrow { margin-left: auto; color: var(--gold); }
.lesson-card:hover .lesson-arrow { transform: translateX(2px); }
.lesson-arrow .icon { transition: transform 0.2s ease; }

/* creatives */
.creative-toolbar { display: flex; gap: 10px; }
.search-box { position: relative; flex: 1; display: block; }
.search-box > .icon { position: absolute; left: 14px; top: 50%; transform: translateY(-50%); color: var(--faint); }
.search-box input { padding-left: 40px; border-radius: 99px; }
.result-count { margin-left: auto; align-self: center; }
.creative-grid { display: grid; gap: 11px; margin-top: 14px; grid-template-columns: 1fr; }
@media (min-width: 680px) { .creative-grid { grid-template-columns: 1fr 1fr; } }
.creative-card {
  padding: 17px;
  border-radius: 20px;
  border: 1px solid var(--line);
  background: linear-gradient(155deg, rgba(42, 36, 85, 0.58), rgba(18, 17, 45, 0.82));
  display: flex;
  flex-direction: column;
}
.creative-top { display: flex; justify-content: space-between; gap: 6px; flex-wrap: wrap; margin-bottom: 9px; }
.creative-title { margin: 0 0 5px; font-family: var(--font-serif); font-size: 18px; font-weight: 600; color: #fff5e4; line-height: 1.45; }
.creative-desc { margin: 0 0 10px; font-size: 13px; color: #cbc4e4; line-height: 1.8; flex: 1; }
.creative-caution { margin: 0 0 11px; padding: 8px 10px; border-radius: 11px; background: rgba(159, 227, 194, 0.05); border: 1px solid rgba(159, 227, 194, 0.13); font-size: 11.5px; color: #bddfd0; line-height: 1.65; display: flex; gap: 6px; align-items: flex-start; }
.creative-caution .icon { margin-top: 3px; flex: none; }
.creative-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.hashtag { font-size: 11px; color: var(--faint); }
.creative-source { font-size: 10.5px; letter-spacing: 0.05em; color: var(--faint); }
.creative-source.ai { color: #e9b7c4; }

/* preferences */
.prefs-status { margin-bottom: 12px; padding: 0 4px; }
.swipe-wrap { max-width: 600px; margin: 0 auto; }
.swipe-stage { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 4px; padding: 16px 0; }
.swipe-stage > .btn { writing-mode: vertical-rl; width: 32px; padding: 12px 0; }
.pref-list { display:grid; gap:10px; margin-top:16px }
.pref-list button { text-align:left; color:inherit; padding:14px; cursor:pointer }
.pref-list small { display:block; margin-top:6px; color:var(--muted) }
.choice-btn[aria-pressed=true] { outline:2px solid var(--gold); background:#453651 }
.save-pref { width:100%; margin-top:16px }
.swipe-card {
  padding: 22px 22px 18px;
  border-radius: 26px;
  border-color: rgba(188, 179, 240, 0.2);
  background:
    radial-gradient(420px 220px at 90% -5%, rgba(160, 122, 220, 0.26), transparent 70%),
    linear-gradient(160deg, rgba(49, 40, 100, 0.92), rgba(19, 18, 49, 0.95));
  box-shadow: 0 22px 54px rgba(2, 3, 14, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.08);
  transition: transform 0.22s ease, border-color 0.22s ease, box-shadow 0.22s ease;
  min-height: 315px;
  display: flex;
  flex-direction: column;
}
.swipe-card.choice-interested { border-color: rgba(245, 206, 134, 0.38); }
.swipe-card.choice-curious { border-color: rgba(188, 179, 240, 0.36); }
.swipe-card.choice-refuse { border-color: rgba(243, 163, 181, 0.3); }
.swipe-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 14px; }
.swipe-index { font-size: 11.5px; letter-spacing: 0.05em; color: var(--faint); }
.swipe-title { margin: 0 0 10px; font-family: var(--font-serif); font-size: clamp(23px, 4.8vw, 30px); font-weight: 600; line-height: 1.4; letter-spacing: 0.03em; color: #fff7e8; }
.swipe-intro { margin: 0 0 15px; font-size: 14px; line-height: 1.85; color: #d6cfed; flex: 1; }
.swipe-caution {
  display: flex; align-items: flex-start; gap: 8px;
  padding: 10px 12px; border-radius: 13px;
  border: 1px solid rgba(159, 227, 194, 0.16);
  background: rgba(159, 227, 194, 0.05);
  font-size: 12px; line-height: 1.65; color: #c0e0d2;
}
.swipe-caution .icon { flex: none; margin-top: 3px; }
.swipe-current { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 12px; font-size: 12px; color: var(--muted); }
.swipe-tip { margin: 13px 0 0; font-size: 11px; letter-spacing: 0.06em; color: var(--faint); text-align: center; }

.choice-buttons { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; }
.choice-btn {
  display: flex; align-items: center; gap: 10px;
  padding: 11px 12px;
  border-radius: 16px;
  border: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.035);
  text-align: left;
  min-height: 62px;
  transition: transform 0.18s ease, border-color 0.2s ease, background 0.2s ease;
}
.choice-btn:hover:not(:disabled) { transform: translateY(-2px); }
.choice-btn strong { display: block; font-size: 13px; font-weight: 500; line-height: 1.4; }
.choice-btn small { display: block; font-size: 10.5px; color: var(--faint); line-height: 1.4; margin-top: 1px; }
.choice-icon { width: 34px; height: 34px; flex: none; border-radius: 12px; display: grid; place-items: center; }
.choice-btn.interested .choice-icon { color: #ffe2a8; background: rgba(245, 206, 134, 0.13); }
.choice-btn.interested:hover:not(:disabled) { border-color: rgba(245, 206, 134, 0.45); background: rgba(245, 206, 134, 0.07); }
.choice-btn.curious .choice-icon { color: #d7ccff; background: rgba(143, 121, 224, 0.15); }
.choice-btn.curious:hover:not(:disabled) { border-color: rgba(188, 179, 240, 0.45); background: rgba(143, 121, 224, 0.09); }
.choice-btn.not_now .choice-icon { color: #a9c6e6; background: rgba(116, 153, 200, 0.12); }
.choice-btn.not_now:hover:not(:disabled) { border-color: rgba(150, 180, 220, 0.36); }
.choice-btn.refuse .choice-icon { color: #ffc4d0; background: rgba(243, 163, 181, 0.11); }
.choice-btn.refuse:hover:not(:disabled) { border-color: rgba(243, 163, 181, 0.36); background: rgba(243, 163, 181, 0.05); }
.swipe-nav { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 15px; flex-wrap: wrap; }
.prefs-note { text-align: center; line-height: 1.85; margin: 14px auto 0; max-width: 56ch; }

/* map */
.map-filters { margin-bottom: 4px; }
.map-group { margin-bottom: 4px; }
.map-grid { display: grid; gap: 10px; grid-template-columns: 1fr; }
@media (min-width: 640px) { .map-grid { grid-template-columns: 1fr 1fr; } }
.map-item { padding: 14px 15px; transition: border-color 0.2s ease; }
.map-item:hover { border-color: rgba(188, 179, 240, 0.25); }
.map-title { margin: 0; font-family: var(--font-serif); font-size: 16px; font-weight: 500; color: #f9f0df; line-height: 1.5; }
.map-statuses { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 8px; }
.map-revisit {
  flex: none;
  display: inline-flex; align-items: center; gap: 4px;
  padding: 4px 9px; border-radius: 99px;
  border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03);
  color: var(--faint); font-size: 11px; white-space: nowrap;
  transition: all 0.2s ease;
}
.map-revisit:hover { color: var(--gold); border-color: rgba(245, 206, 134, 0.3); }
.map-revisit.marked { color: #2b1d0d; background: linear-gradient(135deg, #ffe7b0, #e7ba6d); border-color: transparent; font-weight: 600; }

/* matches */
.match-list { display: grid; gap: 14px; }
.match-card { padding: 20px; }
.match-creative { border-color: rgba(245, 206, 134, 0.26); background: linear-gradient(155deg, rgba(64, 52, 82, 0.62), rgba(24, 21, 58, 0.86)); }
.match-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.learn-lock { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--faint); }
.match-title { margin: 0 0 6px; font-family: var(--font-serif); font-size: clamp(22px, 4.5vw, 28px); font-weight: 600; color: #fff6e5; line-height: 1.4; letter-spacing: 0.03em; }
.match-intro { margin: 0 0 9px; color: #d1cae9; font-size: 14px; line-height: 1.85; }
.match-caution { display: flex; gap: 6px; align-items: flex-start; margin: 0 0 14px; font-size: 12px; color: #b9dccb; line-height: 1.65; }
.match-caution .icon { margin-top: 3px; flex: none; }
.match-discussion { padding: 12px 14px; border-radius: 14px; background: rgba(143, 121, 224, 0.09); border: 1px solid rgba(188, 179, 240, 0.16); margin-bottom: 16px; }
.match-discussion .eyebrow { margin-bottom: 3px; color: var(--lilac); }
.match-question { margin: 0; font-family: var(--font-serif); font-size: 16.5px; line-height: 1.65; color: #f5ecff; }
.match-subtitle { display: flex; align-items: center; gap: 6px; margin: 0 0 8px; font-size: 13px; font-weight: 500; color: #e9e0fa; letter-spacing: 0.04em; }
.linked-lessons { display: grid; gap: 7px; }
.linked-lesson { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 13px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03); transition: border-color 0.2s ease, background 0.2s ease; }
.linked-lesson:hover { border-color: rgba(245, 206, 134, 0.3); background: rgba(245, 206, 134, 0.05); }
.linked-lesson strong { display: block; font-size: 13px; font-weight: 500; color: #f5eddf; line-height: 1.5; }
.linked-lesson small { display: block; font-size: 11.5px; color: var(--muted); line-height: 1.55; margin-top: 1px; }
.rec-creatives { display: grid; gap: 9px; }
.rec-creative { padding: 12px 13px; border-radius: 14px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03); }
.rec-creative strong { font-family: var(--font-serif); font-weight: 500; font-size: 15.5px; color: #fff3df; }
.rec-creative p { margin: 6px 0 0; font-size: 12.5px; color: #c8c1e1; line-height: 1.75; }
.rec-creative small { display: flex; gap: 5px; align-items: flex-start; margin-top: 8px; color: #afd6c4; font-size: 11px; line-height: 1.6; }
.rec-creative small .icon { margin-top: 3px; flex: none; }
.match-note { display: flex; gap: 6px; align-items: flex-start; margin: 13px 0 0; padding-top: 11px; border-top: 1px solid var(--line); font-size: 11.5px; line-height: 1.7; color: var(--faint); }
.match-note .icon { margin-top: 3px; flex: none; }

@media (max-width: 420px) {
  .choice-btn { padding: 9px 10px; gap: 8px; }
  .choice-icon { width: 30px; height: 30px; border-radius: 10px; }
  .swipe-card { padding: 18px 17px 16px; min-height: 300px; }
  .desktop-br { display: none; }
}
@media (max-width: 759px) {
  /* leave the bottom-right corner for the global assistant button */
  .choice-buttons { padding-right: 66px; }
  .swipe-nav { padding-right: 58px; }
}
@media (max-width: 350px) {
  .choice-buttons { grid-template-columns: 1fr; }
}
</style>
