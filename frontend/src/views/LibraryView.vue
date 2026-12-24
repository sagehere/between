<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { errorMessage, get, patch, post, put } from "../api";
import { store, toast } from "../store";

type Kind = "topics" | "creatives";
const kind = ref<Kind>("topics");
const items = reactive<Record<Kind, any[]>>({ topics: [], creatives: [] });
const query = ref("");
const categoryFilter = ref("全部");
const intensityFilter = ref(0);
const selected = ref<string[]>([]);
const loading = ref(true);
const tabUrl = computed(() => `/api/spaces/${store.spaceId}/library/template/${kind.value}`);
const categories = computed(() =>
  Array.from(new Set(items[kind.value].map((item) => item.category))).sort(),
);
const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  return items[kind.value].filter((item) =>
    (!q || JSON.stringify(item).toLowerCase().includes(q)) &&
    (categoryFilter.value === "全部" || item.category === categoryFilter.value) &&
    (!intensityFilter.value || item.intensity === intensityFilter.value),
  );
});

const importState = reactive({
  open: false, content: "", format: "csv", preview: null as any, busy: false, filename: "",
});
const editing = ref<any>(null);
const editForm = reactive<any>({});
const saving = ref(false);

async function load() {
  loading.value = true;
  try {
    const data = await get("/api/library");
    items.topics = data.topics || [];
    items.creatives = data.creatives || [];
    selected.value = [];
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    loading.value = false;
  }
}

function selectTab(next: Kind) {
  kind.value = next;
  selected.value = [];
  importState.preview = null;
  categoryFilter.value = "全部";
  intensityFilter.value = 0;
}

function toggle(id: string, checked: boolean) {
  if (checked && !selected.value.includes(id)) selected.value.push(id);
  if (!checked) selected.value = selected.value.filter((item) => item !== id);
}

