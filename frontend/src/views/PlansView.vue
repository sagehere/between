<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { errorMessage, get } from "../api";
import { store } from "../store";
import { formatDateTimeShort } from "../utils";
import Icon from "../components/Icon.vue";

const data = ref<any>(null);
const loading = ref(true);
const error = ref("");

async function load() {
  loading.value = true;
  error.value = "";
  try {
    data.value = await get("/api/plans");
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

onMounted(load);

function archived(plan: any) {
  return plan.state === "cancelled" || (plan.state === "ended" && plan.my_review_submitted);
}

const activePlans = computed<any[]>(() =>
  (data.value?.items || []).filter((p: any) => !archived(p)),
);
const historyPlans = computed<any[]>(() =>
  (data.value?.items || []).filter((p: any) => archived(p)),
);
const canCreate = computed(() => (data.value?.member_count || 0) >= 2);

function hintFor(plan: any): string {
  switch (plan.state) {
    case "negotiating":
      return plan.my_confirmations.agree ? "你已确认 · 等待其他参与者" : "需要你确认分工与内容";
    case "agreed":
      return plan.my_confirmations.ready ? "你已再次确认 · 等待其他参与者" : "需要你进行开始前确认";
    case "ready":
      return plan.state_label || "所有参与者当前愿意开始";
    case "in_progress":
      return "正在探索中";
    case "paused":
      return "已暂停 · 可随时恢复";
    case "ended":
      return plan.my_review_submitted ? "已结束 · 你的复盘已提交" : "已结束 · 待填写你的复盘";
    case "cancelled":
      return "已取消";
    default:
      return "";
  }
}

function toneFor(plan: any): string {
  if (plan.state === "ready" || plan.state === "in_progress") return "tone-gold";
  if (plan.state === "negotiating" || plan.state === "agreed") return "tone-lilac";
  if (plan.state === "paused") return "tone-muted";
  if (plan.state === "ended") return "tone-green";
  return "tone-muted";
}

function needsMe(plan: any): boolean {
  if (plan.state === "negotiating") return !plan.my_confirmations.agree;
  if (plan.state === "agreed") return !plan.my_confirmations.ready;
  if (plan.state === "ended") return !plan.my_review_submitted;
  return false;
}
</script>

<template>
  <div class="page plans-page">
    <div class="page-head">
      <div>
        <h1 class="page-title">探索计划</h1>
      </div>
      <RouterLink v-if="canCreate" :to="{ name: 'plan-new' }" class="btn btn-primary">
        <Icon name="plus" :size="17" /> 新建计划
      </RouterLink>
    </div>

    <div v-if="loading" class="loading-line"><span class="spinner"></span> 正在整理你们的计划…</div>
    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>计划暂时没有加载出来</h3>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary btn-sm" @click="load">重新加载</button>
    </div>

    <template v-else-if="data">
      <div v-if="!canCreate" class="notice notice-gold mb-16">
        <Icon name="heart" :size="18" />
        <div><strong>还差成员加入</strong> · 至少两名成员才能创建和确认计划。<RouterLink :to="`/s/${store.spaceId}/settings`" class="link">空间管理</RouterLink></div>
      </div>

      <template v-if="data.items.length === 0">
        <div class="empty-state plan-empty">
          <div class="empty-icon"><Icon name="calendar" :size="26" /></div>
          <h3>还没有写下第一份计划</h3>
          <p>可以先在探索页找到共同兴趣，也可以直接新建一份计划。选择参与者，商量分工、活动、边界；所有参与者确认同一版后才会显示「计划已商定」。</p>
          <RouterLink v-if="canCreate" :to="{ name: 'plan-new' }" class="btn btn-primary btn-sm"><Icon name="plus" :size="16" /> 新建第一份计划</RouterLink>
        </div>
      </template>

      <template v-else>
        <section v-if="activePlans.length">
          <h2 class="section-title">进行中与待复盘 <small>{{ activePlans.length }} 份</small></h2>
          <div class="plan-list">
            <RouterLink v-for="plan in activePlans" :key="plan.id" :to="{ name: 'plan-detail', params: { id: plan.id } }" class="plan-card card" :class="[toneFor(plan), { 'needs-me': needsMe(plan) }]">
              <div class="plan-card-head">
                <div class="chip-row">
                  <span class="tag" :class="toneFor(plan) === 'tone-gold' ? 'tag-gold' : toneFor(plan) === 'tone-lilac' ? 'tag-lilac' : 'tag-muted'">{{ plan.state_label }}</span>
                  <span class="tag tag-muted">第 {{ plan.version }} 版</span>
                  <span v-if="needsMe(plan)" class="tag tag-gold">需要你</span>
                </div>
                <span class="plan-date"><Icon name="clock" :size="13" /> {{ formatDateTimeShort(plan.scheduled_at) || "未定时间" }}</span>
              </div>
              <h3 class="plan-title">{{ plan.title }}</h3>
              <p v-if="plan.description" class="plan-desc">{{ plan.description }}</p>
              <div class="plan-roles">
                <span v-for="p in plan.participants.slice(0,3)" :key="p.id" class="role-pill" :class="{ me: p.id === store.user.id }">
                  <span class="role-avatar">{{ p.display_name.slice(0, 1) }}</span>
                  {{ p.display_name }} · {{ p.role_label }}
                </span>
                <span v-if="plan.participants.length > 3" class="small muted">共 {{ plan.participants.length }} 人</span>
              </div>
              <div class="plan-foot">
                <span class="plan-hint" :class="{ active: needsMe(plan) }">{{ hintFor(plan) }}</span>
                <span class="plan-arrow"><Icon name="arrow-right" :size="17" /></span>
              </div>
            </RouterLink>
          </div>
        </section>

        <details v-if="historyPlans.length" class="card mt-16">
          <summary>历史计划与复盘 <small>{{ historyPlans.length }} 份</small></summary>
          <div class="plan-list">
            <RouterLink v-for="plan in historyPlans" :key="plan.id" :to="{ name: 'plan-detail', params: { id: plan.id } }" class="plan-card card history">
              <div class="plan-card-head">
                <div class="chip-row">
                  <span class="tag" :class="plan.state === 'ended' ? 'tag-green' : 'tag-muted'">{{ plan.state_label }}</span>
                  <span class="tag tag-muted">第 {{ plan.version }} 版</span>
                  <span v-if="needsMe(plan)" class="tag tag-gold">需要你</span>
                </div>
                <span class="plan-date">{{ formatDateTimeShort(plan.ended_at || plan.cancelled_at) }}</span>
              </div>
              <h3 class="plan-title">{{ plan.title }}</h3>
              <div class="plan-foot">
                <span class="plan-hint" :class="{ active: needsMe(plan) }">{{ hintFor(plan) }}</span>
                <span class="plan-arrow"><Icon name="arrow-right" :size="17" /></span>
              </div>
            </RouterLink>
          </div>
        </details>
      </template>

      <div class="glass-banner mt-20">
        <Icon name="shield" :size="18" />
        <div>确认只能由本人做出：任何一方都不能替对方确认。开始前双方要分别再次确认此刻仍愿意参与；任何时候都可以暂停或取消，无需说明理由。</div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.plan-list { display: grid; gap: 12px; }
.plan-card {
  display: block;
  padding: 18px 19px;
  transition: transform 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
  overflow: hidden;
}
.plan-card:hover { transform: translateY(-2px); border-color: rgba(188, 179, 240, 0.32); box-shadow: 0 16px 40px rgba(2, 3, 14, 0.34); }
.plan-card.tone-gold { border-color: rgba(245, 206, 134, 0.28); background: linear-gradient(155deg, rgba(61, 49, 80, 0.62), rgba(23, 21, 55, 0.86)); }
.plan-card.needs-me { border-color: rgba(245, 206, 134, 0.42); box-shadow: 0 12px 34px rgba(2, 3, 14, 0.3), 0 0 34px rgba(245, 206, 134, 0.06); }
.plan-card.needs-me::before { content: ""; position: absolute; left: 0; top: 18px; bottom: 18px; width: 3px; background: linear-gradient(180deg, #ffe4ac, rgba(245, 206, 134, 0.1)); border-radius: 0 4px 4px 0; box-shadow: 0 0 16px rgba(245, 206, 134, 0.5); }
.plan-card.history { background: linear-gradient(155deg, rgba(33, 31, 68, 0.55), rgba(17, 17, 42, 0.78)); }
.plan-card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.plan-date { font-size: 11.5px; color: var(--faint); display: inline-flex; align-items: center; gap: 4px; }
.plan-title { margin: 0 0 5px; font-family: var(--font-serif); font-size: clamp(19px, 3.6vw, 23px); font-weight: 600; letter-spacing: 0.02em; line-height: 1.45; color: #fff5e4; }
.plan-desc { margin: 0 0 10px; color: var(--muted); font-size: 12.5px; line-height: 1.7; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.plan-roles { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 10px; }
.role-pill {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 4px 10px 4px 4px; border-radius: 99px;
  border: 1px solid var(--line); background: rgba(255, 255, 255, 0.03);
  font-size: 11.5px; color: #d9d2ee;
}
.role-avatar {
  width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center;
  font-family: var(--font-serif); font-size: 11px; color: #2a1c0d;
  background: radial-gradient(circle at 30% 25%, #fff3cf, #e9bf7f 70%, #b88446);
}
.role-pill.me { border-color: rgba(245, 206, 134, 0.3); color: var(--gold); }
.plan-foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 12px; }
.plan-hint { font-size: 12px; color: var(--muted); }
.plan-hint.active { color: var(--gold); font-weight: 500; }
.plan-arrow { color: var(--gold); display: inline-flex; transition: transform 0.2s ease; }
.plan-card:hover .plan-arrow { transform: translateX(3px); }
.plan-empty { padding-top: 46px; padding-bottom: 46px; }
</style>
