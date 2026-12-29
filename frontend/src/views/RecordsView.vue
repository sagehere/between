<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { del, errorMessage, get, post, put } from "../api";
import { toast } from "../store";
import { EVENT_FLAG_LABELS, excerpt, formatDate, formatDateTimeShort, formatDay } from "../utils";
import {photoUrl} from "../journal"
import DiaryEditor from "../components/DiaryEditor.vue"
import JournalRead from "../components/JournalRead.vue"
import Discussion from "../components/Discussion.vue"
import Moments from "../components/Moments.vue"
import Icon from "../components/Icon.vue";

type RecordTab = "timeline" | "diary" | "reviews" | "badges";
const VALID: RecordTab[] = ["timeline", "diary", "reviews", "badges"];
const route = useRoute();
const router = useRouter();
const tabs: { key: RecordTab; label: string; icon: string }[] = [
  { key: "timeline", label: "时间线", icon: "clock" },
  { key: "diary", label: "日记", icon: "feather" },
  { key: "reviews", label: "复盘", icon: "pen" },
  { key: "badges", label: "里程碑", icon: "star" },
];
function normalize(value: unknown): RecordTab {
  return VALID.includes(value as RecordTab) ? (value as RecordTab) : "timeline";
}
const tab = ref<RecordTab>(normalize(route.query.tab));
function setTab(next: RecordTab) {
  if (tab.value === next) return;
  tab.value = next;
  router.replace({ name: "records", query: { tab: next } });
}

// ------------------------------ timeline ------------------------------
const timelineData = ref<any>(null);
const timelineLoading = ref(false);
const timelineError = ref("");

async function loadTimeline() {
  timelineLoading.value = true;
  timelineError.value = "";
  try {
    const snapshot = Number(route.query.snapshot);
    timelineData.value = await get(snapshot ? "/api/timeline?snapshot=" + snapshot : "/api/timeline");
  } catch (e: any) {
    timelineError.value = errorMessage(e);
  } finally {
    timelineLoading.value = false;
  }
}

const timelineGroups = computed<{ label: string; items: any[] }[]>(() => {
  const groups: { label: string; items: any[] }[] = [];
  for (const item of timelineData.value?.items || []) {
    const label = formatDay(item.date) || "某一天";
    let group = groups.find((g) => g.label === label);
    if (!group) {
      group = { label, items: [] };
      groups.push(group);
    }
    group.items.push(item);
  }
  return groups;
});

function timelineIcon(item: any): string {
  if (item.type === "snapshot") return "feather";
  if (item.type === "shared_review") return "heart";
  if (item.type === "badge") return item.icon || "star";
  switch (item.event) {
    case "plan_created":
      return "calendar";
    case "plan_updated":
      return "edit";
    case "plan_agreed":
      return "handshake";
    case "plan_ready":
      return "sparkle";
    case "plan_started":
      return "flame";
    case "plan_ended":
      return "feather";
    case "plan_paused":
      return "clock";
    case "plan_cancelled":
      return "x";
    default:
      return "refresh";
  }
}

