<script setup lang="ts">
import DuskScape from "../components/DuskScape.vue";
import { computed, onMounted, ref } from "vue";
import { errorMessage, get } from "../api";
import { store } from "../store";
import { formatDateTimeShort } from "../utils";
import Icon from "../components/Icon.vue";

const home = ref<any>(null);
const recent = ref<any[]>([]);
const more = ref(false);
const primaryCards = computed(() => {
  const cards = home.value?.cards || [];
  const pending = cards.filter((card: any) => card.needed);
  return pending.length ? pending : cards.slice(0, 1);
});
const remaining = computed(() => (home.value?.cards.length || 0) - primaryCards.value.length);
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

function linkFor(card: any) {
  switch (card.type) {
    case "plan":
      return { name: "plan-detail", params: { id: card.plan_id } };
    case "review":
    case "review_done":
      return { name: "plan-detail", params: { id: card.plan_id }, query: { focus: "review" } };
    case "lesson":
      return { name: "lesson", params: { id: card.lesson_id } };
    case "match":
      return { name: "explore", query: { tab: "matches" } };
    case "preferences":
      return { name: "explore", query: { tab: "preferences" } };
    case "browse":
      return { name: "explore", query: { tab: "creatives" } };
    default:
      return { name: "home" };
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
      <section class="home-hero">
        <div class="hero-scene"><DuskScape viewBox="0 44 900 360" preserveAspectRatio="xMidYMin slice" /></div>
        <div class="hero-veil"></div>
        <div class="hero-copy">
          <p class="hero-date"><span class="dot"></span> {{ home.date_label }}</p>
          <h1 class="hero-title">{{ home.greeting }}，{{ store.user.display_name }}</h1>
        </div>
      </section>
      <nav class="quick" aria-label="快捷操作">
        <RouterLink class="card-soft" :to="{ name: 'records', query: { tab: 'diary', new: '1' } }"><Icon name="feather"/>写日记</RouterLink>
        <RouterLink class="card-soft" :to="{ name: 'records', query: { tab: 'badges', new: '1' } }"><Icon name="star"/>记里程碑</RouterLink>
        <RouterLink class="card-soft" :to="{ name: 'plan-new' }"><Icon name="calendar"/>新建计划</RouterLink>
      </nav>
      <div v-if="!home.partner_present" class="notice notice-gold invite-banner">
        <Icon name="heart" :size="19" />
        <div class="grow">
          <strong>这个空间目前只有你</strong>
          <p class="small mt-4">可在空间管理中生成邀请链接，邀请成员加入；也可以创建或加入其他空间。</p>
          <p class="small mt-4"><RouterLink :to="`/s/${store.spaceId}/settings`" class="link">前往空间管理</RouterLink></p>
        </div>
      </div>

      <h2 class="section-title feed-title">待办与推荐</h2>

      <div v-if="home.cards.length" class="feed-list">
        <RouterLink
          v-for="(card, index) in more ? home.cards : primaryCards"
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
              <span v-if="card.type === 'plan'" class="tag tag-lilac">{{ card.state_label }}</span>
              <span v-else-if="card.needed" class="tag tag-gold">需要你</span>
              <span v-else-if="card.type === 'review_done'" class="tag tag-green">已提交</span>
            </div>
            <h3 class="feed-card-title">{{ card.title }}</h3>
            <p v-if="card.note" class="feed-desc">{{ card.note }}</p>
            <div v-if="card.type === 'plan' && card.scheduled_at" class="feed-plan-meta">
              <span><Icon name="clock" :size="13" /> {{ formatDateTimeShort(card.scheduled_at) }}</span>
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
        <RouterLink :to="{ name: 'explore' }" class="btn btn-primary btn-sm">去探索</RouterLink>
      </div>

      <button v-if="remaining" class="link mt-12" :aria-expanded="more" @click="more = !more">{{more ? '收起其他建议' : '查看其余 ' + remaining + ' 条建议'}}</button>
      <section class="card mt-16">
        <div class="row between"><h2 class="section-title">近期动态</h2><RouterLink class="link" :to="{ name: 'records' }">全部记录 ›</RouterLink></div>
        <RouterLink class="recent" v-for="r in recent" :key="r.id" :to="{ name: 'records' }">{{r.label||r.name||r.title||'共同记录'}} <small>{{formatDateTimeShort(r.date)}}</small></RouterLink>
        <p v-if="!recent.length" class="muted">还没有近期动态</p>
      </section>
    </template>
  </div>
</template>

<style scoped>
.home-hero {
  position: relative;
  overflow: hidden;
  border-radius: 28px;
  min-height: clamp(184px, 30vw, 242px);
  margin-bottom: 24px;
  border: 1px solid rgba(255, 255, 255, 0.1);
  box-shadow: 0 22px 60px rgba(2, 3, 14, 0.44), inset 0 1px 0 rgba(255, 255, 255, 0.08);
  isolation: isolate;
}
.hero-scene {
  position: absolute;
  inset: 0;
  z-index: -2;
}
.hero-scene :deep(svg) { width: 100%; height: 100%; }
.hero-veil {
  position: absolute;
  inset: 0;
  z-index: -1;
  background:
    linear-gradient(180deg, rgba(8, 9, 26, 0.08) 0%, rgba(8, 9, 26, 0.22) 35%, rgba(8, 9, 26, 0.82) 100%),
    linear-gradient(90deg, rgba(8, 9, 26, 0.45) 0%, transparent 65%);
}
.hero-copy {
  position: relative;
  padding: 26px 26px 24px;
  min-height: clamp(184px, 30vw, 242px);
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  align-items: flex-start;
}
.hero-date {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0 0 8px;
  font-size: 11.5px;
  letter-spacing: 0.14em;
  color: #ffe2af;
  padding: 4px 11px;
  border-radius: 99px;
  border: 1px solid rgba(255, 226, 175, 0.25);
  background: rgba(15, 12, 36, 0.35);
  backdrop-filter: blur(8px);
}
.hero-title {
  margin: 0 0 5px;
  font-family: var(--font-serif);
  font-weight: 600;
  font-size: clamp(30px, 6vw, 42px);
  line-height: 1.25;
  letter-spacing: 0.06em;
  color: #fff8e8;
  text-shadow: 0 3px 26px rgba(3, 4, 18, 0.7);
}

.invite-banner { margin-bottom: 20px; }
.feed-title { margin: 2px 0 12px; }
.feed-list { display: flex; flex-direction: column; gap: 12px; }
.feed-card {
  display: flex;
  gap: 14px;
  padding: 17px 18px;
  border-radius: 22px;
  border: 1px solid var(--line);
  background: linear-gradient(155deg, rgba(43, 36, 89, 0.68), rgba(20, 19, 49, 0.8));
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
  border-color: rgba(188, 179, 240, 0.3);
  box-shadow: 0 16px 40px rgba(3, 4, 18, 0.34);
}
.feed-card.is-needed {
  border-color: rgba(245, 206, 134, 0.38);
  background: linear-gradient(155deg, rgba(74, 55, 64, 0.58), rgba(27, 23, 59, 0.86));
}
.feed-card.is-needed::before {
  content: "";
  position: absolute;
  left: 0; top: 18px; bottom: 18px;
  width: 3px;
  border-radius: 0 4px 4px 0;
  background: linear-gradient(180deg, #ffe6b1, rgba(245, 206, 134, 0.2));
  box-shadow: 0 0 18px rgba(245, 206, 134, 0.55);
}
.feed-card.is-primary {
  box-shadow: 0 16px 46px rgba(3, 4, 18, 0.36), 0 0 0 1px rgba(245, 206, 134, 0.06);
}
.feed-icon {
  width: 46px;
  height: 46px;
  flex: none;
  border-radius: 15px;
  display: grid;
  place-items: center;
  color: var(--gold);
  background: rgba(245, 206, 134, 0.09);
  border: 1px solid rgba(245, 206, 134, 0.18);
}
.feed-icon.review, .feed-icon.review_done { color: #d9ceff; background: rgba(143, 121, 224, 0.13); border-color: rgba(188, 179, 240, 0.2); }
.feed-icon.lesson { color: #b9d9ff; background: rgba(105, 154, 224, 0.11); border-color: rgba(150, 190, 240, 0.2); }
.feed-icon.match { color: #b7efd8; background: rgba(112, 198, 163, 0.1); border-color: rgba(159, 227, 194, 0.2); }
.feed-icon.preferences { color: #f0c0d4; background: rgba(240, 160, 190, 0.1); border-color: rgba(243, 163, 181, 0.2); }
.feed-main { flex: 1; min-width: 0; }
.feed-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-bottom: 5px; }
.feed-type { font-size: 11.5px; letter-spacing: 0.08em; color: var(--gold); margin-right: 2px; }
.feed-card-title {
  margin: 0 0 5px;
  font-family: var(--font-serif);
  font-size: 18px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: #fff6e5;
  line-height: 1.45;
}
.feed-desc { margin: 0 0 8px; color: #c9c2e2; font-size: 13px; line-height: 1.75; }
.feed-plan-meta { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12px; color: var(--muted); margin-bottom: 9px; }
.feed-plan-meta span { display: inline-flex; align-items: center; gap: 4px; }
.feed-action {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 12.5px; color: var(--gold); font-weight: 500; letter-spacing: 0.03em;
}
.feed-card:hover .feed-action .icon { transform: translateX(3px); }
.feed-action .icon { transition: transform 0.2s ease; }
@media (max-width: 520px) {
  .hero-copy { padding: 20px 18px; min-height: 156px; }
  .home-hero { min-height: 156px; border-radius: 24px; }
  .feed-card { padding: 15px; gap: 11px; border-radius: 20px; }
  .feed-icon { width: 40px; height: 40px; border-radius: 13px; }
  .feed-card-title { font-size: 16.5px; }
}
</style>
