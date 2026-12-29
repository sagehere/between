<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { del, errorMessage, get, post, put } from "../api";
import { store, toast } from "../store";
import { EVENT_FLAG_LABELS, formatDate, formatDateTimeShort, scrollToReview } from "../utils";
import Icon from "../components/Icon.vue";

const route = useRoute();
const planId = computed(() => String(route.params.id));
const plan = ref<any>(null);
const topics = ref<any[]>([]);
const loading = ref(true);
const error = ref("");
const busy = ref("");
const checked = reactive<Record<string, boolean>>({});

const reviewData = ref<any>(null);
const templates = ref<any[]>([]);
const selectedTemplate = ref("R01");
const reviewDraft = ref<any>(null);
const reviewError = ref("");
const previousAnswers = ref("");
const reviewBusy = ref(false);
const reviewsLoading = ref(false);

const me = computed(() => store.user?.id);
const partnerName = computed(() => {
  const others = (plan.value?.participants || []).filter((p: any) => p.id !== me.value);
  return others.map((p: any) => p.display_name).join("、") || "其他参与者";
});
const bothAgreed = computed(() =>
  (plan.value?.confirmations?.agree?.length || 0) >= (plan.value?.participant_count || 2),
);
const bothReady = computed(() =>
  (plan.value?.confirmations?.ready?.length || 0) >= (plan.value?.participant_count || 2),
);
const topicTitle = computed(() => {
  const found = topics.value.find((t: any) => t.id === plan.value?.topic_id);
  return found ? `${found.category} · ${found.title}` : "";
});

const stateMessages: Record<string, string> = {
  negotiating: "等待所有参与者分别确认同一版计划。都用各自账号确认后，才会显示「计划已商定」。",
  agreed: "计划已商定。正式开始时，还需要所有参与者再次确认此刻仍愿意参与。",
  ready: "所有参与者当前愿意开始。任何人都可以撤回确认，也可以点击「开始探索」。",
  in_progress: "探索正在进行中。任何人想停下来，都可以直接暂停或取消；结束后请各自填写复盘。",
  paused: "计划已暂停。暂停不需要理由；恢复后需要所有参与者重新进行开始前确认。",
  ended: "这次探索已结束。你们可以各自独立填写复盘，并逐项选择愿意分享的内容。",
  cancelled: "这份计划已取消，不能在原计划上继续。情况有变时，可以重新商量一份新的计划。",
};
const stateMessage = computed(() => {
  if (!plan.value) return "";
  if (plan.value.state === "negotiating" && plan.value.version > 1) {
    return "计划已被修改，原有两轮确认全部失效。请所有参与者查看最新版本，重新确认分工、活动与边界。";
  }
  return stateMessages[plan.value.state] || "";
});
const lastChangeFlags = computed<string[]>(() => {
  if (!plan.value || plan.value.version <= 1) return [];
  const entry = (plan.value.history || []).find((h: any) => h.version === plan.value.version);
  return (entry?.change_flags || []).filter((f: string) => f !== "created").map((f: string) => EVENT_FLAG_LABELS[f] || f);
});
const flowSteps = computed(() => {
  if (!plan.value) return [];
  const s = plan.value.state;
  const statusFor = (i: number) => {
    if (s === "cancelled") return "todo";
    if (i === 0) return s === "negotiating" ? "current" : s === "paused" && !bothAgreed.value ? "current" : "done";
    if (i === 1) {
      if (s === "negotiating") return "todo";
      if (s === "agreed") return "current";
      if (s === "paused") return bothReady.value ? "done" : "current";
      return "done";
    }
    if (s === "ready") return "current";
    if (s === "in_progress") return "current";
    if (s === "ended") return "done";
    return "todo";
  };
  return [
    { label: "商定计划", status: statusFor(0) },
    { label: "开始前再确认", status: statusFor(1) },
    { label: "开始探索 / 回望", status: statusFor(2) },
  ];
});

function stateTagClass(state: string): string {
  if (["ready", "in_progress"].includes(state)) return "tag-gold";
  if (["negotiating", "agreed", "paused"].includes(state)) return "tag-lilac";
  if (state === "ended") return "tag-green";
  return "tag-muted";
}

function isConfirmed(roundKey: "agree" | "ready", userId: number): boolean {
  return (plan.value?.confirmations?.[roundKey] || []).includes(userId);
}

function checklistKey(index: number | string): string {
  return `${plan.value?.version}-${index}`;
}

function rangeValues(min: number, max: number): number[] {
  const values: number[] = [];
  for (let v = min; v <= max; v += 1) values.push(v);
  return values;
}

async function loadTopics() {
  if (topics.value.length) return;
  try {
    topics.value = (await get("/api/topics")).items || [];
  } catch {
    topics.value = [];
  }
}

function populateReviewDraft(myReview: any) {
  reviewDraft.value = {
    version: myReview.updated_at,
    template_id: myReview.template_id,
    template_name: myReview.template_name,
    status: myReview.status,
    fields: myReview.fields.map((f: any) => ({
      key: f.key,
      label: f.label,
      type: f.type,
      hint: f.hint || "",
      min: f.min ?? 1,
      max: f.max ?? 5,
      value: f.value,
      shared: !!f.shared,
    })),
  };
  reviewError.value = "";
}

