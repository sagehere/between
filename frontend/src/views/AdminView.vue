<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { del, errorMessage, get, patch, post, put } from "../api";
import { spacePath, toast } from "../store";
import Icon from "../components/Icon.vue";

type Kind = "lessons" | "topics" | "creatives" | "templates";
import PushAdmin from "../components/PushAdmin.vue";

import AiAdmin from "../components/AiAdmin.vue";

type MainTab = "ai" | "push" | "content" | "candidates" | "library";

const kinds: { key: Kind; label: string; singular: string; icon: string }[] = [
  { key: "lessons", label: "课程", singular: "课程", icon: "book" },
  { key: "topics", label: "偏好主题", singular: "偏好主题", icon: "layers" },
  { key: "creatives", label: "创意", singular: "创意", icon: "sparkle" },
  { key: "templates", label: "复盘模板", singular: "复盘模板", icon: "pen" },
];
const candidateKindLabels: Record<string, string> = { lesson: "课程", creative: "创意", topic: "偏好主题", template: "复盘模板" };
const candidateToKind: Record<string, Kind> = { lesson: "lessons", creative: "creatives", topic: "topics", template: "templates" };
const lessonCategories = ["入门认知", "信任与沟通", "角色探索", "心理与情绪", "氛围与仪式感", "用品知识", "安全教育", "结束关怀"];
const topicCategories = ["入门与好奇", "沟通与信任", "角色与情境", "感官与氛围", "仪式与游戏", "身体与安全", "心理与情感", "结束与关怀"];
const creativeCategories = ["沟通与仪式", "氛围与感官", "角色与游戏", "身体与关怀"];

const overview = ref<any>(null);
const loading = ref(true);
const error = ref("");
const mainTab = ref<MainTab>("content");
const kind = ref<Kind>("lessons");
const items = ref<any[]>([]);
const itemsLoading = ref(false);
const itemsError = ref("");
const contentSearch = ref("");

const selected = ref<string[]>([]);
const batchBusy = ref(false);
watch([kind, contentSearch, items], () => { selected.value = []; });

async function batch(action: "show" | "hide" | "delete") {
  if (batchBusy.value || !selected.value.length) return;
  const ids = [...selected.value];
  const builtins = items.value.filter(i => i.is_builtin && ids.includes(i.id)).length;
  if (action === "delete" && !window.confirm(`确认从全站删除 ${ids.length} 项（含 ${builtins} 项内置内容）？所有空间都会受影响，删除后无法恢复。`)) return;
  batchBusy.value = true;
  try {
    await post("/api/admin/content/" + kind.value + "/batch", {action, ids});
    selected.value = [];
    await Promise.all([loadItems(), loadOverview()]);
    toast("已处理 " + ids.length + " 项", "success");
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    batchBusy.value = false;
  }
}

async function loadOverview() {
  overview.value = await get("/api/admin/overview");
}

async function loadItems() {
  const requested = kind.value;
  itemsLoading.value = true;
  itemsError.value = "";
  try {
    const data = await get(`/api/admin/content/${kind.value}`);
    if (requested === kind.value) items.value = data.items || [];
  } catch (e: any) {
    if (requested === kind.value) itemsError.value = errorMessage(e);
  } finally {
    if (requested === kind.value) itemsLoading.value = false;
  }
}