async function revokeSnapshot(id: number, reload: () => Promise<void>) {
  if (!window.confirm("撤回这条分享后，空间成员将不再能在共同时间线看到它。确定撤回吗？")) return;
  try {
    await del(`/api/snapshots/${id}`);
    toast("已撤回这条分享。", "success");
    await reload();
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

// ------------------------------ diary ------------------------------
const diaryItems = ref<any[]>([]);
const diarySnapshots = ref<any[]>([]);
const diaryLoading = ref(false);
const diaryError = ref("");
const activeId = ref<number | null>(null);
const isNew = ref(false);
const editorMode = ref<"read" | "edit">("read");
const pictures=ref<number[]>([]), fields=ref<string[]>([]), discussion=ref(true);
const labels={mood:"心情",weather:"天气",tags:"标签",date:"日期"}
const shared=computed(()=>{
 const meta=currentEntry.value?.extra||{}
 return {
   ...Object.fromEntries(fields.value.map(k=>[k,meta[k]])),
   photos:(meta.photos||[]).filter(p=>pictures.value.includes(p.id)),
   html:previewMode.value==="full"?meta.html:"",
   title:currentEntry.value?.title
 }
})
const selectedText = ref("");
const readingRef = ref<HTMLElement | null>(null);
const previewOpen = ref(false);
const previewText = ref("");
const previewMode = ref<"full" | "excerpt">("excerpt");
const sharing = ref(false);

const currentEntry = computed<any | null>(() => diaryItems.value.find((e) => e.id === activeId.value) || null);
const hasEditor = computed(() => isNew.value || !!currentEntry.value);

async function loadDiary() {
  diaryLoading.value = true;
  diaryError.value = "";
  try {
    const [diary, snaps] = await Promise.all([get("/api/diary"), get("/api/snapshots")]);
    diaryItems.value = diary.items || [];
    diarySnapshots.value = (snaps.items || []).filter((s: any) => s.can_revoke);
    if (activeId.value && !diaryItems.value.some((e) => e.id === activeId.value)) {
      activeId.value = null;
      editorMode.value = "read";
    }
  } catch (e: any) {
    diaryError.value = errorMessage(e);
  } finally {
    diaryLoading.value = false;
  }
}

function openEntry(entry: any) {
  activeId.value = entry.id;
  isNew.value = false;
  editorMode.value = "read";
  selectedText.value = "";
  previewOpen.value = false;
}

function startNewDiary() {
  activeId.value = null;
  isNew.value = true;
  editorMode.value = "edit";
  selectedText.value = "";
}
function startEdit(){editorMode.value="edit";selectedText.value=""}
function cancelEdit(){editorMode.value="read";isNew.value=false}
async function saved(id:number){
 cancelEdit();activeId.value=id;await loadDiary()
 toast("日记已保存，仅自己可见","success")
}

async function deleteDiary() {
  if (!currentEntry.value) return;
  if (!window.confirm("确定删除这篇日记吗？已经主动分享到共同时间线的快照仍会保留，除非你另行撤回。")) return;
  try {
    await del(`/api/diary/${currentEntry.value.id}`);
    activeId.value = null;
    editorMode.value = "read";
    await loadDiary();
    toast("日记已删除。", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

function captureSelection() {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0) return;
  if (!readingRef.value?.contains(sel.anchorNode)) return;
  const text = sel.toString();
  if (text.trim()) selectedText.value = text.trim();
}

async function openPreview(mode: "full" | "excerpt") {
  if (!currentEntry.value) return;
  if (mode === "excerpt" && !selectedText.value.trim()) {
    toast("请先在日记正文中选中想分享的文字。", "info");
    return;
  }
  try {
    const entry=currentEntry.value;
    const data = await post(`/api/diary/${currentEntry.value.id}/share/preview`, {
      mode,
      text: mode === "excerpt" ? selectedText.value : null,
    });
    if(currentEntry.value!==entry)return;
    pictures.value=[];fields.value=[];discussion.value=true
    previewText.value = data.text;
    previewMode.value = mode;
    previewOpen.value = true;
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function confirmShare() {
  if (!currentEntry.value || sharing.value) return;
  sharing.value = true;
  try {
    await post(`/api/diary/${currentEntry.value.id}/share`, {
      mode: previewMode.value, photos:pictures.value,fields:fields.value,discussion:discussion.value,
      version:currentEntry.value.updated_at,
      text: previewText.value,
    });
    previewOpen.value = false;
    selectedText.value = "";
    toast("已分享到共同时间线。这是当时的副本，之后修改原文不会改变它；分享不会自动授权 AI。", "success", 4800);
    await loadDiary();
  } catch (e: any) {
    if (e.status === 409) previewOpen.value = false;
    toast(errorMessage(e), "error");
  } finally {
    sharing.value = false;
  }
}

// ------------------------------ reviews tab ------------------------------
const plansData = ref<any>(null);
const plansLoading = ref(false);
const plansError = ref("");

async function loadPlans() {
  if (plansData.value) return;
  plansLoading.value = true;
  plansError.value = "";
  try {
    plansData.value = await get("/api/plans");
  } catch (e: any) {
    plansError.value = errorMessage(e);
  } finally {
    plansLoading.value = false;
  }
}
const endedPlans = computed<any[]>(() => (plansData.value?.items || []).filter((p: any) => p.state === "ended"));

// ------------------------------ badges ------------------------------
const milestones = ref<any>(null);
const milestonesLoading = ref(false);
const milestonesError = ref("");

async function loadMilestones() {
  milestonesLoading.value = true;
  milestonesError.value = "";
  try {
    milestones.value = await get("/api/milestones");
  } catch (e: any) {
    milestonesError.value = errorMessage(e);
  } finally {
    milestonesLoading.value = false;
  }
}

function loadActive() {
  if (tab.value === "timeline") loadTimeline();
  else if (tab.value === "diary") loadDiary();
  else if (tab.value === "reviews") loadPlans();
  else if (tab.value === "badges") loadMilestones();
}

watch(
  () => route.query.tab,
  (value) => {
    const next = normalize(value);
    if (next !== tab.value) {
      tab.value = next;
    }
  },
);
watch([() => route.query.snapshot, () => route.query.comment], ([id]) => {
  if (id && tab.value === "timeline" && !timelineLoading.value) loadTimeline();
});
watch(timelineData, async () => {
  await nextTick();
  if (!route.query.snapshot) return;
  const target = document.getElementById("share-" + route.query.snapshot);
  if (target) target.scrollIntoView({block:"center"});
  else toast("这条分享已撤回或无法查看", "error");
});
watch(tab, loadActive);
onMounted(()=>{loadActive();if(tab.value==="diary"&&route.query.new)startNewDiary()});
</script>

<template>
  <div class="page records-page">
    <div class="page-head">
      <div>
        <h1 class="page-title">记录</h1>
      </div>
    </div>

    <div class="chip-scroll tabs" role="tablist" aria-label="记录分类">
      <button v-for="t in tabs" :key="t.key" type="button" role="tab" class="chip chip-soft" :class="{ active: tab === t.key }" :aria-selected="tab === t.key" @click="setTab(t.key)">
        <Icon :name="t.icon" :size="15" /> {{ t.label }}
      </button>
    </div>

    <!-- ================= timeline ================= -->
    <section v-if="tab === 'timeline'" class="tab-panel" role="tabpanel">
      <details class="mb-14"><summary>时间线可见范围</summary>
      <div class="notice notice-lilac mb-14"><Icon name="eye" :size="18" /><div>{{ timelineData?.note || "共同时间线只展示双方共同经历与已分享的内容；未分享的复盘字段、私人日记和单项偏好不会出现在这里。" }}</div></div>
      </details>
      <div v-if="timelineLoading && !timelineData" class="loading-line"><span class="spinner"></span> 正在翻开你们的共同回忆…</div>
      <div v-else-if="timelineError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>时间线暂时没有加载出来</h3>
        <p>{{ timelineError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadTimeline">重新加载</button>
      </div>
      <div v-else-if="timelineData && timelineData.items.length === 0" class="empty-state">
        <div class="empty-icon"><Icon name="moon" :size="26" /></div>
        <h3>共同时间线还很安静</h3>
        <p>一起创建一份计划、完成一次探索，或者从日记里分享一句愿意说给对方听的话，这里就会留下第一枚回忆。</p>
        <RouterLink :to="{ name: 'plan-new' }" class="btn btn-primary btn-sm">新建计划</RouterLink>
      </div>
      <div v-else-if="timelineData" class="timeline">
        <div v-for="group in timelineGroups" :key="group.label" class="timeline-day">
          <div class="timeline-day-label"><span>{{ group.label }}</span></div>
          <div class="timeline-day-items">
            <article v-for="item in group.items" :key="item.id" :id="item.type === 'snapshot' ? 'share-'+item.snapshot_id : undefined" class="timeline-item" :class="`type-${item.type}`">
              <div class="timeline-marker"><Icon :name="timelineIcon(item)" :size="17" /></div>
              <div class="timeline-card card-soft">
                <div class="row between wrap">
                  <span class="timeline-kind">{{ item.type === "plan_event" ? "探索计划" : item.type === "snapshot" ? "日记分享" : item.type === "shared_review" ? "复盘分享" : item.type === "moment" ? "里程碑" : "纪念徽章" }}</span>
                  <small class="faint">{{ formatDateTimeShort(item.date) }}</small>
                </div>

                <template v-if="item.type === 'plan_event'">
                  <p class="timeline-label">{{ item.label }}</p>
                  <p v-if="item.detail" class="small muted mt-4">{{ item.detail }} · 第 {{ item.version }} 版</p>
                  <RouterLink :to="{ name: 'plan-detail', params: { id: item.plan_id } }" class="timeline-link">查看计划 <Icon name="arrow-right" :size="13" /></RouterLink>
                </template>

                <template v-else-if="item.type === 'moment'">
                  <strong>{{item.label}}</strong><p class="pre-wrap">{{item.description}}</p>
                  <button class="link" @click="setTab('badges')">查看里程碑</button>
                </template>
                <template v-else-if="item.type === 'snapshot'">
                  <p class="timeline-label">{{ item.label }}</p>
                  <JournalRead :text="item.text" :extra="item.extra" :share="item.snapshot_id"/>
                  <Discussion :item="item" :key="item.snapshot_id + ':' + route.fullPath" :focus="Number(route.query.snapshot)===item.snapshot_id ? Number(route.query.comment) : 0"/>
                  <button v-if="item.can_revoke" type="button" class="btn btn-ghost btn-sm mt-8" @click="revokeSnapshot(item.snapshot_id, loadTimeline)"><Icon name="trash" :size="14" /> 撤回这条分享</button>
                </template>

                <template v-else-if="item.type === 'shared_review'">
                  <p class="timeline-label">{{ item.label }}</p>
                  <div class="timeline-review-entries">
                    <div v-for="entry in item.entries" :key="entry.key" class="timeline-review-entry">
                      <span class="timeline-entry-label">{{ entry.label }}</span>
                      <div v-if="entry.type === 'scale'" class="timeline-scale"><strong>{{ entry.value }}</strong><span>/ 5</span></div>
                      <blockquote v-else class="quote">{{ entry.value }}</blockquote>
                    </div>
                  </div>
                  <RouterLink :to="{ name: 'plan-detail', params: { id: item.plan_id }, query: { focus: 'review' } }" class="timeline-link">查看复盘 <Icon name="arrow-right" :size="13" /></RouterLink>
                </template>

                <template v-else>
                  <div class="badge-timeline-row">
                    <span class="badge-emblem small"><Icon :name="item.icon || 'star'" :size="22" /></span>
                    <div>
                      <p class="timeline-label">获得纪念徽章「{{ item.name }}」</p>
                      <p class="small muted">{{ item.description }}</p>
                    </div>
                  </div>
                </template>
              </div>
            </article>
          </div>
        </div>
      </div>
    </section>

    <!-- ================= diary ================= -->
    <section v-if="tab === 'diary'" class="tab-panel" role="tabpanel">
      <details v-if="editorMode !== 'edit'" class="mb-14">
        <summary>私人日记 <small>仅自己可见 · 分享规则</small></summary>
        <p class="small muted">分享前可预览并勾选内容。分享后，原文修改不会同步到共同时间线，分享也不会自动授权 AI。</p>
      </details>
      <div v-if="diaryLoading && diaryItems.length === 0 && diarySnapshots.length === 0" class="loading-line"><span class="spinner"></span> 正在打开你的日记本…</div>
      <div v-else-if="diaryError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>日记暂时没有加载出来</h3>
        <p>{{ diaryError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadDiary">重新加载</button>
      </div>
      <template v-else>
        <div :class="['diary-layout',{reading:hasEditor}]">
          <aside class="diary-side">
            <button type="button" class="btn btn-primary btn-block" @click="startNewDiary"><Icon name="plus" :size="16" /> 写一篇新日记</button>
            <div v-if="diaryItems.length === 0" class="diary-empty-list">
              <Icon name="feather" :size="22" />
              <p>还没有日记。<br />写下此刻最真实的感受，只给自己看。</p>
            </div>
            <div v-else class="diary-list">
              <button
                v-for="entry in diaryItems"
                :key="entry.id"
                type="button"
                class="diary-list-item"
                :class="{ active: activeId === entry.id && !isNew }"
                @click="openEntry(entry)"
              >
                <strong>{{entry.extra?.favorite?'★ ':''}}{{ entry.title || "无标题日记" }}</strong>
                <span class="small faint">{{ formatDateTimeShort(entry.updated_at) }}</span>
                <p>{{ excerpt(entry.content, 46) }}</p>
              </button>
            </div>
          </aside>

          <div class="diary-main">
            <button v-if="hasEditor" class="link back-list" @click="cancelEdit();activeId=null">← 日记列表</button>
            <div v-if="!hasEditor" class="empty-state diary-welcome">
              <div class="empty-icon"><Icon name="feather" :size="26" /></div>
              <h3>这里只属于你</h3>
              <p>可以写今天的感受、一次体验后最想记住的瞬间，或者任何不想立刻说出口的话。选择左边的一篇日记继续阅读，或写一篇新的。</p>
            </div>

            <DiaryEditor v-else-if="editorMode==='edit'" :key="activeId||0" :entry="currentEntry" @saved="saved" @cancel="cancelEdit"/>
            <template v-else-if="currentEntry">
              <article class="diary-read-card card">
                <header class="diary-read-head">
                  <div>
                    <h2 class="diary-read-title">{{ currentEntry.title || "无标题日记" }}</h2>
                    <p class="small faint">最后修改：{{ formatDate(currentEntry.updated_at) }} · 仅自己可见</p>
                  </div>
                  <div class="row wrap">
                    <button type="button" class="btn btn-ghost btn-sm" @click="startEdit"><Icon name="edit" :size="14" /> 编辑</button>
                    <details :key="currentEntry.id"><summary class="small">更多操作</summary>
                    <button type="button" class="btn btn-rose btn-sm" @click="deleteDiary"><Icon name="trash" :size="14" /> 删除</button>
                    </details>
                  </div>
                </header>
                <div ref="readingRef" class="diary-reading" @mouseup="captureSelection" @touchend="captureSelection" @keyup="captureSelection">
                  <JournalRead :text="currentEntry.content" :extra="currentEntry.extra"/>
                </div>
                <div class="diary-share-panel">
                  <p v-if="!selectedText" class="small muted">选中部分文字可单独分享。</p>
                  <div v-if="selectedText" class="selected-preview">
                    <span class="small gold">已选中 {{ selectedText.length }} 个字符</span>
                    <p>{{ excerpt(selectedText, 120) }}</p>
                    <button type="button" class="link small" @click="selectedText = ''">清除选择</button>
                  </div>
                  <div class="diary-share-actions">
                    <button type="button" class="btn btn-primary btn-sm" v-if="selectedText.trim()" @click="openPreview('excerpt')">
                      <Icon name="share" :size="14" /> 分享所选文字
                    </button>
                    <button type="button" class="btn btn-soft btn-sm" @click="openPreview('full')">
                      <Icon name="feather" :size="14" /> 分享整篇
                    </button>
                  </div>
                </div>
              </article>
            </template>
          </div>
        </div>

        <details v-if="diarySnapshots.length" class="diary-shared-section card">
          <summary>我的分享与评论 <small>{{ diarySnapshots.length }} 条</small></summary>
          <div class="diary-shared-list">
            <div v-for="snap in diarySnapshots" :key="snap.id" class="diary-shared-item card-soft">
              <div class="row between wrap">
                <span class="small muted">{{ formatDateTimeShort(snap.created_at) }} · {{ snap.kind === "diary_full" ? "整篇" : "片段" }}</span>
                <button type="button" class="btn btn-ghost btn-sm" @click="revokeSnapshot(snap.id, loadDiary)"><Icon name="trash" :size="13" /> 撤回分享</button>
              </div>
              <JournalRead :text="snap.text" :extra="snap.extra" :share="snap.id"/><Discussion :item="snap"/>
            </div>
          </div>
        </details>
      </template>
    </section>

    <!-- ================= reviews list ================= -->
    <section v-if="tab === 'reviews'" class="tab-panel" role="tabpanel">
      <details class="mb-14"><summary>复盘分享规则</summary>
      <div class="notice notice-lilac mb-14"><Icon name="eye" :size="18" /><div>复盘由你们各自独立填写。每一项都由作者本人决定是否分享；未分享的评分不计入平均分，也不会出现在空间成员视图、时间线或徽章中。</div></div>
      </details>
      <div v-if="plansLoading && !plansData" class="loading-line"><span class="spinner"></span> 正在整理复盘…</div>
      <div v-else-if="plansError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>暂时没有加载出来</h3>
        <p>{{ plansError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadPlans">重新加载</button>
      </div>
      <div v-else-if="endedPlans.length === 0" class="empty-state">
        <div class="empty-icon"><Icon name="pen" :size="26" /></div>
        <h3>还没有已结束的计划可以复盘</h3>
        <p>一次探索结束后，你们可以在这里分别回看、填写并逐项选择分享。</p>
        <RouterLink :to="{ name: 'plans' }" class="btn btn-primary btn-sm">查看计划</RouterLink>
      </div>
      <div v-else class="review-plan-list">
        <RouterLink v-for="plan in endedPlans" :key="plan.id" :to="{ name: 'plan-detail', params: { id: plan.id }, query: { focus: 'review' } }" class="review-plan-card card-soft">
          <div class="icon-box lilac"><Icon name="pen" :size="19" /></div>
          <div class="grow">
            <div class="row wrap">
              <h3>{{ plan.title }}</h3>
              <span class="tag" :class="plan.my_review_submitted ? 'tag-green' : 'tag-gold'">{{ plan.my_review_submitted ? "我的复盘已提交" : plan.my_review_status === "draft" ? "我的复盘是草稿" : "待填写我的复盘" }}</span>
            </div>
            <p class="small faint mt-4">结束于 {{ formatDate(plan.ended_at) }} · 仅显示你自己的复盘状态</p>
          </div>
          <Icon name="chevron-right" :size="18" />
        </RouterLink>
        <p class="small faint text-center mt-16">点击任意一份结束的计划，即可填写或回看自己的复盘，并查看空间成员愿意分享的部分。</p>
      </div>
    </section>

    <!-- ================= badges ================= -->
    <section v-if="tab === 'badges'" class="tab-panel" role="tabpanel">
      <Moments/>
      <div v-if="milestonesLoading && !milestones" class="loading-line"><span class="spinner"></span> 正在擦亮纪念徽章…</div>
      <div v-else-if="milestonesError" class="empty-state">
        <div class="empty-icon"><Icon name="alert" :size="24" /></div>
        <h3>里程碑暂时没有加载出来</h3>
        <p>{{ milestonesError }}</p>
        <button type="button" class="btn btn-primary btn-sm" @click="loadMilestones">重新加载</button>
      </div>
      <template v-else-if="milestones">
        <details class="card">
          <summary>自动成就 <small>已点亮 {{ milestones.earned_count }} / {{ milestones.total_count }} 枚徽章</small></summary>
            <p class="small muted">徽章只由共同的经历与主动分享的事实触发，不使用任何未分享的复盘评分或私人日记。</p>
          <div class="milestone-stats">
            <div><strong>{{ milestones.stats.ended_plans }}</strong><span>结束的计划</span></div>
            <div><strong>{{ milestones.stats.shared_snapshots }}</strong><span>分享的日记</span></div>
            <div><strong>{{ milestones.stats.shared_review_items }}</strong><span>分享的复盘项</span></div>
          </div>
        <div class="badge-grid">
          <article v-for="badge in milestones.items" :key="badge.code" class="badge-card" :class="{ earned: badge.awarded }">
            <div class="badge-emblem"><Icon :name="badge.icon || 'star'" :size="28" /></div>
            <div class="grow">
              <div class="row between wrap">
                <h3>{{ badge.name }}</h3>
                <span v-if="badge.awarded" class="tag tag-gold">已获得</span>
                <span v-else class="tag tag-muted"><Icon name="lock" :size="11" /> 尚未点亮</span>
              </div>
              <p>{{ badge.description }}</p>
              <small v-if="badge.awarded">获得于 {{ formatDate(badge.awarded_at, false) }}</small>
            </div>
          </article>
        </div>
        </details>
      </template>
    </section>

    <!-- share preview modal -->
    <Teleport to="body">
      <div v-if="previewOpen && currentEntry" class="modal-backdrop" @click.self="previewOpen = false">
        <div class="modal-card preview-modal" role="dialog" aria-modal="true" aria-label="确认分享预览">
          <div class="modal-head">
            <div>
              <p class="eyebrow">确认分享</p>
              <h2 class="sheet-title">{{ previewMode === "full" ? "分享整篇日记" : "分享选中的文字" }}</h2>
              <p class="sheet-sub">以下是空间成员将看到的全部文字。确认后会以当时的副本保存到共同时间线，之后修改原文不会更新它。</p>
            </div>
            <button type="button" class="btn btn-icon" aria-label="关闭预览" @click="previewOpen = false"><Icon name="x" :size="17" /></button>
          </div>
          <div class="modal-body">
            <p class="small faint mb-8">空间成员将看到以下内容</p>
            <JournalRead :text="previewText" :extra="shared"/>
            <hr>
            <p v-if="currentEntry.extra?.photos?.length">选择要分享的照片（默认不选）</p>
            <div class="row wrap">
              <label v-for="p in currentEntry.extra?.photos" :key="p.id">
                <input type="checkbox" v-model="pictures" :value="p.id">
                <img width="70" :src="photoUrl(p.id)" :alt="p.caption||'照片'">{{p.caption}}
              </label>
            </div>
            <div class="row wrap">
             <template v-for="(label,key) in labels" :key="key"><label v-if="currentEntry.extra?.[key]"><input type="checkbox" :value="key" v-model="fields">{{label}}</label></template>
             <label><input type="checkbox" v-model="discussion">允许评论</label>
            </div>
            <p class="small muted mt-12">按空间和收件人的设置，分享的文字可能推送到外部平台。撤回分享无法收回已送达的消息。</p>
            <p class="small faint mt-12"><Icon name="shield" :size="12" /> 分享给空间成员不会自动允许 AI 使用这段文字。</p>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" :disabled="sharing" @click="previewOpen = false">取消</button>
            <button type="button" class="btn btn-primary" :disabled="sharing" @click="confirmShare">
              <span v-if="sharing" class="spinner"></span><Icon v-else name="share" :size="15" /> 确认分享
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.tabs { margin-bottom: 15px; }
.mb-14 { margin-bottom: 14px; }
.records-page :deep(.empty-icon) { }

/* timeline */
.timeline { position: relative; }
.timeline-day { margin-bottom: 20px; }
.timeline-day-label { display: flex; align-items: center; gap: 10px; margin: 0 4px 10px; font-family: var(--font-serif); font-size: 14px; color: var(--gold); letter-spacing: 0.06em; }
.timeline-day-label::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, rgba(245, 206, 134, 0.25), transparent); }
.timeline-day-items { display: flex; flex-direction: column; gap: 11px; position: relative; padding-left: 8px; }
.timeline-item { display: flex; gap: 12px; position: relative; }
.timeline-item::before { content: ""; position: absolute; left: 16px; top: 34px; bottom: -12px; width: 1px; background: linear-gradient(180deg, rgba(188, 179, 240, 0.22), transparent); }
.timeline-item:last-child::before { display: none; }
.timeline-marker { width: 33px; height: 33px; flex: none; border-radius: 50%; display: grid; place-items: center; color: var(--gold); background: #211d49; border: 1px solid rgba(245, 206, 134, 0.24); box-shadow: 0 0 18px rgba(245, 206, 134, 0.1); z-index: 1; }
.timeline-item.type-snapshot .timeline-marker { color: #e6c1ff; border-color: rgba(188, 179, 240, 0.3); }
.timeline-item.type-shared_review .timeline-marker { color: #ffc5d1; border-color: rgba(243, 163, 181, 0.3); }
.timeline-item.type-badge .timeline-marker { color: #2b1c0d; background: linear-gradient(135deg, #ffe7b0, #e1b265); border-color: transparent; }
.timeline-card { flex: 1; min-width: 0; padding: 13px 15px; background: rgba(255, 255, 255, 0.035); }
.timeline-kind { font-size: 10.5px; letter-spacing: 0.14em; color: var(--faint); }
.timeline-label { margin: 5px 0 0; font-family: var(--font-serif); font-size: 15.5px; line-height: 1.55; color: #f8efdf; }
.timeline-quote { margin-top: 8px; }
.timeline-link { display: inline-flex; align-items: center; gap: 4px; margin-top: 9px; color: var(--gold); font-size: 12px; }
.timeline-link:hover { text-decoration: underline; text-underline-offset: 3px; }
.timeline-review-entries { display: grid; gap: 7px; margin-top: 9px; }
.timeline-review-entry { padding: 9px 11px; border-radius: 12px; border: 1px solid rgba(255, 255, 255, 0.06); background: rgba(0, 0, 0, 0.14); }
.timeline-entry-label { display: block; margin-bottom: 3px; font-size: 11px; color: #ffd6df; letter-spacing: 0.03em; }
.timeline-scale { display: flex; align-items: baseline; gap: 3px; }
.timeline-scale strong { font-family: Georgia, serif; font-size: 22px; font-weight: 500; color: #fff0d1; }
.timeline-scale span { font-size: 11px; color: var(--faint); }
.badge-timeline-row { display: flex; align-items: center; gap: 12px; margin-top: 7px; }
.badge-emblem { width: 52px; height: 52px; flex: none; border-radius: 50%; display: grid; place-items: center; color: var(--gold); background: radial-gradient(circle at 35% 28%, rgba(255, 231, 176, 0.28), rgba(245, 206, 134, 0.06) 70%); border: 1px solid rgba(245, 206, 134, 0.32); box-shadow: 0 0 24px rgba(245, 206, 134, 0.14); }
.badge-emblem.small { width: 43px; height: 43px; }

/* diary */
.diary-layout { display: grid; gap: 14px; grid-template-columns: 1fr; align-items: start; }
@media (min-width: 760px) { .diary-layout { grid-template-columns: 250px 1fr; } }
.diary-side { display: flex; flex-direction: column; gap: 10px; }
.diary-list { display: flex; flex-direction: column; gap: 6px; max-height: 480px; overflow-y: auto; padding-right: 3px; }
.diary-list-item { text-align: left; padding: 11px 12px; border-radius: 14px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); transition: all 0.18s ease; width: 100%; }
.diary-list-item:hover { border-color: rgba(188, 179, 240, 0.3); }
.diary-list-item.active { border-color: rgba(245, 206, 134, 0.36); background: rgba(245, 206, 134, 0.055); }
.diary-list-item strong { display: block; font-family: var(--font-serif); font-weight: 500; font-size: 14px; color: #f8eedf; line-height: 1.5; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.diary-list-item .small { display: block; font-size: 10.5px; margin-top: 1px; }
.diary-list-item p { margin: 5px 0 0; font-size: 11.5px; color: var(--muted); line-height: 1.55; }
.diary-empty-list { text-align: center; padding: 24px 12px; color: var(--faint); font-size: 12px; line-height: 1.7; border: 1px dashed rgba(188, 179, 240, 0.18); border-radius: 16px; }
.diary-empty-list .icon { color: var(--gold); margin-bottom: 4px; opacity: 0.8; }
.diary-main,.diary-side { min-width:0 }
.back-list{display:none}
@media(max-width:759px){
 .diary-layout.reading .diary-side,.diary-layout:not(.reading) .diary-main{display:none}
 .back-list{display:block;margin-bottom:12px}
}
.diary-welcome { padding: 44px 22px; }
.diary-editor { padding: 18px; }
.diary-editor-actions { display: flex; justify-content: flex-end; gap: 9px; margin-top: 13px; flex-wrap: wrap; }
.diary-read-card { padding: 20px; }
.diary-read-head { display: flex; justify-content: space-between; gap: 10px; align-items: flex-start; flex-wrap: wrap; margin-bottom: 13px; }
.diary-read-title { margin: 0 0 4px; font-family: var(--font-serif); font-size: 23px; font-weight: 600; color: #fff5e4; line-height: 1.4; letter-spacing: 0.02em; overflow-wrap: anywhere; }
.diary-reading { padding: 15px 16px; border-radius: 15px; border: 1px solid var(--line); background: rgba(7, 7, 24, 0.38); white-space: pre-wrap; overflow-wrap: anywhere; font-family: var(--font-serif); line-height: 1.95; font-size: 15px; color: #eee7fb; user-select: text; -webkit-user-select: text; cursor: text; }
.diary-share-panel { margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--line); }
.diary-share-panel .eyebrow { margin-bottom: 5px; }
.diary-share-panel > p.small { margin: 0 0 10px; line-height: 1.7; }
.selected-preview { padding: 10px 12px; border-radius: 13px; border: 1px solid rgba(245, 206, 134, 0.25); background: rgba(245, 206, 134, 0.055); margin-bottom: 10px; }
.selected-preview p { margin: 4px 0 5px; font-size: 12px; color: #e8e0f5; line-height: 1.7; }
.diary-share-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.diary-shared-section { margin-top: 22px; }
.diary-shared-list { display: grid; gap: 9px; }
.diary-shared-item { padding: 12px 14px; }
.diary-shared-item .quote { font-size: 13px; }
.preview-modal { max-width: 580px; }
.preview-text { margin: 0; max-height: 45dvh; overflow-y: auto; }

/* review list */
.review-plan-list { display: grid; gap: 9px; }
.review-plan-card { display: flex; align-items: center; gap: 12px; padding: 14px 15px; transition: border-color 0.2s ease, background 0.2s ease; }
.review-plan-card:hover { border-color: rgba(188, 179, 240, 0.3); background: rgba(255, 255, 255, 0.05); }
.review-plan-card h3 { margin: 0; font-family: var(--font-serif); font-size: 16px; font-weight: 500; color: #f8efdf; line-height: 1.5; }
.review-plan-card > .icon { color: var(--faint); flex: none; }

/* badges */
.milestone-hero { display: flex; gap: 18px; justify-content: space-between; align-items: center; flex-wrap: wrap; padding: 21px; margin-bottom: 14px; border-color: rgba(245, 206, 134, 0.25); background: radial-gradient(420px 200px at 90% 0%, rgba(245, 206, 134, 0.12), transparent 70%), linear-gradient(155deg, rgba(54, 42, 80, 0.68), rgba(22, 19, 54, 0.88)); }
.milestone-hero h2 { margin: 0 0 6px; font-family: var(--font-serif); font-size: clamp(21px, 4vw, 26px); font-weight: 600; color: #fff3db; line-height: 1.45; letter-spacing: 0.02em; }
.milestone-hero p { margin: 0; line-height: 1.75; max-width: 52ch; }
.milestone-stats { display: flex; gap: 18px; flex-wrap: wrap; }
.milestone-stats div { display: flex; flex-direction: column; align-items: center; min-width: 66px; }
.milestone-stats strong { font-family: Georgia, serif; font-size: 27px; font-weight: 500; color: var(--gold); line-height: 1.2; }
.milestone-stats span { font-size: 10.5px; color: var(--faint); white-space: nowrap; }
.badge-grid { display: grid; gap: 10px; grid-template-columns: 1fr; }
@media (min-width: 640px) { .badge-grid { grid-template-columns: 1fr 1fr; } }
.badge-card { display: flex; gap: 13px; align-items: flex-start; padding: 16px; border-radius: 20px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); opacity: 0.68; transition: opacity 0.2s ease, border-color 0.2s ease; }
.badge-card.earned { opacity: 1; border-color: rgba(245, 206, 134, 0.26); background: linear-gradient(155deg, rgba(63, 49, 74, 0.62), rgba(24, 21, 56, 0.85)); box-shadow: 0 10px 30px rgba(3, 4, 18, 0.2); }
.badge-card:not(.earned) .badge-emblem { filter: grayscale(1); opacity: 0.45; box-shadow: none; }
.badge-card h3 { margin: 0; font-family: var(--font-serif); font-size: 17px; font-weight: 500; color: #fbf1e0; line-height: 1.5; }
.badge-card p { margin: 5px 0 5px; font-size: 12px; color: var(--muted); line-height: 1.7; }
.badge-card small { font-size: 10.5px; color: var(--gold); letter-spacing: 0.03em; }
@media (max-width: 759px) {
  /* reserve the bottom-right corner for the global assistant orb */
  .diary-share-actions, .diary-editor-actions { padding-right: 66px; }
}
</style>