async function loadReviews() {
  if (!plan.value || plan.value.lifecycle !== "ended") {
    reviewData.value = null;
    return;
  }
  reviewsLoading.value = true;
  try {
    const [reviews, tpl] = await Promise.all([
      get(`/api/plans/${planId.value}/reviews`),
      templates.value.length ? Promise.resolve({ items: templates.value }) : get("/api/review-templates"),
    ]);
    reviewData.value = reviews;
    if (!templates.value.length) templates.value = tpl.items || [];
    if (reviews.my_review) populateReviewDraft(reviews.my_review);
    else if (!reviewDraft.value) {
      const preferred = templates.value.find((t: any) => t.id === "R01") || templates.value[0];
      if (preferred) selectedTemplate.value = preferred.id;
    }
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    reviewsLoading.value = false;
  }
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const data = await get(`/api/plans/${encodeURIComponent(planId.value)}`);
    plan.value = data;
    await loadTopics();
    if (data.lifecycle === "ended") await loadReviews();
    else reviewData.value = null;
    if (route.query.focus === "review") window.setTimeout(scrollToReview, 300);
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

onMounted(load);
watch(
  () => route.params.id,
  () => {
    reviewDraft.value = null;
    previousAnswers.value = "";
    selectedTemplate.value = "R01";
    load();
  },
);

async function act(action: string) {
  if (busy.value || !plan.value) return;
  if (action === "cancel" && !window.confirm("确定取消这份计划吗？取消后不能恢复。")) return;
  if (action === "end" && !window.confirm("结束后，你们可以各自填写复盘。确定结束本次探索吗？")) return;
  if (action === "pause" && !window.confirm("暂停计划后，恢复时需要所有参与者重新进行开始前确认。确定暂停吗？")) return;
  busy.value = action;
  try {
    const id = encodeURIComponent(planId.value);
    let data: any;
    if (action === "agree" || action === "ready") {
      data = await post(`/api/plans/${id}/confirmations`, { round: action === "agree" ? 1 : 2, version: plan.value.version });
    }
    else if (action === "withdraw-agree") data = await del(`/api/plans/${id}/confirmations/1`);
    else if (action === "withdraw-ready") data = await del(`/api/plans/${id}/confirmations/2`);
    else if (action === "start") data = await post(`/api/plans/${id}/start`);
    else if (action === "pause") data = await post(`/api/plans/${id}/pause`);
    else if (action === "resume") data = await post(`/api/plans/${id}/resume`);
    else if (action === "cancel") data = await post(`/api/plans/${id}/cancel`);
    else if (action === "end") data = await post(`/api/plans/${id}/end`);
    if (!data) return;
    plan.value = data;
    if (action === "agree") toast(data.state === "agreed" ? "你们已经共同商定这一版计划。" : "已确认这一版计划，等待其他参与者确认。", "success");
    else if (action === "ready") toast(data.state === "ready" ? "所有参与者都确认此刻愿意开始。" : "已确认此刻仍愿意，等待其他参与者确认。", "success");
    else if (action === "withdraw-agree" || action === "withdraw-ready") toast("已撤回你的确认。", "success");
    else if (action === "start") toast("探索开始了。慢慢来。", "success");
    else if (action === "pause") toast("计划已暂停。", "info");
    else if (action === "resume") toast("计划已恢复，请所有参与者重新完成开始前确认。", "info");
    else if (action === "cancel") toast("计划已取消。", "info");
    else if (action === "end") {
      toast("本次探索已结束。现在可以各自填写复盘。", "success");
      await loadReviews();
    }
    if (data.state === "ended") await loadReviews();
  } catch (e: any) {
    if (e.status === 409) await load();
    toast(errorMessage(e), "error");
  } finally {
    busy.value = "";
  }
}

function startReview() {
  const template = templates.value.find((t: any) => t.id === selectedTemplate.value);
  if (!template) {
    toast("请先选择一个复盘模板", "error");
    return;
  }
  reviewDraft.value = {
    template_id: template.id,
    template_name: template.name,
    status: "new",
    fields: (template.items || []).map((item: any) => ({
      key: item.key,
      label: item.label,
      type: item.type,
      hint: item.hint || "",
      min: item.min ?? 1,
      max: item.max ?? 5,
      value: item.type === "scale" ? null : "",
      shared: false,
    })),
  };
  reviewError.value = "";
}

async function saveReview(submit: boolean) {
  if (!reviewDraft.value || reviewBusy.value) return;
  reviewError.value = "";
  const fields = reviewDraft.value.fields;
  if (submit) {
    const missingScale = fields.filter((f: any) => f.type === "scale" && (f.value === null || f.value === undefined || f.value === ""));
    if (missingScale.length) {
      reviewError.value = "提交前请先完成所有评分：" + missingScale.map((f: any) => f.label).join("、");
      return;
    }
  }
  reviewBusy.value = true;
  try {
    const id = encodeURIComponent(planId.value);
    const payload = {
      version: reviewDraft.value.version,
      template_id: reviewDraft.value.template_id,
      fields: fields.map((f: any) => ({
        key: f.key,
        value: f.type === "text" ? (f.value ?? "") : f.value,
        shared: !!f.shared,
      })),
    };
    const saved = await put(`/api/plans/${id}/reviews`, payload);
    reviewDraft.value.version = saved.my_review.updated_at;
    if (submit) {
      const submitted = await post(`/api/plans/${id}/reviews/submit`, { version: saved.my_review.updated_at });
      reviewData.value = submitted;
      if (submitted.my_review) populateReviewDraft(submitted.my_review);
      toast("你的复盘已提交。未分享的内容始终只有你自己可见。", "success");
    } else {
      reviewData.value = saved;
      if (saved.my_review) populateReviewDraft(saved.my_review);
      toast(saved.my_review?.status === "submitted" ? "已保存，分享设置立即生效。" : "草稿已保存。", "success");
    }
  } catch (e: any) {
    if (e.status === 409) {
      previousAnswers.value = fields.map((f: any) => f.label + "：" + (f.value ?? "")).join("\n");
      await loadReviews();
    }
    reviewError.value = errorMessage(e);
  } finally {
    reviewBusy.value = false;
  }
}
</script>

<template>
  <div class="page plan-detail-page">
    <RouterLink :to="{ name: 'plans' }" class="back-link"><Icon name="chevron-left" :size="16" /> 返回计划列表</RouterLink>

    <div v-if="loading && !plan" class="loading-line"><span class="spinner"></span> 正在展开这份约定…</div>
    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>没有找到这份计划</h3>
      <p>{{ error }}</p>
      <RouterLink :to="{ name: 'plans' }" class="btn btn-primary btn-sm">回到计划列表</RouterLink>
    </div>

    <template v-else-if="plan">
      <!-- hero -->
      <header class="plan-hero card" :class="`state-${plan.state}`">
        <div class="plan-hero-top">
          <div class="chip-row">
            <span class="tag" :class="stateTagClass(plan.state)">{{ plan.state_label }}</span>
            <span class="tag tag-muted">第 {{ plan.version }} 版</span>
            <span v-if="plan.my_role_label" class="tag tag-muted">我的角色：{{ plan.my_role_label }}</span>
          </div>
          <RouterLink v-if="plan.can.edit" :to="{ name: 'plan-edit', params: { id: plan.id } }" class="btn btn-ghost btn-sm">
            <Icon name="edit" :size="15" /> 修改计划
          </RouterLink>
        </div>
        <h1 class="plan-detail-title">{{ plan.title }}</h1>
        <p v-if="plan.description" class="plan-detail-desc">{{ plan.description }}</p>
        <div class="plan-meta-grid">
          <div class="meta-item">
            <Icon name="clock" :size="17" />
            <div><small>计划时间</small><strong>{{ plan.scheduled_at ? formatDate(plan.scheduled_at) : "未定时间" }}</strong></div>
          </div>
          <div v-if="topicTitle" class="meta-item">
            <Icon name="layers" :size="17" />
            <div><small>关联主题</small><strong>{{ topicTitle }}</strong></div>
          </div>
          <div class="meta-item">
            <Icon name="refresh" :size="17" />
            <div><small>当前版本</small><strong>第 {{ plan.version }} 版</strong></div>
          </div>
        </div>

        <div class="flow-steps" v-if="plan.state !== 'cancelled' && plan.state !== 'ended'">
          <div v-for="(step, i) in flowSteps" :key="step.label" class="flow-step" :class="step.status">
            <span class="flow-dot">{{ step.status === "done" ? "✓" : i + 1 }}</span>
            <span>{{ step.label }}</span>
            <span v-if="i < flowSteps.length - 1" class="flow-line"></span>
          </div>
        </div>

        <div class="state-banner" :class="`banner-${plan.state}`">
          <Icon :name="plan.state === 'ready' ? 'sparkle' : plan.state === 'ended' ? 'feather' : plan.state === 'cancelled' ? 'x' : plan.state === 'paused' ? 'clock' : 'shield'" :size="19" />
          <div>
            <p>{{ stateMessage }}</p>
            <p v-if="lastChangeFlags.length" class="last-change"><strong>这一版的变化：</strong>{{ lastChangeFlags.join("、") }}</p>
          </div>
        </div>
      </header>

      <!-- roles -->
      <section class="card detail-section">
        <h2 class="detail-heading"><Icon name="user" :size="18" /> 这一次的角色分工 <small>每份计划单独选择，可以互换</small></h2>
        <div class="role-pair">
          <div v-for="p in plan.participants" :key="p.id" class="person-role" :class="{ me: p.id === me, lead: p.role === 'lead', co: p.role === 'co' }">
            <div class="avatar-lg">{{ p.display_name.slice(0, 1) }}</div>
            <div class="grow">
              <div class="row wrap">
                <strong>{{ p.display_name }}</strong>
                <span v-if="p.id === me" class="tag tag-gold">你</span>
              </div>
              <span class="role-title" :class="p.role"><Icon :name="p.role === 'co' ? 'handshake' : p.role === 'lead' ? 'star' : 'feather'" :size="14" /> {{ p.role_label }}</span>
            </div>
          </div>
        </div>
      </section>

      <!-- activities -->
      <section class="card detail-section">
        <h2 class="detail-heading"><Icon name="sparkle" :size="18" /> 活动内容 <small>{{ plan.activities.length }} 项</small></h2>
        <div v-if="plan.activities.length" class="detail-activities">
          <div v-for="(act, i) in plan.activities" :key="i" class="detail-activity">
            <span class="activity-bullet">{{ String(Number(i) + 1).padStart(2, "0") }}</span>
            <span>{{ act.title }}</span>
          </div>
        </div>
        <p v-else class="small muted">还没有指定具体活动。你们可以只围绕聊天、陪伴与放松，或之后再补充。</p>
        <p class="small faint mt-8">活动内容只是参考，不代表必须完成；身体或情绪不舒服时随时可以停下。</p>
      </section>

      <!-- boundaries and checklist -->
      <section class="card detail-section">
        <h2 class="detail-heading"><Icon name="shield" :size="18" /> 边界与准备</h2>
        <div class="boundaries-block">
          <h3 class="sub-heading">我们的边界</h3>
          <p v-if="plan.boundaries" class="quote">{{ plan.boundaries }}</p>
          <p v-else class="small muted">还没有写下具体边界。建议在开始前一起补充：什么不做什么，遇到什么就停。</p>
        </div>
        <div class="checklist-block">
          <h3 class="sub-heading">准备清单 <small>可以在这里勾选，仅作为当次查看时的提醒</small></h3>
          <div v-if="plan.checklist.length" class="detail-checklist">
            <label v-for="(item, i) in plan.checklist" :key="i" class="check-row checklist-row" :class="{ done: checked[checklistKey(i)] }">
              <input v-model="checked[checklistKey(i)]" type="checkbox" />
              <span>{{ item }}</span>
            </label>
          </div>
          <p v-else class="small muted">还没有准备清单。水、毛毯与确认安全信号，都是温柔的开始。</p>
        </div>
      </section>

      <!-- confirmation -->
      <section class="card confirm-card">
        <details :open="!['cancelled', 'ended'].includes(plan.state)">
          <summary>参与者确认 <small>{{ plan.state_label }}</small></summary>
        <h2 class="detail-heading big">每个人只能确认自己的意愿</h2>
        <p class="small muted confirm-lead">确认分两轮，都针对当前的第 {{ plan.version }} 版。任何人都不能代替别人确认；撤回、暂停或取消随时有效。</p>

        <div class="confirm-grid">
          <div class="confirm-round" :class="{ active: plan.state === 'negotiating', complete: bothAgreed && plan.state !== 'negotiating' }">
            <div class="round-head">
              <span class="round-num">1</span>
              <div>
                <h3>商定这一版计划</h3>
                <p>确认你同意的是第 {{ plan.version }} 版的分工、活动与边界。</p>
              </div>
            </div>
            <div class="person-checks">
              <div v-for="p in plan.participants" :key="p.id" class="person-check" :class="{ checked: isConfirmed('agree', p.id) }">
                <span class="check-circle"><Icon v-if="isConfirmed('agree', p.id)" name="check" :size="13" /></span>
                <span class="grow">{{ p.display_name }}<small v-if="p.id === me">（你）</small></span>
                <span class="check-text">{{ isConfirmed("agree", p.id) ? "已确认" : "未确认" }}</span>
              </div>
            </div>
            <div class="round-actions">
              <button v-if="plan.can.confirm_agree" type="button" class="btn btn-primary btn-sm" :disabled="!!busy" @click="act('agree')">
                <span v-if="busy === 'agree'" class="spinner"></span><Icon v-else name="check" :size="15" /> 我确认这一版计划
              </button>
              <button v-if="plan.can.withdraw_agree" type="button" class="btn btn-ghost btn-sm" :disabled="!!busy" @click="act('withdraw-agree')">
                撤回我的商定确认
              </button>
              <span v-if="plan.state === 'negotiating' && plan.my_confirmations.agree" class="small muted round-note">等待 {{ partnerName }} 确认</span>
              <span v-else-if="!['active', 'paused'].includes(plan.lifecycle)" class="small faint round-note">计划已{{ plan.state === "ended" ? "结束" : "取消" }}</span>
            </div>
          </div>

          <div class="confirm-round" :class="{ active: plan.state === 'agreed', complete: bothReady && plan.state !== 'agreed' && plan.state !== 'negotiating', disabled: !['agreed', 'ready', 'in_progress'].includes(plan.state) }">
            <div class="round-head">
              <span class="round-num">2</span>
              <div>
                <h3>开始前，再次确认此刻愿意</h3>
                <p>所有参与者分别确认自己现在仍然愿意参与，才会显示可以开始。</p>
              </div>
            </div>
            <div class="person-checks">
              <div v-for="p in plan.participants" :key="p.id" class="person-check" :class="{ checked: isConfirmed('ready', p.id) }">
                <span class="check-circle"><Icon v-if="isConfirmed('ready', p.id)" name="check" :size="13" /></span>
                <span class="grow">{{ p.display_name }}<small v-if="p.id === me">（你）</small></span>
                <span class="check-text">{{ isConfirmed("ready", p.id) ? "已再次确认" : "未确认" }}</span>
              </div>
            </div>
            <div class="round-actions">
              <button v-if="plan.can.confirm_ready" type="button" class="btn btn-primary btn-sm" :disabled="!!busy" @click="act('ready')">
                <span v-if="busy === 'ready'" class="spinner"></span><Icon v-else name="check" :size="15" /> 此刻仍愿意，确认开始
              </button>
              <button v-if="plan.can.withdraw_ready" type="button" class="btn btn-ghost btn-sm" :disabled="!!busy" @click="act('withdraw-ready')">
                撤回我的再次确认
              </button>
              <span v-if="plan.state === 'negotiating'" class="small faint round-note">所有参与者先完成第一轮确认后可用</span>
              <span v-else-if="plan.state === 'agreed' && plan.my_confirmations.ready" class="small muted round-note">等待 {{ partnerName }} 确认</span>
              <span v-else-if="plan.state === 'paused'" class="small faint round-note">恢复计划后才能再次确认</span>
              <span v-else-if="plan.state === 'cancelled' || plan.state === 'ended'" class="small faint round-note">当前状态不需要确认</span>
            </div>
          </div>
        </div>
        </details>

        <div class="plan-controls">
          <button v-if="plan.can.start" type="button" class="btn btn-primary btn-lg" :disabled="!!busy" @click="act('start')">
            <span v-if="busy === 'start'" class="spinner"></span><Icon v-else name="sparkle" :size="18" /> 开始探索
          </button>
          <button v-if="plan.can.end" type="button" class="btn btn-primary btn-lg" :disabled="!!busy" @click="act('end')">
            <span v-if="busy === 'end'" class="spinner"></span><Icon v-else name="check" :size="18" /> 结束本次探索
          </button>
          <button v-if="plan.can.pause" type="button" class="btn btn-ghost" :disabled="!!busy" @click="act('pause')">
            <Icon name="clock" :size="16" /> 暂停计划
          </button>
          <button v-if="plan.can.resume" type="button" class="btn btn-soft" :disabled="!!busy" @click="act('resume')">
            <Icon name="refresh" :size="16" /> 恢复计划
          </button>
          <button v-if="plan.can.cancel" type="button" class="btn btn-rose" :disabled="!!busy" @click="act('cancel')">
            <Icon name="x" :size="16" /> 取消计划
          </button>
        </div>
        <p v-if="plan.can.pause || plan.can.cancel" class="small faint confirm-foot">任何参与者都可以随时暂停或取消，不需要解释。暂停或取消不会被视为「不配合」。</p>
      </section>

      <!-- history -->
      <details v-if="plan.history.length > 1" class="card detail-section">
        <summary>版本记录 <small>{{ plan.history.length }} 版</small></summary>
        <div class="history-list">
          <div v-for="h in [...plan.history].reverse()" :key="h.version" class="history-item" :class="{ current: h.version === plan.version }">
            <span class="history-version">v{{ h.version }}</span>
            <div class="grow">
              <div class="row wrap">
                <span class="tag" :class="h.version === plan.version ? 'tag-gold' : 'tag-muted'">{{ h.version === plan.version ? "当前版本" : "历史版本" }}</span>
                <small class="faint">{{ formatDateTimeShort(h.created_at) }}</small>
              </div>
              <p class="small muted mt-4">{{ (h.change_flags || []).filter((f: string) => f !== "created").map((f: string) => EVENT_FLAG_LABELS[f] || f).join("、") || "创建了这份计划" }}</p>
            </div>
          </div>
        </div>
      </details>

      <!-- reviews -->
      <section v-if="plan.lifecycle === 'ended'" id="review-section" class="card review-card">
        <p class="eyebrow"><Icon name="pen" :size="14" /> {{ plan.participant_count > 2 ? "多人复盘" : "双人复盘" }}</p>
        <h2 class="detail-heading big">各自填写，逐项决定分享</h2>
        <p class="small muted review-lead">{{ reviewData?.privacy_note || "参与者独立填写，每项内容由你决定是否分享给其他参与者。" }}</p>

        <div v-if="reviewsLoading && !reviewData" class="loading-line"><span class="spinner"></span> 正在读取复盘…</div>
        <template v-else-if="reviewData">
          <div class="my-review">
            <div class="row between wrap">
              <h3 class="sub-heading no-margin"><Icon name="pen" :size="16" /> 你的复盘</h3>
              <span v-if="reviewData.my_review" class="tag" :class="reviewData.my_review.status === 'submitted' ? 'tag-green' : 'tag-gold'">
                {{ reviewData.my_review.status === "submitted" ? "已提交" : "草稿 · 尚未提交" }}
              </span>
            </div>

            <p v-if="!reviewDraft && !templates.length" class="muted">暂无可用复盘模板，请联系管理员。</p>
            <template v-else-if="!reviewDraft">
              <p class="small muted mt-8">选择一套适合这次体验的复盘模板。提交前，每一项都可以单独决定是否分享给其他参与者。</p>
              <div class="template-list">
                <button
                  v-for="t in templates"
                  :key="t.id"
                  type="button"
                  class="template-option"
                  :class="{ active: selectedTemplate === t.id }"
                  @click="selectedTemplate = t.id"
                >
                  <span class="template-radio"></span>
                  <span class="grow">
                    <strong>{{ t.name }}</strong>
                    <small>{{ t.description }}</small>
                  </span>
                </button>
              </div>
              <button type="button" class="btn btn-primary btn-sm mt-12" @click="startReview"><Icon name="pen" :size="15" /> 开始填写复盘</button>
            </template>

            <template v-else>
              <p class="review-template-line">模板：{{ reviewDraft.template_name }} <span v-if="reviewDraft.status === 'submitted'" class="green-text">· 分享设置保存后生效</span></p>
              <details v-if="previousAnswers" class="mb-14">
                <summary>查看本页冲突前的回答（仅供核对，离开后清除）</summary>
                <textarea readonly rows="5" aria-label="冲突前的回答" :value="previousAnswers"></textarea>
              </details>
              <div class="review-fields">
                <div v-for="field in reviewDraft.fields" :key="field.key" class="review-field" :class="{ shared: field.shared }">
                  <div class="row between wrap review-field-head">
                    <label class="label">{{ field.label }}</label>
                    <label class="share-toggle" :class="{ on: field.shared }">
                      <input v-model="field.shared" type="checkbox" :disabled="reviewBusy" />
                      <Icon :name="field.shared ? 'eye' : 'eye-off'" :size="14" />
                      {{ field.shared ? (plan.participant_count > 2 ? "分享给其他参与者" : "分享给伴侣") : "仅自己可见" }}
                    </label>
                  </div>
                  <p v-if="field.hint" class="input-hint">{{ field.hint }}</p>
                  <div v-if="field.type === 'scale'" class="scale-row" role="group" :aria-label="field.label">
                    <button
                      v-for="n in rangeValues(field.min ?? 1, field.max ?? 5)"
                      :key="n"
                      type="button"
                      class="scale-btn" :disabled="reviewBusy"
                      :class="{ active: field.value === n }"
                      :aria-pressed="field.value === n"
                      @click="field.value = n"
                    >{{ n }}</button>
                    <span class="small faint scale-hint">{{ field.value === null || field.value === "" ? "尚未选择" : `已选 ${field.value} / ${field.max ?? 5}` }}</span>
                  </div>
                  <textarea v-else v-model="field.value" :disabled="reviewBusy" rows="3" maxlength="5000" :placeholder="field.hint || '写下你的感受……'"></textarea>
                </div>
              </div>
              <p v-if="reviewError" class="error-text review-error"><Icon name="alert" :size="15" /> {{ reviewError }}</p>
              <div class="review-actions">
                <button type="button" class="btn btn-ghost" :disabled="reviewBusy" @click="saveReview(false)">
                  <span v-if="reviewBusy" class="spinner"></span><Icon v-else name="save" :size="15" />
                  {{ reviewDraft.status === "submitted" ? "保存分享修改" : "保存草稿" }}
                </button>
                <button v-if="reviewDraft.status !== 'submitted'" type="button" class="btn btn-primary" :disabled="reviewBusy" @click="saveReview(true)">
                  <Icon name="check" :size="16" /> 提交我的复盘
                </button>
                <span v-else class="small green-text">已提交 · 可继续调整分享设置</span>
              </div>
            </template>
          </div>

          <div class="divider"></div>

          <div class="partner-shared">
            <h3 class="sub-heading"><Icon name="heart" :size="16" /> {{ reviewData.partner_name || "伴侣" }}愿意分享的部分</h3>
            <div v-if="reviewData.participants_shared.length === 0" class="empty-inline">
              其他参与者还没有分享任何复盘内容。未勾选分享的字段永远不会显示在这里，也无法从平均分中推算。
            </div>
            <div v-else class="shared-list">
              <div v-for="entry in reviewData.participants_shared" :key="`${entry.author_id}-${entry.key}`" class="shared-entry">
                <span class="shared-label"><strong v-if="plan.participant_count > 2">{{ entry.author_name }} · </strong>{{ entry.label }}</span>
                <div v-if="entry.type === 'scale'" class="shared-scale"><strong>{{ entry.value }}</strong><span>/ 5</span></div>
                <blockquote v-else class="quote">{{ entry.value }}</blockquote>
              </div>
            </div>
          </div>

          <div class="averages">
            <h3 class="sub-heading"><Icon name="layers" :size="16" /> 参与者已分享评分的平均分</h3>
            <p class="small faint">只统计大家明确勾选分享的评分。未分享的评分不计入，也不会被平均分透露。</p>
            <div v-if="reviewData.shared_averages.length" class="averages-list">
              <div v-for="avg in reviewData.shared_averages" :key="avg.key" class="average-item">
                <div class="row between">
                  <span>{{ avg.label }}</span>
                  <strong>{{ avg.average }} <small>/ {{ avg.max }}</small></strong>
                </div>
                <div class="avg-track"><div class="avg-fill" :style="{ width: `${((avg.average - avg.min) / (avg.max - avg.min)) * 100}%` }"></div></div>
                <span class="small faint">基于 {{ avg.count }} 条已分享评分</span>
              </div>
            </div>
            <p v-else class="empty-inline">还没有参与者愿意分享的评分。</p>
          </div>
        </template>
      </section>
      <p v-else class="small faint review-locked-note"><Icon name="lock" :size="13" /> 计划结束后，你们可以在这里各自填写复盘并逐项选择分享。</p>
    </template>
  </div>
</template>

<style scoped>
.plan-hero { padding: 22px 22px 20px; margin-bottom: 14px; }
.plan-hero.state-ready, .plan-hero.state-in_progress { border-color: rgba(245, 206, 134, 0.34); background: linear-gradient(155deg, rgba(68, 52, 78, 0.62), rgba(24, 21, 56, 0.88)); }
.plan-hero.state-negotiating.version-changed { }
.plan-hero-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 11px; }
.plan-detail-title { margin: 0 0 7px; font-family: var(--font-serif); font-size: clamp(27px, 5.5vw, 38px); font-weight: 600; line-height: 1.35; letter-spacing: 0.03em; color: #fff7e8; }
.plan-detail-desc { margin: 0 0 14px; color: #d1cae9; font-size: 14px; line-height: 1.85; max-width: 65ch; white-space: pre-wrap; }
.plan-meta-grid { display: grid; gap: 8px 18px; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); margin-bottom: 14px; }
.meta-item { display: flex; align-items: flex-start; gap: 8px; color: var(--gold); }
.meta-item .icon { margin-top: 3px; opacity: 0.85; }
.meta-item small { display: block; color: var(--faint); font-size: 10.5px; letter-spacing: 0.06em; line-height: 1.5; }
.meta-item strong { display: block; font-size: 12.5px; font-weight: 400; color: #e4dcf6; line-height: 1.6; }
.flow-steps { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 11px 0 2px; margin-bottom: 10px; }
.flow-step { display: flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--faint); flex: 1; min-width: 120px; position: relative; }
.flow-dot { width: 23px; height: 23px; flex: none; border-radius: 50%; display: grid; place-items: center; border: 1px solid var(--line-strong); font-size: 10.5px; color: var(--faint); }
.flow-step.done { color: #c5b2ee; }
.flow-step.done .flow-dot { background: rgba(159, 227, 194, 0.15); border-color: rgba(159, 227, 194, 0.35); color: var(--green); }
.flow-step.current { color: var(--gold); }
.flow-step.current .flow-dot { background: rgba(245, 206, 134, 0.16); border-color: rgba(245, 206, 134, 0.5); color: var(--gold); box-shadow: 0 0 14px rgba(245, 206, 134, 0.25); }
.flow-line { flex: 1; height: 1px; background: linear-gradient(90deg, var(--line-strong), transparent); min-width: 12px; }
.state-banner { display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px; border-radius: 15px; border: 1px solid rgba(188, 179, 240, 0.2); background: rgba(143, 121, 224, 0.09); color: #e4dcfa; font-size: 13px; line-height: 1.75; }
.state-banner.banner-ready, .state-banner.banner-in_progress { border-color: rgba(245, 206, 134, 0.3); background: rgba(245, 206, 134, 0.07); color: #f0dfbe; }
.state-banner.banner-ended { border-color: rgba(159, 227, 194, 0.24); background: rgba(159, 227, 194, 0.06); color: #c9eadc; }
.state-banner.banner-paused, .state-banner.banner-cancelled { border-color: var(--line); background: rgba(255, 255, 255, 0.035); color: var(--muted); }
.state-banner .icon { margin-top: 4px; flex: none; }
.state-banner p { margin: 0; }
.last-change { margin-top: 6px !important; color: #ffe2ab; font-size: 12px; }

.detail-section { margin-bottom: 14px; padding: 19px 21px; }
.detail-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin: 0 0 13px; font-family: var(--font-serif); font-size: 19px; font-weight: 600; color: #fff5e3; letter-spacing: 0.03em; }
.detail-heading.big { font-size: 22px; margin-bottom: 8px; }
.detail-heading small { font-family: var(--font-sans); font-size: 11.5px; font-weight: 400; color: var(--faint); letter-spacing: 0; }
.role-pair { display: grid; gap: 10px; grid-template-columns: 1fr; }
@media (min-width: 560px) { .role-pair { grid-template-columns: 1fr 1fr; } }
.person-role { display: flex; align-items: center; gap: 12px; padding: 13px 14px; border-radius: 16px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03); }
.person-role.me { border-color: rgba(245, 206, 134, 0.28); background: rgba(245, 206, 134, 0.045); }
.avatar-lg { width: 44px; height: 44px; flex: none; border-radius: 50%; display: grid; place-items: center; font-family: var(--font-serif); font-size: 19px; color: #2a1c0d; background: radial-gradient(circle at 30% 25%, #fff3cf, #e9bf7f 68%, #b88446); box-shadow: 0 0 20px rgba(245, 206, 134, 0.2); }
.person-role strong { font-family: var(--font-serif); font-size: 16px; font-weight: 500; color: #f9f0df; }
.role-title { display: inline-flex; align-items: center; gap: 4px; margin-top: 3px; font-size: 12px; color: var(--muted); }
.role-title.lead { color: var(--gold); }
.role-title.co { color: #d7ccff; }
.detail-activities { display: grid; gap: 7px; }
.detail-activity { display: flex; align-items: center; gap: 10px; padding: 9px 12px; border-radius: 12px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.028); font-size: 13.5px; color: #eae2f7; }
.activity-bullet { font-family: Georgia, serif; font-size: 11px; color: var(--gold); opacity: 0.8; }
.boundaries-block { margin-bottom: 16px; }
.sub-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin: 0 0 8px; font-size: 13px; font-weight: 500; color: #eadff5; letter-spacing: 0.03em; }
.sub-heading.no-margin { margin-bottom: 0; }
.sub-heading small { font-weight: 400; color: var(--faint); font-size: 11px; letter-spacing: 0; }
.detail-checklist { display: grid; gap: 5px; }
.checklist-row { padding: 6px 9px; border-radius: 10px; color: #dcd4ee; }
.checklist-row:hover { background: rgba(255, 255, 255, 0.03); }
.checklist-row.done span:last-child { text-decoration: line-through; color: var(--faint); }

.confirm-card { margin-bottom: 14px; padding: 21px; border-color: rgba(188, 179, 240, 0.17); }
.confirm-lead { margin: 0 0 14px; line-height: 1.75; }
.confirm-grid { display: grid; gap: 11px; grid-template-columns: 1fr; }
@media (min-width: 680px) { .confirm-grid { grid-template-columns: 1fr 1fr; } }
.confirm-round { padding: 15px 15px 13px; border-radius: 18px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); transition: border-color 0.2s ease, background 0.2s ease, opacity 0.2s ease; }
.confirm-round.active { border-color: rgba(245, 206, 134, 0.36); background: rgba(245, 206, 134, 0.045); }
.confirm-round.complete { border-color: rgba(159, 227, 194, 0.25); background: rgba(159, 227, 194, 0.035); }
.confirm-round.disabled { opacity: 0.68; }
.round-head { display: flex; align-items: flex-start; gap: 10px; margin-bottom: 12px; }
.round-num { width: 27px; height: 27px; flex: none; border-radius: 50%; display: grid; place-items: center; border: 1px solid rgba(245, 206, 134, 0.4); color: var(--gold); font-family: Georgia, serif; font-size: 13px; background: rgba(245, 206, 134, 0.07); }
.round-head h3 { margin: 0 0 3px; font-family: var(--font-serif); font-size: 16px; font-weight: 500; color: #fbf1df; line-height: 1.5; }
.round-head p { margin: 0; font-size: 11.5px; color: var(--muted); line-height: 1.65; }
.person-checks { display: grid; gap: 5px; margin-bottom: 11px; }
.person-check { display: flex; align-items: center; gap: 8px; padding: 6px 9px; border-radius: 10px; background: rgba(0, 0, 0, 0.14); font-size: 12.5px; color: var(--muted); }
.person-check.checked { color: #e7f5ee; }
.check-circle { width: 20px; height: 20px; flex: none; border-radius: 50%; display: grid; place-items: center; border: 1px solid var(--line-strong); color: #0d2a1d; }
.person-check.checked .check-circle { background: linear-gradient(135deg, #b7f1d8, #70c9a2); border-color: transparent; }
.person-check small { color: var(--faint); font-size: 11px; }
.check-text { font-size: 11px; color: var(--faint); }
.person-check.checked .check-text { color: var(--green); }
.round-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-height: 34px; }
.round-note { font-size: 11.5px; }
.plan-controls { display: flex; flex-wrap: wrap; gap: 9px; margin-top: 16px; align-items: center; }
.confirm-foot { margin: 14px 0 0; line-height: 1.7; text-align: center; }

.history-list { display: grid; gap: 7px; }
.history-item { display: flex; align-items: flex-start; gap: 11px; padding: 10px 12px; border-radius: 12px; border: 1px solid transparent; }
.history-item.current { background: rgba(245, 206, 134, 0.05); border-color: rgba(245, 206, 134, 0.18); }
.history-version { font-family: Georgia, serif; font-size: 15px; color: var(--gold); min-width: 30px; padding-top: 1px; }

.review-card { padding: 21px; border-color: rgba(188, 179, 240, 0.2); background: linear-gradient(160deg, rgba(41, 34, 85, 0.74), rgba(18, 17, 45, 0.88)); scroll-margin-top: 80px; }
.review-lead { margin: 0 0 16px; line-height: 1.75; }
.my-review .sub-heading { margin-bottom: 0; }
.template-list { display: grid; gap: 7px; margin-top: 11px; max-height: 310px; overflow-y: auto; padding-right: 3px; }
.template-option { display: flex; gap: 10px; align-items: flex-start; text-align: left; padding: 11px 12px; border-radius: 13px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.028); transition: all 0.18s ease; }
.template-option:hover { border-color: rgba(188, 179, 240, 0.3); }
.template-option.active { border-color: rgba(245, 206, 134, 0.4); background: rgba(245, 206, 134, 0.05); }
.template-radio { width: 16px; height: 16px; flex: none; border-radius: 50%; border: 1.5px solid var(--line-strong); margin-top: 3px; display: grid; place-items: center; }
.template-option.active .template-radio { border-color: var(--gold); }
.template-option.active .template-radio::after { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--gold); }
.template-option strong { display: block; font-size: 13px; font-weight: 500; color: #f6eedf; }
.template-option small { display: block; font-size: 11.5px; color: var(--muted); line-height: 1.6; margin-top: 2px; }
.review-template-line { margin: 10px 0 13px; font-size: 12px; color: var(--muted); }
.green-text { color: var(--green); }
.review-fields { display: grid; gap: 10px; }
.review-field { padding: 13px 14px; border-radius: 16px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); transition: border-color 0.2s ease, background 0.2s ease; }
.review-field.shared { border-color: rgba(245, 206, 134, 0.3); background: rgba(245, 206, 134, 0.04); }
.review-field-head { margin-bottom: 5px; gap: 6px; }
.review-field .input-hint { margin-bottom: 8px; }
.share-toggle { display: inline-flex; align-items: center; gap: 5px; padding: 4px 10px; border-radius: 99px; border: 1px solid var(--line); background: rgba(0, 0, 0, 0.18); font-size: 11px; color: var(--faint); cursor: pointer; user-select: none; transition: all 0.2s ease; }
.share-toggle input { position: absolute; opacity: 0; pointer-events: none; width: 1px; height: 1px; padding: 0; }
.share-toggle.on { color: #ffe2ad; border-color: rgba(245, 206, 134, 0.38); background: rgba(245, 206, 134, 0.09); }
.scale-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.scale-btn { width: 40px; height: 40px; border-radius: 13px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03); color: var(--muted); font-family: Georgia, serif; font-size: 16px; transition: all 0.18s ease; }
.scale-btn:hover { border-color: rgba(245, 206, 134, 0.4); color: var(--gold); }
.scale-btn.active { color: #2b1c0d; background: linear-gradient(135deg, #ffe7b0, #e7b96b); border-color: transparent; font-weight: 600; box-shadow: 0 5px 16px rgba(225, 167, 86, 0.25); }
.scale-hint { margin-left: 5px; }
.review-error { display: flex; align-items: flex-start; gap: 6px; margin-top: 11px; }
.review-actions { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; margin-top: 14px; }
.empty-inline { padding: 14px 15px; border-radius: 14px; border: 1px dashed rgba(188, 179, 240, 0.22); color: var(--muted); font-size: 12.5px; line-height: 1.75; background: rgba(255, 255, 255, 0.02); }
.shared-list { display: grid; gap: 10px; }
.shared-entry { padding: 11px 13px; border-radius: 14px; border: 1px solid rgba(245, 206, 134, 0.18); background: rgba(245, 206, 134, 0.035); }
.shared-label { display: block; font-size: 11.5px; color: var(--gold); letter-spacing: 0.04em; margin-bottom: 4px; }
.shared-scale { display: flex; align-items: baseline; gap: 4px; }
.shared-scale strong { font-family: Georgia, serif; font-size: 25px; color: #fff0d2; font-weight: 500; }
.shared-scale span { font-size: 12px; color: var(--faint); }
.averages { margin-top: 18px; }
.averages > p { margin: 0 0 10px; line-height: 1.7; }
.averages-list { display: grid; gap: 10px; grid-template-columns: 1fr; }
@media (min-width: 560px) { .averages-list { grid-template-columns: 1fr 1fr; } }
.average-item { padding: 11px 13px; border-radius: 14px; border: 1px solid var(--line); background: rgba(255, 255, 255, 0.025); font-size: 12.5px; color: #e9e1f6; }
.average-item strong { font-family: Georgia, serif; font-size: 17px; color: #ffedcf; font-weight: 500; }
.average-item strong small { font-size: 11px; color: var(--faint); font-family: var(--font-sans); }
.avg-track { height: 5px; border-radius: 99px; background: rgba(255, 255, 255, 0.07); margin: 8px 0 5px; overflow: hidden; }
.avg-fill { height: 100%; border-radius: 99px; background: linear-gradient(90deg, #9f8be4, #f5ce86); }
.review-locked-note { display: flex; align-items: center; justify-content: center; gap: 5px; margin: 16px 0 0; text-align: center; line-height: 1.7; }

@media (max-width: 480px) {
  .plan-hero { padding: 18px 16px; }
  .detail-section, .confirm-card, .review-card { padding: 16px; }
  .plan-controls > .btn { flex: 1 1 auto; }
}
@media (max-width: 759px) {
  /* keep the floating assistant orb clear of confirmation, pause and cancel controls */
  .round-actions, .plan-controls, .review-actions { padding-right: 66px; }
}
</style>
