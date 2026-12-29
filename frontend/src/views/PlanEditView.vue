<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { errorMessage, get, post, put } from "../api";
import { store, toast } from "../store";
import { INTENSITY_LABELS, fromLocalInput, splitLines, toLocalInput } from "../utils";
import Icon from "../components/Icon.vue";

const route = useRoute();
const router = useRouter();
const editingId = computed(() => (route.params.id ? String(route.params.id) : ""));
const backTo = computed(() => editingId.value
  ? { name: "plan-detail", params: { id: editingId.value } }
  : { name: "plans" });
const loading = ref(true);
const error = ref("");
const saving = ref(false);
const formError = ref("");
const aiError = ref("");
const aiLoading = ref(false);
const showAi = ref(false);
const aiWishes = ref("");
const activitySearch = ref("");
const topics = ref<any[]>([]);
const creatives = ref<any[]>([]);
const initialVersion = ref(1);

const form = reactive({
  title: "",
  description: "",
  topic_id: "",
  scheduled_local: "",
  boundaries: "",
  checklistText: "",
  activities: [] as { creative_id?: string | null; title: string }[],
  participantIds: [] as number[],
  roleMode: "co",
  leadId: 0,
});

const memberCount = computed(() => store.space?.members?.length || 0);
const selectedParticipants = computed<any[]>(() =>
  (store.space?.members || []).filter((m: any) => form.participantIds.includes(m.id)),
);

const filteredCreatives = computed<any[]>(() => {
  const needle = activitySearch.value.trim().toLowerCase();
  if (!needle) return creatives.value;
  return creatives.value.filter((c: any) => {
    const hay = `${c.title} ${c.category} ${c.description} ${(c.tags || []).join(" ")}`.toLowerCase();
    return hay.includes(needle);
  });
});

function fillFromPlan(plan: any) {
  form.title = plan.title || "";
  form.description = plan.description || "";
  form.topic_id = plan.topic_id || "";
  form.scheduled_local = toLocalInput(plan.scheduled_at);
  form.boundaries = plan.boundaries || "";
  form.checklistText = (plan.checklist || []).join("\n");
  form.activities = (plan.activities || [])
    .filter((a: any) => a && (a.creative_id || a.title))
    .map((a: any) => ({ creative_id: a.creative_id || null, title: a.title || "" }));
  form.participantIds = (plan.participants || []).map((p: any) => p.id);
  const leader = (plan.participants || []).find((p: any) => p.role === "lead");
  form.roleMode = leader ? "lead" : "co";
  form.leadId = leader?.id || store.user?.id || 0;
  initialVersion.value = plan.version;
}

function applyDraft(draft: any) {
  if (!draft) return false;
  if (draft.title) form.title = draft.title;
  if (draft.description !== undefined) form.description = draft.description || "";
  if (Array.isArray(draft.boundaries)) form.boundaries = draft.boundaries.join("\n");
  if (Array.isArray(draft.checklist)) form.checklistText = draft.checklist.join("\n");
  if (Array.isArray(draft.activities)) {
    const byId = new Map(creatives.value.map((c: any) => [c.id, c.title]));
    form.activities = draft.activities
      .map((a: any) => {
        const cid = typeof a === "string" ? a : a?.creative_id || null;
        const title = typeof a === "string" ? byId.get(a) || "" : a?.title || (cid ? byId.get(cid) || "" : "");
        return { creative_id: cid, title };
      })
      .filter((a: any) => (a.creative_id ? byId.has(a.creative_id) : !!a.title));
  }
  return true;
}