async function bulk(action: string) {
  if (!selected.value.length) return;
  try {
    const result = await post("/api/library/bulk", { kind: kind.value, ids: selected.value, action });
    toast(`已处理 ${result.changed} 项`, "success");
    await load();
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function toggleVisibility(item: any) {
  try {
    await patch(`/api/library/items/${kind.value}/${item.id}/visibility`, { visible: !item.visible });
    await load();
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

function startEdit(item: any) {
  if (!item.owned) return;
  editing.value = item;
  for (const key of ["title", "category", "intro", "caution", "discussion", "description", "intensity"]) {
    editForm[key] = item[key] ?? "";
  }
  editForm.id = item.id;
}

async function saveEdit() {
  if (!editing.value) return;
  saving.value = true;
  try {
    const payload: any = {
      title: editForm.title, category: editForm.category, caution: editForm.caution,
    };
    if (kind.value === "topics") {
      payload.intro = editForm.intro;
      payload.discussion = editForm.discussion;
    } else {
      payload.description = editForm.description;
      payload.intensity = Number(editForm.intensity);
    }
    await put(`/api/library/items/${kind.value}/${editForm.id}`, payload);
    editing.value = null;
    await load();
    toast("内容已保存", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    saving.value = false;
  }
}

async function onFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (!file) return;
  importState.filename = file.name;
  importState.format = file.name.toLowerCase().endsWith(".json") ? "json" : "csv";
  importState.content = await file.text();
  importState.preview = null;
}

async function previewImport() {
  importState.busy = true;
  try {
    importState.preview = await post("/api/library/import/preview", {
      kind: kind.value, format: importState.format, content: importState.content,
    });
  } catch (e: any) {
    importState.preview = { valid: false, errors: [{ message: errorMessage(e) }], preview: [] };
  } finally {
    importState.busy = false;
  }
}

async function commitImport() {
  if (!importState.preview?.valid) return;
  importState.busy = true;
  try {
    const result = await post("/api/library/import", {
      kind: kind.value, format: importState.format, content: importState.content,
    });
    toast(`已导入 ${result.count} 条`, "success");
    importState.open = false;
    importState.content = "";
    importState.preview = null;
    await load();
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    importState.busy = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="page library-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">空间内容库</p>
        <h1 class="page-title">偏好与创意</h1>
        <p class="page-sub">公共内容只读，可在当前空间隐藏；自己导入的内容可编辑、归档。导入只包含内容，不含任何人的问卷答案。</p>
      </div>
      <RouterLink :to="`/s/${store.spaceId}/settings`" class="btn btn-ghost btn-sm">返回空间管理</RouterLink>
    </header>

    <div class="library-toolbar">
      <div class="tabs">
        <button :class="{ active: kind === 'topics' }" @click="selectTab('topics')">偏好主题（{{ items.topics.length }}）</button>
        <button :class="{ active: kind === 'creatives' }" @click="selectTab('creatives')">创意（{{ items.creatives.length }}）</button>
      </div>
      <input v-model="query" placeholder="搜索当前列表" aria-label="搜索当前列表" />
      <select v-model="categoryFilter" aria-label="按分类筛选">
        <option value="全部">全部分类</option>
        <option v-for="category in categories" :key="category" :value="category">{{ category }}</option>
      </select>
      <select v-if="kind === 'creatives'" v-model.number="intensityFilter" aria-label="按强度筛选">
        <option :value="0">全部强度</option>
        <option :value="1">强度 1</option>
        <option :value="2">强度 2</option>
        <option :value="3">强度 3</option>
      </select>
      <button class="btn btn-primary btn-sm" @click="importState.open = !importState.open">批量导入</button>
    </div>

    <section v-if="importState.open" class="card import-panel mb-16">
      <div class="section-head">
        <div><p class="eyebrow">批量导入 · {{ kind === "topics" ? "偏好主题" : "创意" }}</p><h2>先预览，再确认</h2></div>
        <a :href="tabUrl" class="small link">下载 CSV 模板</a>
      </div>
      <p class="small muted">支持 CSV 和 JSON。列表字段用 <code>|</code> 分隔（CSV）或数组（JSON），创意的 topic_ids 填当前空间可见的主题 ID。新条目可留空 id；更新既有本空间条目时填写它的 <code>id</code>，公共内容和其他空间条目不能覆盖。单次最多 500 条，任何一行有错都不会导入。</p>
      <textarea v-model="importState.content" rows="7" placeholder="上传文件，或把 CSV / JSON 内容粘贴到这里" />
      <div class="import-actions">
        <label class="btn btn-ghost btn-sm upload-label">选择文件<input type="file" accept=".csv,.json,text/csv,application/json" @change="onFile" /></label>
        <span v-if="importState.filename" class="small faint">{{ importState.filename }} · {{ importState.format.toUpperCase() }}</span>
        <button class="btn btn-ghost btn-sm" :disabled="!importState.content.trim() || importState.busy" @click="previewImport">预览校验</button>
        <button class="btn btn-primary btn-sm" :disabled="!importState.preview?.valid || importState.busy" @click="commitImport">确认导入</button>
      </div>
      <div v-if="importState.preview" class="import-result">
        <p v-if="importState.preview.valid" class="small">将新增 {{ importState.preview.create_count }} 条，更新 {{ importState.preview.update_count }} 条。</p>
        <ul v-else class="error-list">
          <li v-for="(issue, index) in importState.preview.errors" :key="index">{{ issue.message || issue }}</li>
        </ul>
        <div v-if="importState.preview.preview?.length" class="small muted">
          {{ importState.preview.preview.slice(0, 8).map((x: any) => `${x.action === "create" ? "新增" : "更新"}：${x.title}`).join("；") }}
        </div>
      </div>
    </section>

    <div class="bulk-row">
      <span class="small muted">已选 {{ selected.length }} 项</span>
      <button class="btn btn-ghost btn-sm" :disabled="!selected.length" @click="bulk('hide')">隐藏</button>
      <button class="btn btn-ghost btn-sm" :disabled="!selected.length" @click="bulk('show')">显示</button>
      <button class="btn btn-ghost btn-sm" :disabled="!selected.length" @click="bulk('archive')">归档（仅自定义）</button>
      <button class="btn btn-ghost btn-sm" :disabled="!selected.length" @click="bulk('restore')">恢复（仅自定义）</button>
    </div>

    <div v-if="loading" class="spinner"></div>
    <div v-else class="library-list">
      <article v-for="item in filtered" :key="item.id" class="card library-item">
        <div class="library-item-head">
          <label class="inline-check"><input type="checkbox" :checked="selected.includes(item.id)" @change="toggle(item.id, ($event.target as HTMLInputElement).checked)" /></label>
          <div class="library-item-main">
            <div class="library-tags"><span class="tag" :class="item.is_global ? 'tag-muted' : 'tag-lilac'">{{ item.is_global ? "公共" : "本空间" }}</span><span v-if="item.hidden_in_space" class="tag tag-muted">已隐藏</span><span v-if="item.archived" class="tag tag-gold">已归档</span><span class="tag">{{ item.category }}</span><span v-if="kind === 'creatives'" class="tag">强度 {{ item.intensity }}</span></div>
            <h3>{{ item.title }}</h3>
            <p class="small muted">{{ kind === "topics" ? item.intro : item.description }}</p>
            <p class="small faint">{{ item.id }}</p>
          </div>
          <div class="library-actions">
            <button class="btn btn-ghost btn-sm" :disabled="item.archived" @click="toggleVisibility(item)">{{ item.visible ? "隐藏" : "显示" }}</button>
            <button v-if="item.owned && !item.archived" class="btn btn-ghost btn-sm" @click="startEdit(item)">编辑</button>
          </div>
        </div>
        <form v-if="editing && editing.id === item.id" class="edit-form" @submit.prevent="saveEdit">
          <label class="field"><span class="label">标题</span><input v-model="editForm.title" maxlength="100" /></label>
          <label class="field"><span class="label">分类</span><input v-model="editForm.category" maxlength="40" /></label>
          <label v-if="kind === 'topics'" class="field"><span class="label">简介</span><textarea v-model="editForm.intro" rows="3" /></label>
          <label v-else class="field"><span class="label">说明</span><textarea v-model="editForm.description" rows="3" /></label>
          <label class="field"><span class="label">注意事项</span><textarea v-model="editForm.caution" rows="2" /></label>
          <label v-if="kind === 'topics'" class="field"><span class="label">讨论</span><input v-model="editForm.discussion" /></label>
          <label v-else class="field"><span class="label">强度 1–3</span><input v-model.number="editForm.intensity" type="number" min="1" max="3" /></label>
          <div class="button-row"><button class="btn btn-primary btn-sm" :disabled="saving">保存</button><button type="button" class="btn btn-ghost btn-sm" @click="editing = null">取消</button></div>
        </form>
      </article>
      <p v-if="!filtered.length" class="empty-state">没有符合条件的内容。</p>
    </div>
  </div>
</template>

<style scoped>
.library-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 14px; }
.library-toolbar > input { flex: 1; min-width: 170px; }
.tabs { display: inline-flex; padding: 3px; border: 1px solid var(--line); border-radius: 99px; background: rgba(8, 9, 25, .3); }
.tabs button { padding: 6px 12px; border-radius: 99px; color: var(--muted); font-size: 12px; }
.tabs button.active { color: #2b1c0c; background: var(--gold); }
.bulk-row, .import-actions, .button-row { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.bulk-row { margin-bottom: 10px; }
.import-panel textarea { width: 100%; margin: 10px 0; }
.import-actions { margin-top: 8px; }
.upload-label input { display: none; }
.import-result { margin-top: 10px; }
.error-list { color: #ffb4b4; padding-left: 20px; font-size: 12px; }
.library-item { margin-bottom: 9px; }
.library-item-head { display: flex; align-items: flex-start; gap: 8px; }
.library-item-main { flex: 1; min-width: 0; }
.library-item h3 { margin: 5px 0; font-family: var(--font-serif); font-size: 17px; }
.library-item p { margin: 3px 0; line-height: 1.65; }
.library-tags { display: flex; flex-wrap: wrap; gap: 4px; }
.library-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px; }
.edit-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 8px; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line); }
.inline-check { display: inline-flex; align-items: center; gap: 6px; }
</style>
