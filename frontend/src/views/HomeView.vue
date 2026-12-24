<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { errorMessage, get } from "../api";
import { store } from "../store";
import { formatDateTimeShort } from "../utils";
const recent=ref<any[]>([])
const more=ref(false)
import Icon from "../components/Icon.vue";

const home = ref<any>(null);
const loading = ref(true);
const error = ref("");

async function load() {
  loading.value = true;
  error.value = "";
  try {
    home.value = await get("/api/home");
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

onMounted(()=>{
 load();
 get("/api/timeline?recent=true").then(r=>recent.value=r.items.slice(0,3)).catch(()=>recent.value=[])
});

function linkFor(card: any): string {
  switch (card.type) {
    case "plan":
      return `/plans/${card.plan_id}`;
    case "review":
    case "review_done":
      return `/plans/${card.plan_id}?focus=review`;
    case "lesson":
      return `/lessons/${card.lesson_id}`;
    case "match":
      return "/explore?tab=matches";
    case "preferences":
      return "/explore?tab=preferences";
    case "browse":
      return "/explore?tab=creatives";
    default:
      return "/";
  }
}

function iconFor(card: any): string {
  switch (card.type) {
    case "plan":
      return card.state === "ready" || card.state === "in_progress" ? "sparkle" : "calendar";
    case "review":
    case "review_done":
      return "pen";
    case "lesson":
      return "book";
    case "match":
      return card.level === "creative" ? "heart" : "compass";
    case "preferences":
      return "layers";
    default:
      return "compass";
  }
}

function typeLabel(card: any): string {
  switch (card.type) {
    case "plan":
      return "探索计划";
    case "review":
      return "个人复盘 · 待完成";
    case "review_done":
      return "个人复盘";
    case "lesson":
      return "入门课程";
    case "match":
      return card.level === "creative" ? "共同兴趣 · 可探索创意" : "共同兴趣 · 先一起了解";
    case "preferences":
      return "偏好卡";
    default:
      return "创意库";
  }
}

function keyFor(card: any, index: number | string): string {
  return `${card.type}-${card.plan_id || card.lesson_id || card.topic_id || index}-${index}`;
}

function delayFor(index: number | string): string {
  return `${Number(index) * 45}ms`;
}

</script>

<template>
  <div class="page home-page">
    <div v-if="loading" class="loading-line"><span class="spinner"></span> 正在准备属于你的首页…</div>

    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>首页暂时没有加载出来</h3>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary btn-sm" @click="load">重新加载</button>
    </div>

    <template v-else-if="home">
      <div class="welcome-line"><small>{{home.date_label}}</small><h1 class="hero-title">{{home.greeting}}，{{store.user.display_name}}</h1></div>
      <nav class="quick" aria-label="快捷操作">
        <RouterLink to="/records?tab=diary&new=1"><Icon name="feather"/>写日记</RouterLink>
        <RouterLink to="/records?tab=badges&new=1"><Icon name="star"/>记里程碑</RouterLink>
        <RouterLink to="/plans/new"><Icon name="calendar"/>新建计划</RouterLink>
      </nav>
      <p class="small muted mb-14">课程 {{home.stats.lessons_completed}} / {{home.stats.lessons_total}}　共同兴趣 {{home.stats.matches_count||0}}</p>
      <div v-if="!home.partner_present" class="notice notice-gold invite-banner">
        <Icon name="heart" :size="19" />
        <div class="grow">
          <strong>这个空间目前只有你</strong>
          <p class="small mt-4">可在空间管理中生成邀请链接，邀请成员加入；也可以创建或加入其他空间。</p>
          <p class="small mt-4"><RouterLink :to="`/s/${store.spaceId}/settings`" class="link">前往空间管理</RouterLink></p>
        </div>
      </div>

      <div class="feed-head">
        <div>
          <p class="eyebrow">此刻的建议</p>
          <h2 class="section-title feed-title">待办与推荐</h2>
        </div>
        <span class="feed-order-note">按计划、你的进度与共同兴趣排序</span>
      </div>

      <div v-if="home.cards.length" class="feed-list">
        <RouterLink
          v-for="(card, index) in (more?home.cards:home.cards.slice(0,1))"
          :key="keyFor(card, index)"
          :to="linkFor(card)"
          class="feed-card"
          :class="[`feed-${card.type}`, { 'is-needed': card.needed, 'is-primary': index === 0 }]"
          :style="{ animationDelay: delayFor(index) }"
        >
          <div class="feed-icon" :class="card.type"><Icon :name="iconFor(card)" :size="22" /></div>
          <div class="feed-main">
            <div class="feed-meta">
              <span class="feed-type">{{ typeLabel(card) }}</span>
              <span v-if="card.needed" class="tag tag-gold">需要你</span>
              <span v-if="card.type === 'plan' && card.reason" class="tag" :class="card.reason === '即将开始' ? 'tag-rose' : 'tag-muted'">{{ card.reason }}</span>
              <span v-if="card.type === 'plan'" class="tag tag-lilac">{{ card.state_label }}</span>
              <span v-if="card.type === 'review_done'" class="tag tag-green">已提交</span>
            </div>
            <h3 class="feed-card-title">{{ card.title }}</h3>
            <p v-if="card.type === 'plan'" class="feed-desc">
              {{ card.note }}
            </p>
            <p v-else-if="card.note" class="feed-desc">{{ card.note }}</p>

            <div v-if="card.type === 'plan'" class="feed-plan-meta">
              <span v-if="card.scheduled_at"><Icon name="clock" :size="13" /> {{ formatDateTimeShort(card.scheduled_at) }}</span>
              <span v-if="card.my_role_label">你的角色：{{ card.my_role_label }}</span>
              <span>第 {{ card.version }} 版</span>
            </div>
            <div v-if="card.type === 'match' && card.discussion" class="feed-quote">
              <Icon name="message" :size="14" /> <span>「{{ card.discussion }}」</span>
            </div>
            <div v-if="card.type === 'match' && card.creative_titles?.length" class="feed-tags">
              <span v-for="t in card.creative_titles" :key="t" class="tag tag-lilac">{{ t }}</span>
            </div>

            <div class="feed-action">
              <span>{{ card.action_label }}</span>
              <Icon name="arrow-right" :size="16" />
            </div>
          </div>
        </RouterLink>
      </div>

      <div v-else class="empty-state">
        <div class="empty-icon"><Icon name="moon" :size="26" /></div>
        <h3>今晚很安静</h3>
        <p>可以先从一节入门课开始，或者去探索页自由看看创意库。</p>
        <RouterLink to="/explore" class="btn btn-primary btn-sm">去探索</RouterLink>
      </div>

      <button v-if="home.cards.length>1" class="link mt-12" @click="more=!more">{{more?'收起':'查看其余 '+(home.cards.length-1)+' 条建议'}}</button>
      <section class="card mt-16">
        <div class="row between"><h2>近期动态</h2><RouterLink class="link" to="/records">全部记录 ›</RouterLink></div>
        <RouterLink class="recent" v-for="r in recent" :key="r.id" to="/records">{{r.label||r.name||r.title||'共同记录'}} <small>{{formatDateTimeShort(r.date)}}</small></RouterLink>
        <p v-if="!recent.length" class="muted">还没有近期动态</p>
      </section>
      <p v-if="!home.ai_configured" class="home-ai-hint">
        <Icon name="info" :size="14" /> AI 接口暂未配置，以上建议由网站独立根据规则生成，仍可手动创建日记、里程碑和计划。
      </p>
      <p class="privacy-footnote">
        私人日记默认只属于你 · 偏好逐项保密 · 复盘逐项决定是否分享<br />
        看到创意不代表同意实践，任何一方都可以随时暂停或取消。
      </p>
    </template>
  </div>
</template>

<style scoped>
.invite-banner { margin-bottom: 20px; }
.invite-code-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 8px; }
.invite-code {
  font-family: "Courier New", monospace;
  letter-spacing: 0.08em;
  color: var(--gold);
  padding: 4px 10px;
  border-radius: 8px;
  background: var(--card);
  border: 1px dashed rgba(113, 76, 177, 0.35);
}

.feed-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; margin-top: 4px; }
.feed-head .eyebrow { margin-bottom: 0; }
.feed-title { margin: 2px 0 0; }
.feed-order-note { font-size: 11.5px; color: var(--faint); text-align: right; padding-bottom: 4px; }
.feed-list { display: flex; flex-direction: column; gap: 12px; }
.feed-card {
  display: flex;
  gap: 14px;
  padding: 17px 18px;
  border-radius: 22px;
  border: 1px solid var(--line);
  background: var(--card);
  box-shadow: 0 10px 30px rgba(3, 4, 18, 0.22);
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
  transition: transform 0.22s ease, border-color 0.22s ease, box-shadow 0.22s ease, background 0.22s ease;
  animation: feed-in 0.55s ease both;
  position: relative;
  overflow: hidden;
}
@keyframes feed-in {
  from { opacity: 0; transform: translateY(12px); }
  to { opacity: 1; transform: translateY(0); }
}
.feed-card:hover {
  transform: translateY(-2px);
  border-color: rgba(135, 102, 195, 0.3);
  box-shadow: 0 16px 40px rgba(3, 4, 18, 0.34);
}
.feed-card.is-needed {
  border-color: rgba(113, 76, 177, 0.38);
  background: var(--card);
}
.feed-card.is-needed::before {
  content: "";
  position: absolute;
  left: 0; top: 18px; bottom: 18px;
  width: 3px;
  border-radius: 0 4px 4px 0;
  background: linear-gradient(180deg, #ffe6b1, rgba(113, 76, 177, 0.2));
  box-shadow: 0 0 18px rgba(113, 76, 177, 0.55);
}
.feed-card.is-primary {
  box-shadow: 0 16px 46px rgba(3, 4, 18, 0.36), 0 0 0 1px rgba(113, 76, 177, 0.06);
}
.feed-icon {
  width: 46px;
  height: 46px;
  flex: none;
  border-radius: 15px;
  display: grid;
  place-items: center;
  color: var(--gold);
  background: rgba(113, 76, 177, 0.09);
  border: 1px solid rgba(113, 76, 177, 0.18);
}
.feed-icon.review, .feed-icon.review_done { color: var(--gold); background: rgba(143, 121, 224, 0.13); border-color: rgba(135, 102, 195, 0.2); }
.feed-icon.lesson { color: var(--gold); background: rgba(105, 154, 224, 0.11); border-color: rgba(150, 190, 240, 0.2); }
.feed-icon.match { color: var(--green); background: rgba(112, 198, 163, 0.1); border-color: rgba(159, 227, 194, 0.2); }
.feed-icon.preferences { color: var(--danger); background: rgba(240, 160, 190, 0.1); border-color: rgba(243, 163, 181, 0.2); }
.feed-main { flex: 1; min-width: 0; }
.feed-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-bottom: 5px; }
.feed-type { font-size: 11.5px; letter-spacing: 0.08em; color: var(--gold); margin-right: 2px; }
.feed-card-title {
  margin: 0 0 5px;
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--gold);
  line-height: 1.45;
}
.feed-desc { margin: 0 0 8px; color: var(--ink); font-size: 13px; line-height: 1.75; }
.feed-plan-meta { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12px; color: var(--muted); margin-bottom: 9px; }
.feed-plan-meta span { display: inline-flex; align-items: center; gap: 4px; }
.feed-quote {
  display: flex; align-items: flex-start; gap: 7px;
  padding: 9px 12px; margin-bottom: 9px;
  border-radius: 12px; background: rgba(255, 255, 255, 0.035);
  color: var(--ink); font-size: 12.5px; line-height: 1.7; font-family: var(--font-serif);
}
.feed-quote .icon { margin-top: 4px; color: var(--lilac); }
.feed-tags { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 9px; }
.feed-action {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 12.5px; color: var(--gold); font-weight: 500; letter-spacing: 0.03em;
}
.feed-card:hover .feed-action .icon { transform: translateX(3px); }
.feed-action .icon { transition: transform 0.2s ease; }
.home-ai-hint {
  display: flex; align-items: center; justify-content: center; gap: 6px;
  margin: 20px 0 0; text-align: center; font-size: 11.5px; color: var(--faint); line-height: 1.6;
}
@media (max-width: 520px) {
  .feed-head { flex-direction: column; align-items: flex-start; }
  .feed-order-note { text-align: left; padding-bottom: 0; }
  .feed-card { padding: 15px; gap: 11px; border-radius: 20px; }
  .feed-icon { width: 40px; height: 40px; border-radius: 13px; }
  .feed-card-title { font-size: 16.5px; }
}
</style>