function applyStoredDraft(notify = true) {
  const raw = sessionStorage.getItem("between_ai_draft");
  if (!raw) return;
  try {
    const parsed = JSON.parse(raw);
    if (applyDraft(parsed.draft) && notify) toast("已填入 AI 草案，请逐项检查并修改。", "info");
    sessionStorage.removeItem("between_ai_draft");
  } catch {
    sessionStorage.removeItem("between_ai_draft");
  }
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const [topicsRes, creativesRes] = await Promise.all([get("/api/topics"), get("/api/creatives")]);
    topics.value = topicsRes.items || [];
    creatives.value = creativesRes.items || [];
    if (editingId.value) {
      const plan = await get(`/api/plans/${encodeURIComponent(editingId.value)}`);
      if (!plan.can?.edit) {
        error.value = "这份计划已经开始、结束或取消，当前不能修改。如需调整，请先在计划详情页暂停。";
        return;
      }
      fillFromPlan(plan);
    } else {
      form.participantIds = (store.space?.members || []).map((m: any) => m.id);
      form.roleMode = "co";
      form.leadId = store.user?.id || 0;
      const topicQuery = typeof route.query.topic === "string" ? route.query.topic : "";
      if (topicQuery && topics.value.some((t: any) => t.id === topicQuery)) form.topic_id = topicQuery;
      if (route.query.draft === "ai") applyStoredDraft(true);
    }
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

onMounted(load);

function hasActivity(id: string): boolean {
  return form.activities.some((a) => a.creative_id === id);
}

function toggleActivity(item: any) {
  const idx = form.activities.findIndex((a) => a.creative_id === item.id);
  if (idx >= 0) form.activities.splice(idx, 1);
  else if (form.activities.length >= 30) toast("活动最多 30 项，请先移除已选活动。", "info");
  else form.activities.push({ creative_id: item.id, title: item.title });
}

function removeActivity(index: number) {
  form.activities.splice(index, 1);
}

function rolesPayload(): Record<string, string> {
  const roles: Record<string, string> = {};
  for (const id of form.participantIds) {
    roles[String(id)] = form.roleMode === "lead" && id === Number(form.leadId) ? "lead" : form.roleMode === "lead" ? "follow" : "co";
  }
  return roles;
}

async function generateAiDraft() {
  if (aiLoading.value) return;
  aiError.value = "";
  if ((form.title || form.description || form.boundaries) && !window.confirm("AI 草案将替换当前表单里的标题、说明、边界、清单与活动，继续吗？")) return;
  aiLoading.value = true;
  try {
    const data = await post("/api/ai/plan-draft", { topic_id: form.topic_id || null, wishes: aiWishes.value });
    applyDraft(data.draft);
    toast("AI 草案已填入，请逐项检查修改。它不会替你们保存或确认。", "info", 4200);
    showAi.value = false;
  } catch (e: any) {
    aiError.value = errorMessage(e);
  } finally {
    aiLoading.value = false;
  }
}

async function save() {
  if (saving.value) return;
  formError.value = "";
  if (!form.title.trim()) {
    formError.value = "请先填写计划标题";
    return;
  }
  if (form.participantIds.length < 2) {
    formError.value = "计划至少需要选择两名当前成员参与";
    return;
  }
  if (form.roleMode === "lead" && !form.participantIds.includes(Number(form.leadId))) {
    formError.value = "请从参与者中选择一位主导方";
    return;
  }
  if (form.title.trim().length > 100) {
    formError.value = "标题不能超过 100 个字符";
    return;
  }
  const body = {
    title: form.title.trim(),
    description: form.description.trim(),
    topic_id: form.topic_id || null,
    scheduled_at: fromLocalInput(form.scheduled_local),
    activities: form.activities.map((a) => ({ creative_id: a.creative_id || null, title: a.title })),
    boundaries: form.boundaries.trim(),
    checklist: splitLines(form.checklistText),
    roles: rolesPayload(),
    participant_ids: form.participantIds,
  };
  saving.value = true;
  try {
    if (editingId.value) {
      const data = await put(`/api/plans/${encodeURIComponent(editingId.value)}`, { ...body, version: initialVersion.value });
      if (data.version > initialVersion.value) {
        toast(`已保存为第 ${data.version} 版。原有确认全部失效，请所有参与者重新确认。`, "success", 4200);
      } else {
        toast("计划内容没有变化。", "info");
      }
      await router.push({ name: "plan-detail", params: { id: data.id } });
    } else {
      const data = await post("/api/plans", body);
      toast("计划已创建。请所有参与者分别确认分工与内容。", "success");
      await router.push({ name: "plan-detail", params: { id: data.id } });
    }
  } catch (e: any) {
    formError.value = errorMessage(e);
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="page plan-edit-page">
    <RouterLink :to="backTo" class="back-link">
      <Icon name="chevron-left" :size="16" /> {{ editingId ? "返回计划" : "返回计划列表" }}
    </RouterLink>

    <div class="page-head">
      <div>
        <p class="eyebrow">{{ editingId ? "修改计划" : "新建计划" }}</p>
        <h1 class="page-title">{{ editingId ? "一起重新商量这一版" : "一起写下今晚的约定" }}</h1>
        <p class="page-sub">选择这次参与的成员，商量分工、活动与边界。保存后，需要每位参与者用自己的账号确认同一版计划。</p>
      </div>
    </div>

    <div v-if="loading" class="loading-line"><span class="spinner"></span> 正在准备表单…</div>
    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>无法编辑这份计划</h3>
      <p>{{ error }}</p>
      <RouterLink :to="backTo" class="btn btn-primary btn-sm">返回</RouterLink>
    </div>
    <template v-else>
      <div v-if="memberCount < 2" class="notice notice-gold mb-16">
        <Icon name="heart" :size="18" />
        <div><strong>还差成员加入</strong> · 先在空间管理中邀请成员，至少两人才能创建计划。<RouterLink :to="`/s/${store.spaceId}/settings`" class="link">空间管理</RouterLink></div>
      </div>
      <div v-if="editingId" class="notice notice-gold mb-16">
        <Icon name="refresh" :size="18" />
        <div><strong>修改会使原有确认全部失效。</strong> 无论改的是参与者、角色、活动内容、活动时间、边界还是准备清单，所有参与者都需要重新确认第 {{ initialVersion + 1 }} 版，并在开始前再次确认。如果计划已经开始，请先在详情页暂停。</div>
      </div>

      <form class="plan-form" @submit.prevent="save">
        <section class="card form-section">
          <h2 class="form-section-title"><span class="step-no">01</span> 基础信息</h2>
          <div class="form-grid">
            <label class="field">
              <span class="label">计划标题 <small>必填，1–100 字</small></span>
              <input v-model="form.title" type="text" maxlength="100" placeholder="例如：周六的温柔探索" />
            </label>
            <div class="form-grid two">
              <label class="field">
                <span class="label">关联主题 <small>可选</small></span>
                <select v-model="form.topic_id">
                  <option value="">不指定主题</option>
                  <option v-for="t in topics" :key="t.id" :value="t.id">{{ t.category }} · {{ t.title }}</option>
                </select>
              </label>
              <label class="field">
                <span class="label">计划时间 <small>可选</small></span>
                <input v-model="form.scheduled_local" type="datetime-local" />
              </label>
            </div>
            <label class="field">
              <span class="label">活动说明 <small>可选</small></span>
              <textarea v-model="form.description" rows="4" maxlength="3000" placeholder="想怎样开始？希望氛围是什么样的？写下你们共同商量过的想法。"></textarea>
            </label>
          </div>
        </section>

        <section class="card form-section">
          <h2 class="form-section-title"><span class="step-no">02</span> 参与者与角色分工</h2>
          <p class="form-hint">只邀请这次实际参与的人。只有参与者能看到计划内容并确认；加入者看不到加入前的版本。</p>
          <div class="participant-options">
            <label v-for="member in store.space?.members || []" :key="member.id" class="role-option" :class="{ active: form.participantIds.includes(member.id) }">
              <input v-model="form.participantIds" type="checkbox" :value="member.id" :disabled="member.id === store.user?.id" />
              <span><strong>{{ member.display_name }}</strong><small>{{ member.is_owner ? "所有者" : "成员" }}</small></span>
            </label>
          </div>
          <div v-if="selectedParticipants.length >= 2" class="role-options">
            <label class="role-option" :class="{ active: form.roleMode === 'co' }">
              <input v-model="form.roleMode" type="radio" value="co" name="role-mode" />
              <span class="role-icon"><Icon name="handshake" :size="20" /></span>
              <span><strong>共同策划</strong><small>所有参与者一起决定内容与节奏，不设主导方</small></span>
            </label>
            <label class="role-option" :class="{ active: form.roleMode === 'lead' }">
              <input v-model="form.roleMode" type="radio" value="lead" name="role-mode" />
              <span class="role-icon"><Icon name="star" :size="20" /></span>
              <span><strong>一位主导，其余配合</strong><small>主导方照顾氛围，每位配合方都保留随时说停的权利</small></span>
            </label>
          </div>
          <label v-if="form.roleMode === 'lead' && selectedParticipants.length >= 2" class="field mt-12">
            <span class="label">主导方</span>
            <select v-model.number="form.leadId">
              <option v-for="member in selectedParticipants" :key="member.id" :value="member.id">{{ member.display_name }}</option>
            </select>
          </label>
        </section>

        <section class="card form-section">
          <h2 class="form-section-title"><span class="step-no">03</span> 活动内容 <small class="count-badge">{{ form.activities.length }} 项已选</small></h2>
          <p class="form-hint">从创意库里选一些你们都愿意参考的内容，也可以留空，只围绕聊天与陪伴。看到创意不代表同意实践。</p>
          <div v-if="form.activities.length" class="selected-activities">
            <button v-for="(item, idx) in form.activities" :key="item.creative_id || `custom-${idx}`" type="button" class="selected-chip" @click="removeActivity(idx)">
              {{ item.title }} <Icon name="x" :size="13" />
            </button>
          </div>
          <label class="search-box">
            <Icon name="search" :size="17" />
            <input v-model="activitySearch" type="search" placeholder="搜索创意标题、类别或标签…" aria-label="搜索创意" />
          </label>
          <div class="activity-picker">
            <button
              v-for="item in filteredCreatives"
              :key="item.id"
              type="button"
              class="activity-option"
              :class="{ selected: hasActivity(item.id) }"
              :aria-pressed="hasActivity(item.id)"
              @click="toggleActivity(item)"
            >
              <span class="activity-check"><Icon v-if="hasActivity(item.id)" name="check" :size="14" /></span>
              <span class="grow">
                <strong>{{ item.title }}</strong>
                <small>{{ item.category }} · 强度 {{ item.intensity }} {{ INTENSITY_LABELS[item.intensity] }}</small>
              </span>
            </button>
            <p v-if="filteredCreatives.length === 0" class="small faint">没有匹配的创意，可以清除搜索词。</p>
          </div>
        </section>

        <section class="card form-section">
          <h2 class="form-section-title"><span class="step-no">04</span> 边界与安全约定</h2>
          <div class="form-grid">
            <label class="field">
              <span class="label">这次不做什么、遇到什么就停</span>
              <textarea v-model="form.boundaries" rows="5" maxlength="6000" placeholder="例如：&#10;红灯或「停」立即停止，不需要理由&#10;不触碰颈部&#10;任何一方不舒服就回到拥抱"></textarea>
              <span class="input-hint">边界写得越具体，两个人越安心。任何一方都可以随时暂停或取消，无需解释。</span>
            </label>
            <label class="field">
              <span class="label">准备清单 <small>每行一项</small></span>
              <textarea v-model="form.checklistText" rows="4" maxlength="3000" placeholder="准备温水&#10;放好毛毯&#10;确认安全词与暂停信号"></textarea>
            </label>
          </div>
        </section>

        <section class="card form-section ai-section">
          <div class="row between wrap">
            <div>
              <h2 class="form-section-title no-margin"><span class="step-no">✦</span> 让 AI 起草一份草案 <small>可选</small></h2>
            </div>
            <button type="button" class="btn btn-soft btn-sm" @click="showAi = !showAi">
              <Icon name="sparkle" :size="15" /> {{ showAi ? "收起" : "展开起草" }}
            </button>
          </div>
          <div v-if="showAi" class="ai-panel">
            <p class="form-hint no-margin">所有相关成员授权共同兴趣后，草案才会加入共同匹配的创意。草案不会自动保存或确认。</p>
            <label class="field">
              <span class="label">想补充的想法 <small>会与已授权的摘要一起发送给 AI</small></span>
              <textarea v-model="aiWishes" rows="2" maxlength="1000" placeholder="例如：想轻松一点，先喝茶聊天，只尝试低强度感官体验。"></textarea>
            </label>
            <p v-if="aiError" class="error-text"><Icon name="alert" :size="14" /> {{ aiError }}</p>
            <button type="button" class="btn btn-primary btn-sm" :disabled="aiLoading" @click="generateAiDraft">
              <span v-if="aiLoading" class="spinner"></span><Icon v-else name="sparkle" :size="15" /> {{ aiLoading ? "正在起草…" : "生成草案并填入表单" }}</button>
          </div>
        </section>

        <div v-if="formError" class="error-text form-error" role="alert"><Icon name="alert" :size="16" /> {{ formError }}</div>
        <div class="form-actions">
          <RouterLink :to="backTo" class="btn btn-ghost">取消</RouterLink>
          <button type="submit" class="btn btn-primary btn-lg" :disabled="saving || form.participantIds.length < 2">
            <span v-if="saving" class="spinner"></span><Icon v-else name="save" :size="17" />
            {{ saving ? "保存中…" : editingId ? "保存修改并重新确认" : "保存计划，等待参与者确认" }}
          </button>
        </div>
      </form>
    </template>
  </div>
</template>

<style scoped>
.participant-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 8px; margin: 12px 0; }
.plan-form { display: flex; flex-direction: column; gap: 14px; }
.form-section { padding: 20px; }
.form-section-title {
  display: flex; align-items: center; gap: 9px;
  margin: 0 0 13px; font-family: var(--font-serif);
  font-size: 19px; font-weight: 600; letter-spacing: 0.03em; color: #fff6e4;
}
.form-section-title.no-margin { margin-bottom: 4px; }
.form-section-title small { font-family: var(--font-sans); font-size: 11.5px; font-weight: 400; color: var(--faint); letter-spacing: 0; }
.step-no { font-family: Georgia, serif; font-size: 13px; color: var(--gold); letter-spacing: 0.06em; opacity: 0.85; }
.form-hint { margin: 0 0 12px; font-size: 12.5px; line-height: 1.75; color: var(--muted); }
.form-hint.no-margin { margin-bottom: 0; }
.count-badge { color: var(--gold) !important; margin-left: auto; }
.role-options { display: grid; gap: 9px; }
.role-option {
  position: relative;
  display: flex; align-items: center; gap: 11px;
  padding: 12px 14px; border-radius: 16px;
  border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03);
  cursor: pointer; transition: border-color 0.2s ease, background 0.2s ease;
}
.role-option input { position: absolute; opacity: 0; pointer-events: none; }
.role-option:hover { border-color: rgba(188, 179, 240, 0.3); }
.role-option.active { border-color: rgba(245, 206, 134, 0.42); background: rgba(245, 206, 134, 0.06); }
.role-icon { width: 38px; height: 38px; flex: none; border-radius: 12px; display: grid; place-items: center; color: var(--gold); background: rgba(245, 206, 134, 0.09); }
.role-option strong { display: block; font-size: 13.5px; font-weight: 500; color: #f6eddf; }
.role-option small { display: block; font-size: 11.5px; color: var(--muted); margin-top: 1px; line-height: 1.55; }
.role-option.active::after { content: "✓"; position: absolute; right: 14px; top: 50%; transform: translateY(-50%); color: var(--gold); font-size: 15px; }
.selected-activities { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.selected-chip { display: inline-flex; align-items: center; gap: 5px; padding: 5px 10px; border-radius: 99px; border: 1px solid rgba(245, 206, 134, 0.28); background: rgba(245, 206, 134, 0.09); color: #ffe5b3; font-size: 12px; }
.selected-chip:hover { background: rgba(245, 206, 134, 0.16); }
.search-box { position: relative; display: block; margin-bottom: 9px; }
.search-box > .icon { position: absolute; left: 13px; top: 50%; transform: translateY(-50%); color: var(--faint); }
.search-box input { padding-left: 38px; }
.activity-picker { max-height: 260px; overflow-y: auto; display: grid; gap: 6px; padding-right: 3px; }
.activity-option { display: flex; align-items: center; gap: 10px; width: 100%; text-align: left; padding: 9px 11px; border-radius: 12px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); transition: all 0.18s ease; }
.activity-option:hover { border-color: rgba(188, 179, 240, 0.3); }
.activity-option.selected { border-color: rgba(245, 206, 134, 0.36); background: rgba(245, 206, 134, 0.06); }
.activity-check { width: 22px; height: 22px; flex: none; border-radius: 7px; border: 1px solid var(--line-strong); display: grid; place-items: center; color: #2b1c0d; }
.activity-option.selected .activity-check { background: linear-gradient(135deg, #ffe7b0, #e7b96b); border-color: transparent; }
.activity-option strong { display: block; font-size: 13px; font-weight: 500; color: #f3eadb; line-height: 1.5; }
.activity-option small { display: block; font-size: 11px; color: var(--faint); margin-top: 1px; }
.ai-section { border-color: rgba(188, 179, 240, 0.22); background: linear-gradient(150deg, rgba(51, 39, 94, 0.58), rgba(20, 18, 51, 0.82)); }
.ai-panel { margin-top: 14px; display: flex; flex-direction: column; gap: 10px; }
.form-error { display: flex; align-items: center; gap: 7px; padding: 11px 14px; border-radius: 13px; background: rgba(243, 163, 181, 0.07); border: 1px solid rgba(243, 163, 181, 0.22); }
.form-actions { display: flex; justify-content: flex-end; gap: 10px; flex-wrap: wrap; margin-top: 4px; }
@media (max-width: 480px) {
  .form-section { padding: 16px; }
  .form-actions { flex-direction: column-reverse; }
  .form-actions > * { width: 100%; }
}
</style>
