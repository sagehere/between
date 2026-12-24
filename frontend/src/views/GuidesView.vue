<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";
import { api, errorMessage, get, post } from "../api";
import { store, toast } from "../store";

const route = useRoute();
const guides = ref<any[]>([]);
const current = ref<any>(null);
const loading = ref(true);
const topics = ref<any[]>([]);
const creatives = ref<any[]>([]);
const form = reactive({ target_kind: "topic", target_id: "", notes: "" });
const preview = ref<any>(null);
const generating = ref(false);
const showForm = ref(false);
const targetList = computed(() => form.target_kind === "topic" ? topics.value : creatives.value);

async function load() {
  loading.value = true;
  try {
    const [g, t, c] = await Promise.all([get("/api/guides"), get("/api/topics"), get("/api/creatives")]);
    guides.value = g.items || [];
    topics.value = t.items || [];
    creatives.value = c.items || [];
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    loading.value = false;
  }
}

async function loadPreview() {
  if (!form.target_id) return;
  try {
    const params = new URLSearchParams({ target_kind: form.target_kind, target_id: form.target_id });
    preview.value = await get(`/api/guides/preview?${params.toString()}`);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function generate() {
  if (!form.target_id || !preview.value) return;
  generating.value = true;
  try {
    const data = await post("/api/guides", {
      target_kind: form.target_kind, target_id: form.target_id, notes: form.notes,
    });
    current.value = data;
    showForm.value = false;
    preview.value = null;
    form.notes = "";
    await load();
    toast("指导已生成并保存，仅你可见", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    generating.value = false;
  }
}

async function openGuide(id: string) {
  try { current.value = await get(`/api/guides/${id}`); } catch (e: any) { toast(errorMessage(e), "error"); }
}

async function share(item: any) {
  try {
    if (item.shared_at) await api(`/api/guides/${item.id}/share`, { method: "DELETE" });
    else await post(`/api/guides/${item.id}/share`);
    await load();
    if (current.value?.id === item.id) current.value = await get(`/api/guides/${item.id}`);
    toast(item.shared_at ? "已撤回分享" : "已整篇分享给分享时的空间成员", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function removeGuide(item: any) {
  if (!window.confirm("删除这篇指导？删除后不能恢复。")) return;
  try {
    await api(`/api/guides/${item.id}`, { method: "DELETE" });
    if (current.value?.id === item.id) current.value = null;
    await load();
    toast("指导已删除", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

function openForm(kind = "topic", targetId = "") {
  form.target_kind = kind;
  form.target_id = targetId;
  form.notes = "";
  preview.value = null;
  showForm.value = true;
  if (targetId) loadPreview();
}

onMounted(async () => {
  await load();
  if (route.query.target_kind && route.query.target_id) {
    openForm(String(route.query.target_kind), String(route.query.target_id));
  }
});
</script>

<template>
  <div class="page guides-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">AI 玩法指导</p>
        <h1 class="page-title">从一个具体主题开始</h1>
        <p class="page-sub">准备、沟通话术、分步骤、停止信号和结束后的照顾。每次生成都会保存一份独立版本，默认只有你看得见。</p>
      </div>
      <button class="btn btn-primary btn-sm" @click="showForm = !showForm">生成新指导</button>
    </header>

    <section v-if="showForm" class="card guide-form mb-16">
      <p class="eyebrow">1 · 选择对象</p>
      <div class="target-row">
        <select v-model="form.target_kind" aria-label="对象类型" @change="form.target_id = ''; preview = null">
          <option value="topic">偏好主题</option>
          <option value="creative">具体玩法</option>
        </select>
        <select v-model="form.target_id" aria-label="选择具体主题或玩法" @change="preview = null">
          <option value="">请选择…</option>
          <option v-for="item in targetList" :key="item.id" :value="item.id">{{ item.title }}</option>
        </select>
        <button class="btn btn-ghost btn-sm" :disabled="!form.target_id" @click="loadPreview">查看将发送的内容</button>
      </div>

      <template v-if="preview">
        <div class="privacy-box">
          <p><strong>将发给 AI 服务的内容</strong></p>
          <pre>{{ preview.target.text }}</pre>
          <p v-if="preview.prep_only" class="notice notice-gold">这个目标会被按高风险处理：只生成准备、沟通和风险提示，不生成可操作步骤。</p>
          <p class="small muted">{{ preview.note }}</p>
        </div>
        <label class="field">
          <span class="label">可选补充 <small>只随本次请求发送，不保存</small></span>
          <textarea v-model="form.notes" rows="3" maxlength="1500" placeholder="例如：我们经验很少、希望先了解如何开口；不要填写他人的隐私。" />
        </label>
        <p class="small faint">补充文字会发送给 AI 服务，但不会存进指导、记录或发送给空间成员。生成前请确认上面的内容。</p>
        <button class="btn btn-primary" :disabled="generating" @click="generate">{{ generating ? "正在生成，请稍候…" : "确认发送并生成" }}</button>
      </template>
      <p v-else class="small muted mt-12">先选择一项并查看将发送的内容，再决定是否交给 AI。不会读取你的偏好答案、计划边界、日记或复盘。</p>
    </section>

    <section v-if="current" class="card guide-detail mb-16">
      <div class="section-head">
        <div><p class="eyebrow">玩法指导 · {{ current.target_title }}</p><h2>{{ current.title }}</h2></div>
        <button class="btn btn-ghost btn-sm" @click="current = null">关闭</button>
      </div>
      <p class="notice notice-gold">{{ current.disclaimer }}</p>
      <p class="guide-summary">{{ current.body.summary }}</p>
      <p v-if="current.body.limited" class="notice notice-gold">已限制为准备和沟通指导，没有生成操作步骤。</p>
      <p v-if="!current.target_available" class="small muted">原始内容已不可见，这份旧指导仍可回看。</p>

      <template v-for="(section, key) in {
        preparation: '开始前准备',
        conversation: '可以这样问',
        scripts: '可以照着说的话术',
        steps: '分步骤与每一步的确认',
        stop_signals: '立即停下的信号',
        aftercare: '结束后的照顾',
        risks: '风险与禁忌',
      }" :key="key">
        <section v-if="current.body[key]?.length" class="guide-section">
          <h3>{{ section }}</h3>
          <ul v-if="key === 'preparation' || key === 'stop_signals' || key === 'aftercare' || key === 'risks'">
            <li v-for="(line, index) in current.body[key]" :key="index">{{ line }}</li>
          </ul>
          <div v-else-if="key === 'conversation'" class="script-list">
            <div v-for="(line, index) in current.body[key]" :key="index"><strong>{{ line.question }}</strong><p>{{ line.example }}</p></div>
          </div>
          <div v-else-if="key === 'scripts'" class="script-list">
            <div v-for="(line, index) in current.body[key]" :key="index"><span class="small faint">{{ line.moment }}</span><p>“{{ line.say }}”</p></div>
          </div>
          <div v-else class="step-list">
            <div v-for="(line, index) in current.body[key]" :key="index">
              <strong>{{ Number(index) + 1 }}. {{ line.title }}</strong><p>{{ line.detail }}</p><p v-if="line.check" class="small muted">确认：{{ line.check }}</p>
            </div>
          </div>
        </section>
      </template>
      <div class="button-row mt-12">
        <button v-if="current.mine" class="btn btn-ghost btn-sm" @click="share(current)">{{ current.shared_at ? "撤回分享" : "分享整篇给当前成员" }}</button>
        <button v-if="current.mine" class="btn btn-ghost btn-sm" @click="removeGuide(current)">删除</button>
        <span v-if="current.mine" class="small faint">{{ current.shared_at ? "已分享；后来加入的成员看不到" : "仅自己可见" }}</span>
      </div>
    </section>

    <div v-if="loading" class="spinner"></div>
    <div v-else class="guide-list">
      <article v-for="guide in guides" :key="guide.id" class="card guide-card" @click="openGuide(guide.id)">
        <div class="guide-card-head"><span class="tag" :class="guide.mine ? 'tag-lilac' : 'tag-muted'">{{ guide.mine ? "我的" : guide.author_name }}</span><span class="small faint">{{ guide.created_at }}</span></div>
        <h3>{{ guide.title }}</h3>
        <p class="small muted">{{ guide.summary }}</p>
        <p class="small faint">对象：{{ guide.target_title }} · AI 生成</p>
        <div v-if="guide.mine" class="button-row">
          <button class="btn btn-ghost btn-sm" @click.stop="share(guide)">{{ guide.shared_at ? "撤回分享" : "分享" }}</button>
          <button class="btn btn-ghost btn-sm" @click.stop="removeGuide(guide)">删除</button>
        </div>
      </article>
      <p v-if="!guides.length" class="empty-state">还没有指导。从上方选择一项可见的主题或玩法开始。</p>
    </div>
  </div>
</template>

<style scoped>
.target-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 10px 0; }
.target-row select { min-width: 150px; flex: 1; }
.privacy-box { margin: 12px 0; padding: 12px; border: 1px solid var(--line); border-radius: 12px; background: rgba(4,5,18,.25); }
.privacy-box pre { white-space: pre-wrap; font-family: inherit; font-size: 12.5px; line-height: 1.75; margin: 6px 0; }
.guide-detail { padding-bottom: 20px; }
.guide-summary { line-height: 1.85; }
.guide-section { border-top: 1px solid var(--line); padding-top: 14px; margin-top: 14px; }
.guide-section h3 { font-family: var(--font-serif); color: var(--gold); margin-bottom: 8px; }
.guide-section ul { padding-left: 20px; line-height: 1.85; }
.script-list, .step-list { display: grid; gap: 10px; }
.script-list > div, .step-list > div { padding: 10px 12px; border-radius: 10px; background: rgba(0,0,0,.15); line-height: 1.7; }
.script-list p, .step-list p { margin: 4px 0 0; }
.guide-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 10px; }
.guide-card { cursor: pointer; }
.guide-card:hover { border-color: rgba(245,206,134,.35); }
.guide-card h3 { margin: 8px 0 5px; font-family: var(--font-serif); }
.guide-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.button-row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
</style>