async function loadInitial() {
  loading.value = true;
  error.value = "";
  try {
    await Promise.all([loadOverview(), loadItems()]);
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

onMounted(loadInitial);
watch(kind, () => {
  contentSearch.value = "";
  loadItems();
});

const currentKind = computed(() => kinds.find((k) => k.key === kind.value)!);
const filteredItems = computed<any[]>(() => {
  const q = contentSearch.value.trim().toLowerCase();
  if (!q) return items.value;
  return items.value.filter((item: any) => {
    const title = (kind.value === "templates" ? item.name : item.title) || "";
    return `${title} ${item.category || ""} ${item.description || item.summary || ""}`.toLowerCase().includes(q);
  });
});

function itemTitle(item: any, k: Kind): string {
  return k === "templates" ? item.name : item.title;
}
function itemCategory(item: any, k: Kind): string {
  if (k === "templates") return `${item.items?.length || 0} 个条目`;
  return item.category || "";
}
function itemSubtitle(item: any, k: Kind): string {
  if (k === "templates") return item.description || "";
  return item.summary || item.intro || item.description || "";
}

// ------------------------------ editor ------------------------------
const editorOpen = ref(false);
const editorMode = ref<"create" | "edit">("create");
const editorKind = ref<Kind>("lessons");
const editorId = ref("");
const editorData = ref<any>({});
const editorSources = ref<{ title: string; url: string }[]>([]);
const editorTags = ref("");
const editorTopicIds = ref("");
const editorLessonIds = ref("");
const editorItems = ref<any[]>([]);
const editorError = ref("");
const saving = ref(false);

function defaultEditor(k: Kind): any {
  if (k === "lessons") {
    return {
      title: "", category: "入门认知", summary: "", content: "", discussion_prompt: "", safety_note: "",
      is_safety: false, safety_reviewed: false, level: 1, duration_min: 6, is_published: false, ai_assisted: false,
    };
  }
  if (k === "topics") {
    return { title: "", category: "入门与好奇", intro: "", caution: "", discussion: "", is_published: true, ai_assisted: false };
  }
  if (k === "creatives") {
    return { title: "", description: "", category: "沟通与仪式", intensity: 1, caution: "", is_published: true, ai_assisted: false };
  }
  return { name: "", description: "", is_published: true };
}

function parseList(text: string): string[] {
  return Array.from(new Set(text.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean)));
}

function openCreate(k: Kind) {
  editorKind.value = k;
  editorMode.value = "create";
  editorId.value = "";
  editorData.value = defaultEditor(k);
  editorSources.value = [{ title: "", url: "" }];
  editorTags.value = "";
  editorTopicIds.value = "";
  editorLessonIds.value = "";
  editorItems.value = k === "templates" ? [{ key: "comfort", label: "舒适度", type: "scale", min: 1, max: 5, hint: "" }] : [];
  editorError.value = "";
  editorOpen.value = true;
}

function openEdit(k: Kind, item: any) {
  editorKind.value = k;
  editorMode.value = "edit";
  editorId.value = item.id;
  editorData.value = defaultEditor(k);
  if (k === "lessons") {
    Object.assign(editorData.value, {
      title: item.title, category: item.category, summary: item.summary || "", content: item.content || "",
      discussion_prompt: item.discussion_prompt || "", safety_note: item.safety_note || "", is_safety: !!item.is_safety,
      safety_reviewed: !!item.safety_reviewed, level: item.level, duration_min: item.duration_min,
      is_published: !!item.is_published, ai_assisted: !!item.ai_assisted,
    });
    editorSources.value = (item.sources || []).map((s: any) => ({ title: s.title || "", url: s.url || "" }));
    if (!editorSources.value.length) editorSources.value = [{ title: "", url: "" }];
  } else if (k === "topics") {
    Object.assign(editorData.value, {
      title: item.title, category: item.category, intro: item.intro || "", caution: item.caution || "",
      discussion: item.discussion || "", is_published: !!item.is_published, ai_assisted: !!item.ai_assisted,
    });
    editorLessonIds.value = (item.lesson_ids || []).join(", ");
  } else if (k === "creatives") {
    Object.assign(editorData.value, {
      title: item.title, description: item.description || "", category: item.category, intensity: item.intensity,
      caution: item.caution || "", is_published: !!item.is_published, ai_assisted: !!item.ai_assisted,
    });
    editorTags.value = (item.tags || []).join(", ");
    editorTopicIds.value = (item.topic_ids || []).join(", ");
  } else {
    Object.assign(editorData.value, { name: item.name, description: item.description || "", is_published: !!item.is_published });
    editorItems.value = (item.items || []).map((x: any) => ({ ...x }));
  }
  editorError.value = "";
  editorOpen.value = true;
}

function addSource() {
  editorSources.value.push({ title: "", url: "" });
}
function removeSource(index: number) {
  editorSources.value.splice(index, 1);
  if (!editorSources.value.length) editorSources.value.push({ title: "", url: "" });
}
function addTemplateItem() {
  editorItems.value.push({ key: "", label: "", type: "text", hint: "" });
}
function removeTemplateItem(index: number) {
  editorItems.value.splice(index, 1);
}

function buildPayload(): any {
  const k = editorKind.value;
  const d = editorData.value;
  if (k === "lessons") {
    return {
      title: d.title, category: d.category, summary: d.summary, content: d.content,
      discussion_prompt: d.discussion_prompt, safety_note: d.safety_note,
      sources: editorSources.value.filter((s) => s.url || s.title).map((s) => ({ title: s.title.trim(), url: s.url.trim() })),
      is_safety: !!d.is_safety, safety_reviewed: !!d.safety_reviewed,
      level: Number(d.level), duration_min: Number(d.duration_min),
      is_published: !!d.is_published, ai_assisted: !!d.ai_assisted,
    };
  }
  if (k === "topics") {
    return {
      title: d.title, category: d.category, intro: d.intro, caution: d.caution, discussion: d.discussion,
      lesson_ids: parseList(editorLessonIds.value), is_published: !!d.is_published, ai_assisted: !!d.ai_assisted,
    };
  }
  if (k === "creatives") {
    return {
      title: d.title, description: d.description, category: d.category, intensity: Number(d.intensity),
      caution: d.caution, tags: parseList(editorTags.value), topic_ids: parseList(editorTopicIds.value),
      is_published: !!d.is_published, ai_assisted: !!d.ai_assisted,
    };
  }
  return {
    name: d.name, description: d.description, is_published: !!d.is_published,
    items: editorItems.value.map((item: any) => {
      const normalized: any = { key: (item.key || "").trim(), label: (item.label || "").trim(), type: item.type };
      if (item.hint) normalized.hint = item.hint;
      if (item.type === "scale") {
        normalized.min = Number(item.min ?? 1);
        normalized.max = Number(item.max ?? 5);
      }
      return normalized;
    }),
  };
}

async function saveEditor() {
  if (saving.value) return;
  editorError.value = "";
  saving.value = true;
  try {
    const payload = buildPayload();
    if (editorMode.value === "create") {
      await post(`/api/admin/content/${editorKind.value}`, payload);
      toast("已新增内容，已进入正式内容库。", "success");
    } else {
      await put(`/api/admin/content/${editorKind.value}/${editorId.value}`, payload);
      toast("内容已更新。", "success");
    }
    editorOpen.value = false;
    if (kind.value !== editorKind.value) kind.value = editorKind.value;
    else await loadItems();
    await loadOverview();
  } catch (e: any) {
    editorError.value = errorMessage(e);
  } finally {
    saving.value = false;
  }
}

async function togglePublish(item: any) {
  try {
    await patch(`/api/admin/content/${kind.value}/${item.id}/visibility`, { is_published: !item.is_published });
    toast(item.is_published ? "已隐藏，普通成员不再看到它。" : "已设为可见。", "success");
    await Promise.all([loadItems(), loadOverview()]);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function removeItem(item: any) {
  const title = itemTitle(item, kind.value);
  if (!window.confirm(`确定删除${item.is_builtin ? "内置条目" : "条目"}「${title}」吗？此操作影响所有空间，删除后无法恢复。`)) return;
  try {
    await del(`/api/admin/content/${kind.value}/${item.id}`);
    toast("已删除。", "success");
    await Promise.all([loadItems(), loadOverview()]);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

// ------------------------------ candidates ------------------------------
const candidates = ref<any[]>([]);
const candidatesLoading = ref(false);
const candidatesError = ref("");
const candidatesStatus = ref("pending");
const generateForm = reactive({ kind: "lesson", instructions: "", count: 2 });
const completed = ref(0);
const generating = ref(false);
const generateError = ref("");
const candidateOpen = ref(false);
const candidateTarget = ref<any>(null);
const candidateJson = ref("");
const candidateError = ref("");
const candidateBusy = ref("");

async function loadCandidates() {
  candidatesLoading.value = true;
  candidatesError.value = "";
  try {
    const query = candidatesStatus.value === "all" ? "" : `?status=${candidatesStatus.value}`;
    candidates.value = (await get(`/api/admin/candidates${query}`)).items || [];
  } catch (e: any) {
    candidatesError.value = errorMessage(e);
  } finally {
    candidatesLoading.value = false;
  }
}

async function generateCandidates() {
  if (generating.value) return;
  generateError.value = "";
  const count = Number(generateForm.count);
  if (!Number.isInteger(count) || count < 1 || count > 5) {
    generateError.value = "请输入 1 到 5 之间的整数";
    return;
  }
  generating.value = true;
  completed.value = 0;
  const batch = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, "0")).join("");
  let active = true;
  async function poll() {
    try {
      const progress = await get("/api/admin/candidates/progress/" + batch);
      if (active) completed.value = progress.completed;
    } catch { /* Generation continues when progress is unavailable. */ }
    if (active) timer = window.setTimeout(poll, 2500);
  }
  let timer = window.setTimeout(poll, 2500);
  try {
    const data = await post("/api/admin/candidates/generate", {
      kind: generateForm.kind,
      instructions: generateForm.instructions,
      count, batch,
    });
    completed.value = data.items.length;
    if (completed.value < count) {
      generateForm.count = count - completed.value;
      generateError.value = `已保存 ${completed.value} 条，剩余 ${generateForm.count} 条。已调整数量，可重新生成剩余条目。`;
    } else toast(`已生成 ${count} 条候选稿，等待人工审核。`, "success");
    candidatesStatus.value = "pending";
    await Promise.all([loadCandidates(), loadOverview()]);
  } catch (e: any) {
    generateError.value = errorMessage(e);
  } finally {
    active = false;
    window.clearTimeout(timer);
    generating.value = false;
  }
}

function candidateTitle(candidate: any): string {
  return candidate.payload?.title || candidate.payload?.name || "未命名候选稿";
}
function candidateKindLabel(k: string): string {
  return candidateKindLabels[k] || k;
}
function candidateStatusLabel(status: string): string {
  return status === "pending" ? "待审核" : status === "approved" ? "已收录" : status === "rejected" ? "已拒绝" : status;
}

function openCandidate(candidate: any) {
  candidateTarget.value = candidate;
  candidateJson.value = JSON.stringify(candidate.payload, null, 2);
  candidateError.value = "";
  candidateOpen.value = true;
}

function parseCandidateJson(): any | null {
  try {
    const parsed = JSON.parse(candidateJson.value);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      candidateError.value = "候选稿内容必须是一个 JSON 对象。";
      return null;
    }
    return parsed;
  } catch (e: any) {
    candidateError.value = "JSON 格式不正确：" + (e?.message || "无法解析");
    return null;
  }
}

async function saveCandidate() {
  if (!candidateTarget.value) return;
  candidateError.value = "";
  const payload = parseCandidateJson();
  if (!payload) return;
  candidateBusy.value = "save";
  try {
    const updated = await put(`/api/admin/candidates/${candidateTarget.value.id}`, { payload });
    candidateTarget.value = updated;
    const idx = candidates.value.findIndex((c) => c.id === updated.id);
    if (idx >= 0) candidates.value[idx] = updated;
    toast("候选稿修改已保存，尚未进入正式内容库。", "success");
  } catch (e: any) {
    candidateError.value = errorMessage(e);
  } finally {
    candidateBusy.value = "";
  }
}

async function approveCandidate() {
  if (!candidateTarget.value) return;
  candidateError.value = "";
  const payload = parseCandidateJson();
  if (!payload) return;
  candidateBusy.value = "approve";
  try {
    const data = await post(`/api/admin/candidates/${candidateTarget.value.id}/approve`, {
      payload,
      note: "管理者预览、修改并确认收录",
    });
    toast(`已收录「${data.item?.title || data.item?.name || candidateTitle(candidateTarget.value)}」到正式内容库。`, "success");
    candidateOpen.value = false;
    await Promise.all([loadCandidates(), loadOverview()]);
    const targetKind = candidateToKind[candidateTarget.value.kind];
    if (targetKind === kind.value) await loadItems();
  } catch (e: any) {
    candidateError.value = errorMessage(e);
  } finally {
    candidateBusy.value = "";
  }
}

async function removeCandidate(candidate: any) {
  if (!window.confirm("永久删除候选稿「" + candidateTitle(candidate) + "」和审核备注？已收录的正式内容会保留。")) return;
  try {
    await del("/api/admin/candidates/" + candidate.id);
    await Promise.all([loadCandidates(), loadOverview()]);
    toast("候选稿已删除", "success");
  } catch (e) {
    toast(errorMessage(e), "error");
  }
}

async function rejectCandidate(candidate: any) {
  if (!window.confirm(`确定拒绝候选稿「${candidateTitle(candidate)}」吗？它不会被收录进正式内容库。`)) return;
  try {
    await post(`/api/admin/candidates/${candidate.id}/reject`, { note: "管理者拒绝" });
    toast("已拒绝该候选稿。", "success");
    if (candidateOpen.value) candidateOpen.value = false;
    await Promise.all([loadCandidates(), loadOverview()]);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

// ------------------------------ import / export ------------------------------
const exporting = ref(false);
const importMode = ref<"merge" | "replace">("merge");
const importFileName = ref("");
const importParsed = ref<any>(null);
const importError = ref("");
const importing = ref(false);

async function exportLibrary() {
  if (exporting.value) return;
  exporting.value = true;
  try {
    const data = await get("/api/admin/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `between-content-library-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    toast(`已导出内容库：${data.counts.lessons} 节课程、${data.counts.topics} 张偏好主题、${data.counts.creatives} 张创意、${data.counts.review_templates} 套模板。`, "success", 4200);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    exporting.value = false;
  }
}

async function onImportFile(event: Event) {
  importError.value = "";
  importParsed.value = null;
  importFileName.value = "";
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    const data = JSON.parse(text);
    if (!data || data.format !== "between-content-library") {
      throw new Error("这不是「之间」导出的内容库文件（缺少 format 标记）");
    }
    importParsed.value = data;
    importFileName.value = file.name;
  } catch (e: any) {
    importError.value = e?.message || "无法读取导入文件";
  }
}

async function doImport() {
  if (!importParsed.value || importing.value) return;
  if (importMode.value === "replace" && !window.confirm("替换模式会用导入文件整体替换当前教学内容与创意素材（不影响任何个人数据）。确定继续吗？")) return;
  importing.value = true;
  importError.value = "";
  try {
    const data = await post("/api/admin/import", { mode: importMode.value, data: importParsed.value });
    toast(`导入完成：${data.counts.lessons} 节课程、${data.counts.topics} 张主题、${data.counts.creatives} 张创意、${data.counts.review_templates} 套模板。`, "success", 4200);
    importParsed.value = null;
    importFileName.value = "";
    await Promise.all([loadOverview(), loadItems(), loadCandidates()]);
  } catch (e: any) {
    importError.value = errorMessage(e);
  } finally {
    importing.value = false;
  }
}

function switchMain(next: MainTab) {
  mainTab.value = next;
  if (next === "candidates") loadCandidates();
}

const pendingCount = computed(() => overview.value?.pending_candidates ?? 0);
</script>

<template>
  <div class="page admin-page">
    <RouterLink :to="spacePath('me')" class="back-link"><Icon name="chevron-left" :size="16" /> 返回我的</RouterLink>

    <div class="page-head">
      <div>
        <p class="eyebrow"><Icon name="settings" :size="14" /> 内容后台</p>
        <h1 class="page-title">内容与审核</h1>
        <RouterLink to="/privacy#maintenance">系统数据维护</RouterLink>
        <p class="page-sub">维护中文课程、偏好主题、创意与复盘模板；生成并审核 AI 候选内容。这里的一切只涉及教学与创意素材，永远不包含个人日记、问卷答案或复盘记录。</p>
      </div>
    </div>

    <div v-if="loading" class="loading-line"><span class="spinner"></span> 正在打开内容后台…</div>
    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>后台暂时没有加载出来</h3>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary btn-sm" @click="loadInitial">重新加载</button>
    </div>

    <template v-else-if="overview">
      <details>
        <summary>内容发布统计</summary>
      <div class="overview-grid">
        <div v-for="k in kinds" :key="k.key" class="overview-card card-soft">
          <span class="overview-icon"><Icon :name="k.icon" :size="19" /></span>
          <div><strong>{{ overview.counts[k.key].total }}</strong><span>{{ k.label }} · 已发布 {{ overview.counts[k.key].published }}</span></div>
        </div>
      </div>
      </details>
      <div class="admin-tabs chip-scroll">
        <button type="button" class="chip" :class="{ active: mainTab === 'content' }" @click="switchMain('content')"><Icon name="layers" :size="15" /> 内容库</button>
        <button type="button" class="chip" :class="{ active: mainTab === 'candidates' }" @click="switchMain('candidates')">
          <Icon name="sparkle" :size="15" /> AI 候选稿
          <span v-if="pendingCount" class="pending-dot">{{ pendingCount }}</span>
        </button>
        <button type="button" class="chip" :class="{ active: mainTab === 'library' }" @click="switchMain('library')"><Icon name="upload" :size="15" /> 导入 / 导出</button>
        <button type="button" class="chip" :class="{ active: mainTab === 'ai' }" @click="switchMain('ai')">AI 服务</button>
        <button type="button" class="chip" :class="{ active: mainTab === 'push' }" @click="switchMain('push')">推送配置</button>
      </div>
      <AiAdmin v-if="mainTab === 'ai'" :config="overview.ai" @saved="loadOverview" />
      <PushAdmin v-if="mainTab === 'push'" />

      <!-- ============ content ============ -->
      <section v-if="mainTab === 'content'" class="admin-panel">
        <div class="chip-scroll kind-tabs">
          <button v-for="k in kinds" :key="k.key" type="button" class="chip chip-soft" :class="{ active: kind === k.key }" @click="kind = k.key">
            <Icon :name="k.icon" :size="15" /> {{ k.label }} <small>{{ overview.counts[k.key].total }}</small>
          </button>
        </div>
        <div class="admin-toolbar">
          <label class="search-box grow">
            <Icon name="search" :size="17" />
            <input v-model="contentSearch" type="search" :placeholder="`搜索${currentKind.label}…`" aria-label="搜索内容" />
          </label>
          <button type="button" class="btn btn-primary btn-sm" @click="openCreate(kind)"><Icon name="plus" :size="15" /> 新增{{ currentKind.singular }}</button>
        </div>
        <div v-if="!itemsLoading && !itemsError && filteredItems.length" class="row wrap mb-12">
          <label class="inline-check"><input type="checkbox" :checked="selected.length===filteredItems.length"
            @change="selected = selected.length===filteredItems.length ? [] : filteredItems.map(i=>i.id)" />
            {{ contentSearch ? "全选筛选结果" : "全选" }}</label>
          <template v-if="selected.length">
            <span class="small">已选 {{ selected.length }} 项</span>
            <button class="btn btn-ghost btn-sm" @click="selected=[]">取消选择</button>
            <button class="btn btn-soft btn-sm" :disabled="batchBusy" @click="batch('show')">批量显示</button>
            <button class="btn btn-soft btn-sm" :disabled="batchBusy" @click="batch('hide')">批量隐藏</button>
            <button class="btn btn-rose btn-sm" :disabled="batchBusy" @click="batch('delete')">批量删除</button>
          </template>
        </div>
        <div v-if="itemsLoading" class="loading-line"><span class="spinner"></span> 正在读取内容…</div>
        <div v-else-if="itemsError" class="empty-state">
          <h3>内容暂时没有加载出来</h3>
          <p>{{ itemsError }}</p>
          <button type="button" class="btn btn-primary btn-sm" @click="loadItems">重新加载</button>
        </div>
        <div v-else-if="filteredItems.length === 0" class="empty-state">
          <div class="empty-icon"><Icon name="layers" :size="24" /></div>
          <h3>没有找到内容</h3>
          <p>换一个搜索词，或者新增一条{{ currentKind.singular }}。</p>
        </div>
        <div v-else class="admin-list">
          <article v-for="item in filteredItems" :key="item.id" class="admin-row card-soft" :class="{ hidden: !item.is_published }">
            <div class="admin-row-main">
              <div class="row wrap">
                <input type="checkbox" v-model="selected" :value="item.id" :aria-label="'选择'+itemTitle(item, kind)" />
                <h3>{{ itemTitle(item, kind) }}</h3>
                <span v-if="item.is_builtin" class="tag tag-lilac">内置</span>
                <span v-if="item.ai_assisted" class="tag tag-rose">AI 辅助 · 已审核收录</span>
                <span v-if="!item.is_published" class="tag tag-muted"><Icon name="eye-off" :size="11" /> 已隐藏</span>
                <span v-if="kind === 'lessons' && item.is_safety" class="tag" :class="item.safety_reviewed ? 'tag-green' : 'tag-rose'">
                  <Icon name="shield" :size="11" /> {{ item.safety_reviewed ? "安全 · 来源已核验" : "安全 · 尚未核验" }}
                </span>
                <span v-if="item.id" class="id-chip">{{ item.id }}</span>
              </div>
              <p class="admin-row-meta">{{ itemCategory(item, kind) }}<template v-if="item.ai_assisted"> · 由 AI 辅助生成，经人工确认收录</template></p>
              <p class="admin-row-sub">{{ itemSubtitle(item, kind) }}</p>
            </div>
            <div class="admin-row-actions">
              <button type="button" class="btn btn-ghost btn-sm" @click="openEdit(kind, item)"><Icon name="edit" :size="14" /> 编辑</button>
              <button type="button" class="btn btn-ghost btn-sm" @click="togglePublish(item)"><Icon :name="item.is_published ? 'eye-off' : 'eye'" :size="14" /> {{ item.is_published ? "隐藏" : "显示" }}</button>
              <button type="button" class="btn btn-rose btn-sm" @click="removeItem(item)"><Icon name="trash" :size="14" /> 删除</button>
            </div>
          </article>
        </div>
      </section>

      <!-- ============ candidates ============ -->
      <section v-if="mainTab === 'candidates'" class="admin-panel">
        <div class="notice notice-lilac mb-12">
          <Icon name="sparkle" :size="18" />
          <div><strong>AI 只能生成候选稿，不能直接入库。</strong> 候选内容不会出现在普通成员的页面里；只有在管理者预览、修改并确认收录后，才会进入正式内容库。安全类课程还必须人工核验来源，标记「安全内容已核验」并填写可访问的来源链接。AI 服务不可用时，内置内容与管理功能仍然正常。</div>
        </div>
        <details class="card generate-card">
          <summary>生成 AI 候选稿</summary>
          <div class="row between wrap mb-8">
            <div>
              <h3 class="generate-title"><Icon name="sparkle" :size="18" /> 让 AI 生成候选内容</h3>
              <p class="small muted">仅把管理者的指令与公开的内容标题发送给 AI，不包含任何个人数据。</p>
            </div>
            <span class="tag" :class="overview.ai.configured ? 'tag-green' : 'tag-muted'">{{ overview.ai.configured ? `已配置 ${overview.ai.model || ""}` : "AI 接口未配置" }}</span>
          </div>
          <div class="form-grid">
            <div class="form-grid two">
              <label class="field">
                <span class="label">候选类型</span>
                <select :disabled="generating" v-model="generateForm.kind">
                  <option value="lesson">入门课程</option>
                  <option value="creative">创意卡片</option>
                  <option value="topic">偏好主题</option>
                  <option value="template">复盘模板</option>
                </select>
              </label>
              <label class="field">
                <span class="label">生成数量 <small>1–5</small></span>
                <input :disabled="generating" v-model.number="generateForm.count" type="number" min="1" max="5" />
              </label>
            </div>
            <label class="field">
              <span class="label">主题与要求 <small>可选</small></span>
              <textarea :disabled="generating" v-model="generateForm.instructions" rows="2" maxlength="1000" placeholder="例如：写 2 节关于「第一次谈偏好时如何开口」的入门课程，语气温和、非露骨，强调知情同意。"></textarea>
            </label>
          </div>
          <p v-if="generateError" class="error-text mt-8"><Icon name="alert" :size="14" /> {{ generateError }}</p>
          <p v-if="generating" role="status">已保存 {{ completed }} / {{ generateForm.count }} 条 <progress :value="completed" :max="generateForm.count" /></p>
          <button type="button" class="btn btn-primary btn-sm mt-12" :disabled="generating || !overview.ai.configured" @click="generateCandidates">
            <span v-if="generating" class="spinner"></span><Icon v-else name="sparkle" :size="15" /> {{ generating ? "AI 正在起草候选稿…" : "生成候选稿" }}
          </button>
          <p v-if="!overview.ai.configured" class="small faint mt-8">AI 接口尚未配置，因此暂时无法生成候选稿。请在「AI 服务」中配置 OpenAI 兼容接口。</p>
        </details>

        <div class="candidate-toolbar">
          <div class="chip-row">
            <button v-for="status in ['pending', 'approved', 'rejected', 'all']" :key="status" type="button" class="chip chip-soft" :class="{ active: candidatesStatus === status }" @click="candidatesStatus = status; loadCandidates()">
              {{ status === "pending" ? "待审核" : status === "approved" ? "已收录" : status === "rejected" ? "已拒绝" : "全部" }}
              <span v-if="status === 'pending' && pendingCount" class="pending-dot">{{ pendingCount }}</span>
            </button>
          </div>
        </div>
        <div v-if="candidatesLoading" class="loading-line"><span class="spinner"></span> 正在读取候选稿…</div>
        <div v-else-if="candidatesError" class="empty-state"><h3>候选稿暂时没有加载出来</h3><p>{{ candidatesError }}</p><button type="button" class="btn btn-primary btn-sm" @click="loadCandidates">重新加载</button></div>
        <div v-else-if="candidates.length === 0" class="empty-state">
          <div class="empty-icon"><Icon name="sparkle" :size="25" /></div>
          <h3>这里还没有候选稿</h3>
          <p>配置 AI 接口后，可以在上方选择类型与要求，生成一些待审核的候选内容。</p>
        </div>
        <div v-else class="candidate-list">
          <article v-for="candidate in candidates" :key="candidate.id" class="candidate-card card">
            <div class="row between wrap candidate-head">
              <div class="row wrap">
                <span class="tag tag-lilac">{{ candidateKindLabel(candidate.kind) }}</span>
                <span class="tag" :class="candidate.status === 'pending' ? 'tag-gold' : candidate.status === 'approved' ? 'tag-green' : 'tag-muted'">{{ candidateStatusLabel(candidate.status) }}</span>
                <span v-if="candidate.payload?.is_safety" class="tag tag-rose"><Icon name="shield" :size="11" /> 安全类 · 需人工核验来源</span>
              </div>
              <small class="faint">#{{ candidate.id }}</small>
            </div>
            <h3 class="candidate-title">{{ candidateTitle(candidate) }}</h3>
            <p v-if="candidate.payload?.summary" class="small muted">{{ candidate.payload.summary }}</p>
            <pre class="candidate-json">{{ JSON.stringify(candidate.payload, null, 2) }}</pre>
            <div class="candidate-actions">
              <button type="button" class="btn btn-soft btn-sm" @click="openCandidate(candidate)"><Icon name="eye" :size="14" /> {{ candidate.status === "pending" ? "预览 / 修改 / 审核" : "查看详情" }}</button>
              <button v-if="candidate.status === 'pending'" type="button" class="btn btn-rose btn-sm" @click="rejectCandidate(candidate)"><Icon name="x" :size="14" /> 拒绝</button>
              <button type="button" class="btn btn-ghost btn-sm" @click="removeCandidate(candidate)">删除</button>
              <span v-if="candidate.review_note" class="small faint">审核备注：{{ candidate.review_note }}</span>
            </div>
          </article>
        </div>
      </section>

      <!-- ============ import / export ============ -->
      <section v-if="mainTab === 'library'" class="admin-panel">
        <div class="notice notice-lilac mb-12">
          <Icon name="shield" :size="18" />
          <div><strong>内容库的导入与导出只涉及教学与创意素材。</strong> 文件包含课程、偏好主题、创意与复盘模板，不包含个人日记、问卷答案、偏好选择、复盘记录、计划或账号信息。</div>
        </div>
        <div class="library-grid">
          <div class="card library-card">
            <div class="icon-box"><Icon name="download" :size="20" /></div>
            <h3>导出内容库</h3>
            <p class="small muted">下载一份 JSON 文件，可用于备份或迁移教学内容与创意素材。内置与隐藏的内容都会包含在内。</p>
            <button type="button" class="btn btn-primary" :disabled="exporting" @click="exportLibrary">
              <span v-if="exporting" class="spinner"></span><Icon v-else name="download" :size="16" /> {{ exporting ? "正在导出…" : "导出内容库 JSON" }}
            </button>
          </div>
          <div class="card library-card">
            <div class="icon-box lilac"><Icon name="upload" :size="20" /></div>
            <h3>导入内容库</h3>
            <p class="small muted">选择一个由「之间」导出的内容库 JSON 文件。导入不会触碰任何个人数据。安全类课程必须已完成来源核验，否则会被拒绝。</p>
            <label class="field">
              <span class="label">选择内容库文件</span>
              <input type="file" accept="application/json,.json" @change="onImportFile" />
            </label>
            <div v-if="importParsed" class="import-preview">
              <strong>{{ importFileName }}</strong>
              <span class="small muted">共 {{ importParsed.counts?.lessons ?? importParsed.lessons?.length ?? 0 }} 节课程 · {{ importParsed.counts?.topics ?? importParsed.topics?.length ?? 0 }} 张主题 · {{ importParsed.counts?.creatives ?? importParsed.creatives?.length ?? 0 }} 张创意 · {{ importParsed.counts?.review_templates ?? importParsed.review_templates?.length ?? 0 }} 套模板</span>
            </div>
            <div class="chip-row">
              <button type="button" class="chip chip-soft" :class="{ active: importMode === 'merge' }" @click="importMode = 'merge'">合并 / 更新同 ID</button>
              <button type="button" class="chip chip-soft" :class="{ active: importMode === 'replace' }" @click="importMode = 'replace'">整体替换内容库</button>
            </div>
            <p v-if="importMode === 'replace'" class="small faint">替换模式会清空当前的教学内容与创意素材后再导入（个人数据不受影响）。</p>
            <p v-if="importError" class="error-text"><Icon name="alert" :size="14" /> {{ importError }}</p>
            <button type="button" class="btn btn-primary" :disabled="!importParsed || importing" @click="doImport">
              <span v-if="importing" class="spinner"></span><Icon v-else name="upload" :size="16" /> {{ importing ? "正在导入…" : "确认导入" }}
            </button>
          </div>
        </div>
        <div class="glass-banner mt-16">
          <Icon name="info" :size="17" />
          <div>建议在导入、替换或批量修改前，先导出当前内容库作为备份。正式内容的每次修改都会记录审核信息；AI 候选稿必须经人工确认后才会进入正式库。</div>
        </div>
      </section>
    </template>

    <!-- content editor modal -->
    <Teleport to="body">
      <div v-if="editorOpen" class="modal-backdrop" @click.self="editorOpen = false">
        <div class="modal-card editor-modal" role="dialog" aria-modal="true" aria-label="编辑内容">
          <div class="modal-head">
            <div>
              <p class="eyebrow">{{ editorMode === "create" ? "新增内容" : "编辑内容" }} · {{ editorKind === "lessons" ? "课程" : editorKind === "topics" ? "偏好主题" : editorKind === "creatives" ? "创意" : "复盘模板" }}</p>
              <h2 class="sheet-title">{{ editorData.title || editorData.name || "未命名" }}</h2>
            </div>
            <button type="button" class="btn btn-icon" aria-label="关闭编辑" @click="editorOpen = false"><Icon name="x" :size="17" /></button>
          </div>
          <div class="modal-body">
            <!-- lessons -->
            <div v-if="editorKind === 'lessons'" class="form-grid">
              <label class="field"><span class="label">标题</span><input v-model="editorData.title" type="text" maxlength="120" /></label>
              <div class="form-grid two">
                <label class="field">
                  <span class="label">类别</span>
                  <select v-model="editorData.category"><option v-for="c in lessonCategories" :key="c" :value="c">{{ c }}</option></select>
                </label>
                <div class="form-grid two">
                  <label class="field"><span class="label">阶段</span><select v-model.number="editorData.level"><option :value="1">第 1 阶</option><option :value="2">第 2 阶</option><option :value="3">第 3 阶</option></select></label>
                  <label class="field"><span class="label">预计分钟</span><input v-model.number="editorData.duration_min" type="number" min="1" max="180" /></label>
                </div>
              </div>
              <label class="field"><span class="label">摘要</span><input v-model="editorData.summary" type="text" maxlength="500" /></label>
              <label class="field"><span class="label">正文 <small>段落之间用空行分隔</small></span><textarea v-model="editorData.content" rows="10"></textarea></label>
              <label class="field"><span class="label">讨论问题</span><input v-model="editorData.discussion_prompt" type="text" maxlength="500" /></label>
              <label class="field"><span class="label">安全提示 <small>没有可留空</small></span><textarea v-model="editorData.safety_note" rows="2" maxlength="1500"></textarea></label>
              <div class="editor-checks">
                <label class="check-row"><input v-model="editorData.is_published" type="checkbox" /><span>已发布（普通成员可见）</span></label>
                <label class="check-row"><input v-model="editorData.is_safety" type="checkbox" /><span>这是安全类内容（发布前必须核验来源）</span></label>
                <label class="check-row"><input v-model="editorData.safety_reviewed" type="checkbox" /><span>我已人工核对以下来源，确认可支持这条安全内容</span></label>
              </div>
              <div class="sources-editor">
                <div class="row between"><span class="label">参考来源 <small>必须可访问、与内容相关</small></span><button type="button" class="btn btn-ghost btn-sm" @click="addSource"><Icon name="plus" :size="13" /> 添加来源</button></div>
                <div v-for="(source, i) in editorSources" :key="i" class="source-row">
                  <input v-model="source.title" type="text" placeholder="来源名称，例如 WHO · Sexual health" aria-label="来源名称" />
                  <input v-model="source.url" type="url" placeholder="https://…" aria-label="来源链接" />
                  <button type="button" class="btn btn-icon" aria-label="移除来源" @click="removeSource(i)"><Icon name="x" :size="14" /></button>
                </div>
              </div>
            </div>

            <!-- topics -->
            <div v-else-if="editorKind === 'topics'" class="form-grid">
              <label class="field"><span class="label">主题标题</span><input v-model="editorData.title" type="text" maxlength="100" /></label>
              <label class="field"><span class="label">类别</span><select v-model="editorData.category"><option v-for="c in topicCategories" :key="c" :value="c">{{ c }}</option></select></label>
              <label class="field"><span class="label">简短介绍</span><textarea v-model="editorData.intro" rows="2" maxlength="1000"></textarea></label>
              <label class="field"><span class="label">注意事项</span><input v-model="editorData.caution" type="text" maxlength="500" /></label>
              <label class="field"><span class="label">讨论问题</span><input v-model="editorData.discussion" type="text" maxlength="500" /></label>
              <label class="field"><span class="label">关联入门课程 ID <small>多个用逗号分隔，例如 L01, L02</small></span><input v-model="editorLessonIds" type="text" placeholder="L01, L02" /></label>
              <label class="check-row"><input v-model="editorData.is_published" type="checkbox" /><span>已发布（普通成员可在偏好卡中看到）</span></label>
            </div>

            <!-- creatives -->
            <div v-else-if="editorKind === 'creatives'" class="form-grid">
              <label class="field"><span class="label">创意标题</span><input v-model="editorData.title" type="text" maxlength="100" /></label>
              <div class="form-grid two">
                <label class="field"><span class="label">类别</span><select v-model="editorData.category"><option v-for="c in creativeCategories" :key="c" :value="c">{{ c }}</option></select></label>
                <label class="field"><span class="label">强度</span><select v-model.number="editorData.intensity"><option :value="1">1 · 温柔</option><option :value="2">2 · 进阶</option><option :value="3">3 · 深入</option></select></label>
              </div>
              <label class="field"><span class="label">描述 <small>温和、非露骨，强调知情同意</small></span><textarea v-model="editorData.description" rows="4" maxlength="2000"></textarea></label>
              <label class="field"><span class="label">安全与同意提示</span><textarea v-model="editorData.caution" rows="2" maxlength="1000"></textarea></label>
              <label class="field"><span class="label">标签 <small>多个用逗号分隔</small></span><input v-model="editorTags" type="text" placeholder="沟通, 仪式" /></label>
              <label class="field"><span class="label">关联主题 ID <small>多个用逗号分隔，例如 t001, t002</small></span><input v-model="editorTopicIds" type="text" placeholder="t001, t002" /></label>
              <label class="check-row"><input v-model="editorData.is_published" type="checkbox" /><span>已发布（普通成员可在创意库看到）</span></label>
            </div>

            <!-- templates -->
            <div v-else class="form-grid">
              <label class="field"><span class="label">模板名称</span><input v-model="editorData.name" type="text" maxlength="100" /></label>
              <label class="field"><span class="label">适用场景说明</span><textarea v-model="editorData.description" rows="2" maxlength="1000"></textarea></label>
              <div class="template-items-editor">
                <div class="row between mb-8">
                  <span class="label">复盘条目</span>
                  <button type="button" class="btn btn-ghost btn-sm" @click="addTemplateItem"><Icon name="plus" :size="13" /> 添加条目</button>
                </div>
                <div v-for="(item, i) in editorItems" :key="i" class="template-item-row">
                  <div class="form-grid two">
                    <label class="field"><span class="label">key <small>字母/数字/下划线</small></span><input v-model="item.key" type="text" placeholder="comfort" /></label>
                    <label class="field"><span class="label">标签</span><input v-model="item.label" type="text" placeholder="舒适度" /></label>
                  </div>
                  <div class="form-grid three">
                    <label class="field"><span class="label">类型</span><select v-model="item.type"><option value="scale">评分 scale</option><option value="text">文字 text</option></select></label>
                    <template v-if="item.type === 'scale'">
                      <label class="field"><span class="label">最小分</span><input v-model.number="item.min" type="number" min="0" max="10" /></label>
                      <label class="field"><span class="label">最大分</span><input v-model.number="item.max" type="number" min="1" max="10" /></label>
                    </template>
                    <label v-else class="field"><span class="label">提示文字</span><input v-model="item.hint" type="text" /></label>
                  </div>
                  <div class="row between mt-4">
                    <label v-if="item.type === 'scale'" class="field grow"><span class="label">提示</span><input v-model="item.hint" type="text" /></label>
                    <button type="button" class="btn btn-rose btn-sm" @click="removeTemplateItem(i)"><Icon name="trash" :size="13" /> 删除条目</button>
                  </div>
                </div>
              </div>
              <label class="check-row"><input v-model="editorData.is_published" type="checkbox" /><span>已发布（普通成员在复盘时可选择）</span></label>
            </div>
            <p v-if="editorError" class="error-text mt-12"><Icon name="alert" :size="14" /> {{ editorError }}</p>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" :disabled="saving" @click="editorOpen = false">取消</button>
            <button type="button" class="btn btn-primary" :disabled="saving" @click="saveEditor">
              <span v-if="saving" class="spinner"></span><Icon v-else name="save" :size="15" /> {{ saving ? "保存中…" : editorMode === "create" ? "新增并保存" : "保存修改" }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- candidate review modal -->
    <Teleport to="body">
      <div v-if="candidateOpen && candidateTarget" class="modal-backdrop" @click.self="candidateOpen = false">
        <div class="modal-card editor-modal" role="dialog" aria-modal="true" aria-label="审核候选稿">
          <div class="modal-head">
            <div>
              <p class="eyebrow">候选稿 #{{ candidateTarget.id }} · {{ candidateKindLabel(candidateTarget.kind) }} · {{ candidateStatusLabel(candidateTarget.status) }}</p>
              <h2 class="sheet-title">{{ candidateTitle(candidateTarget) }}</h2>
              <p class="sheet-sub">你可以直接修改下方 JSON，再保存或收录。候选稿只有经你确认收录后才会进入正式内容库。</p>
            </div>
            <button type="button" class="btn btn-icon" aria-label="关闭候选稿" @click="candidateOpen = false"><Icon name="x" :size="17" /></button>
          </div>
          <div class="modal-body">
            <div v-if="candidateTarget.kind === 'lesson'" class="notice notice-gold mb-12">
              <Icon name="shield" :size="17" />
              <div>
                安全类课程：请先人工核对来源，然后把 <code>is_safety</code> 设为 <code>true</code>、<code>safety_reviewed</code> 设为 <code>true</code>，并在 <code>sources</code> 中填写可访问的来源链接，才允许发布。AI 自行生成的参考链接已被移除，不能直接采信。
              </div>
            </div>
            <p v-if="candidateTarget.kind === 'creative'" class="small muted mb-8">请确认 <code>topic_ids</code> 中的主题 ID 存在，内容温和、非露骨，并带有安全与同意提示。</p>
            <p v-if="candidateTarget.kind === 'topic'" class="small muted mb-8">请确认介绍简短、注意事项清晰，并考虑之后在内容库中为它关联入门课程。</p>
            <textarea v-model="candidateJson" class="candidate-json-editor" rows="18" spellcheck="false" :readonly="candidateTarget.status !== 'pending'"></textarea>
            <p v-if="candidateError" class="error-text mt-8"><Icon name="alert" :size="14" /> {{ candidateError }}</p>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" :disabled="!!candidateBusy" @click="candidateOpen = false">关闭</button>
            <template v-if="candidateTarget.status === 'pending'">
              <button type="button" class="btn btn-rose" :disabled="!!candidateBusy" @click="rejectCandidate(candidateTarget)"><Icon name="x" :size="15" /> 拒绝</button>
              <button type="button" class="btn btn-soft" :disabled="!!candidateBusy" @click="saveCandidate"><Icon name="save" :size="15" /> 保存修改</button>
              <button type="button" class="btn btn-primary" :disabled="!!candidateBusy" @click="approveCandidate">
                <span v-if="candidateBusy === 'approve'" class="spinner"></span><Icon v-else name="check" :size="15" /> 确认收录到正式库
              </button>
            </template>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.overview-grid { display: grid; gap: 8px; grid-template-columns: repeat(2, 1fr); margin-bottom: 14px; }
@media (min-width: 720px) { .overview-grid { grid-template-columns: repeat(4, 1fr); } }
.overview-card { display: flex; align-items: center; gap: 10px; padding: 11px 13px; }
.overview-icon { width: 35px; height: 35px; flex: none; border-radius: 11px; display: grid; place-items: center; color: var(--gold); background: rgba(245, 206, 134, 0.09); }
.overview-card strong { display: block; font-family: Georgia, serif; font-size: 21px; font-weight: 500; color: #ffedcf; line-height: 1.2; }
.overview-card span { display: block; font-size: 10.5px; color: var(--faint); white-space: nowrap; }
.admin-tabs { margin-bottom: 14px; }
.pending-dot { display: inline-flex; align-items: center; justify-content: center; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 99px; font-size: 10.5px; font-weight: 600; background: rgba(245, 206, 134, 0.22); color: var(--gold); }
.kind-tabs { margin-bottom: 11px; }
.kind-tabs small { color: var(--faint); font-size: 10.5px; margin-left: 2px; }
.kind-tabs .chip.active small { color: rgba(43, 29, 13, 0.65); }
.admin-toolbar { display: flex; gap: 9px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
.search-box { position: relative; display: block; }
.search-box > .icon { position: absolute; left: 13px; top: 50%; transform: translateY(-50%); color: var(--faint); }
.search-box input { padding-left: 38px; }
.admin-list { display: grid; gap: 8px; }
.admin-row { padding: 13px 15px; display: flex; gap: 12px; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; }
.admin-row.hidden { opacity: 0.72; background: rgba(255, 255, 255, 0.02); }
.admin-row-main { flex: 1 1 280px; min-width: 0; }
.admin-row h3 { margin: 0; font-family: var(--font-serif); font-size: 16px; font-weight: 500; color: #f8efdf; line-height: 1.5; }
.admin-row-meta { margin: 5px 0 1px; font-size: 11.5px; color: var(--gold); opacity: 0.85; }
.admin-row-sub { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.65; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.id-chip { font-family: "Courier New", monospace; font-size: 10px; padding: 2px 6px; border-radius: 5px; background: rgba(0, 0, 0, 0.22); color: var(--faint); border: 1px solid var(--line); }
.admin-row-actions { display: flex; gap: 5px; flex-wrap: wrap; flex: none; }

.generate-card { padding: 17px; margin-bottom: 13px; }
.generate-title { display: flex; align-items: center; gap: 7px; margin: 0 0 3px; font-family: var(--font-serif); font-size: 18px; font-weight: 500; color: #fff4e1; }
.generate-card p { margin: 0; }
.candidate-toolbar { margin-bottom: 10px; }
.candidate-list { display: grid; gap: 10px; }
.candidate-card { padding: 16px; }
.candidate-head { margin-bottom: 7px; }
.candidate-title { margin: 0 0 4px; font-family: var(--font-serif); font-size: 18px; font-weight: 500; color: #fff4e1; line-height: 1.45; }
.candidate-json { max-height: 150px; overflow: auto; margin: 10px 0; padding: 10px 12px; border-radius: 12px; background: rgba(6, 7, 24, 0.5); border: 1px solid var(--line); color: #cfc7ea; font-family: "Courier New", monospace; font-size: 11px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
.candidate-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.candidate-json-editor { width: 100%; min-height: 340px; font-family: "Courier New", monospace; font-size: 12.5px; line-height: 1.6; white-space: pre; overflow: auto; tab-size: 2; }
.library-grid { display: grid; gap: 12px; grid-template-columns: 1fr; }
@media (min-width: 720px) { .library-grid { grid-template-columns: 1fr 1fr; } }
.library-card { display: flex; flex-direction: column; gap: 10px; padding: 19px; align-items: flex-start; }
.library-card h3 { margin: 0; font-family: var(--font-serif); font-size: 19px; font-weight: 500; color: #fff3df; }
.library-card p { margin: 0; line-height: 1.75; }
.library-card .field { width: 100%; }
.library-card .btn { align-self: flex-start; }
.import-preview { padding: 8px 11px; border-radius: 11px; border: 1px solid rgba(159, 227, 194, 0.2); background: rgba(159, 227, 194, 0.05); display: flex; flex-direction: column; gap: 2px; width: 100%; }
.import-preview strong { font-size: 12.5px; color: #f1e8d8; font-weight: 500; }

.editor-modal { max-width: 760px; }
.editor-checks { display: flex; flex-direction: column; gap: 7px; padding: 11px 13px; border-radius: 14px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); }
.sources-editor { display: flex; flex-direction: column; gap: 7px; padding: 11px 13px; border-radius: 14px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); }
.source-row { display: grid; grid-template-columns: 1fr 1.3fr auto; gap: 6px; align-items: center; }
@media (max-width: 560px) { .source-row { grid-template-columns: 1fr; } }
.template-items-editor { display: flex; flex-direction: column; gap: 8px; }
.template-item-row { padding: 11px 12px; border-radius: 14px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); display: flex; flex-direction: column; gap: 8px; }
.form-grid.three { grid-template-columns: repeat(3, 1fr); gap: 8px; }
@media (max-width: 520px) { .form-grid.three { grid-template-columns: 1fr 1fr; } }
</style>
