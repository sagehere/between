<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { errorMessage, get, put } from "../api";
import { logout as clearSession, refreshMe, store, toast } from "../store";
import { formatDateTimeShort } from "../utils";
import Icon from "../components/Icon.vue";

const route = useRoute();
const router = useRouter();
const consents = ref<any>(null);
const aiStatus = ref<any>(null);
const history = ref<any[]>([]);
const loading = ref(true);
const error = ref("");
const busyCategory = ref("");
const initial = computed(() => (store.user?.display_name || "月").slice(0, 1));
const usableCount = computed(() => (consents.value?.categories || []).filter((c: any) => c.usable).length);

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const [c, s, h] = await Promise.all([
      get("/api/ai/consents"),
      get("/api/ai/status"),
      get("/api/preferences/history"),
    ]);
    consents.value = c;
    aiStatus.value = s;
    history.value = h.items || [];
    if (route.query.section === "ai") {
      await nextTick();
      window.setTimeout(() => document.getElementById("ai-consent")?.scrollIntoView({ behavior: "smooth", block: "start" }), 120);
    }
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

onMounted(async () => {
  await refreshMe();
  await load();
});

function consentState(cat: any): string {
  if (cat.scope === "personal") return cat.allowed ? "已生效 · 只使用你自己的数据" : "未授权";
  if (!cat.allowed && cat.partner_allowed) return "其他成员已授权，等待你决定";
  if (cat.allowed && cat.partner_allowed) return "已生效 · 所有相关成员均已授权";
  if (cat.allowed && !cat.partner_allowed) return "等待其他成员也授权";
  return "未授权";
}

async function toggleConsent(cat: any) {
  if (busyCategory.value) return;
  busyCategory.value = cat.key;
  try {
    consents.value = await put(`/api/ai/consents/${cat.key}`, { allowed: !cat.allowed });
    toast(!cat.allowed ? `已允许 AI 使用「${cat.label}」` : `已撤回「${cat.label}」授权，之后不会再发送`, "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    busyCategory.value = "";
  }
}


async function doLogout() {
  if (!window.confirm("确定退出登录吗？")) return;
  await clearSession();
  await router.replace("/welcome");
}
</script>

<template>
  <div class="page me-page">
    <div class="page-head">
      <div>
        <h1 class="page-title">我的</h1>
      </div>
    </div>

    <div v-if="loading" class="loading-line"><span class="spinner"></span> 正在整理你的设置…</div>
    <div v-else-if="error" class="empty-state">
      <div class="empty-icon"><Icon name="alert" :size="24" /></div>
      <h3>设置暂时没有加载出来</h3>
      <p>{{ error }}</p>
      <button type="button" class="btn btn-primary btn-sm" @click="load">重新加载</button>
    </div>

    <template v-else>
      <section class="profile-card card">
        <div class="profile-avatar">{{ initial }}</div>
        <div class="grow">
          <div class="row wrap">
            <h2 class="profile-name">{{ store.user.display_name }}</h2>
            <span v-if="store.user.is_admin" class="tag tag-gold"><Icon name="star" :size="11" /> 站点内容管理员</span>
          </div>
          <p class="small muted mt-4">@{{ store.user.username }} · {{ store.space?.name }}</p>
        </div>
      </section>
      <nav class="profile-links card mt-16" aria-label="常用入口">
        <RouterLink to="/privacy">我的资料与隐私</RouterLink>
        <RouterLink to="/account#spaces">我的空间</RouterLink>
        <RouterLink :to="`/s/${store.spaceId}/settings`">当前空间设置</RouterLink>
        <RouterLink :to="`/s/${store.spaceId}/guides`">我的玩法指导</RouterLink>
        <RouterLink to="/account#push">账号与消息推送</RouterLink>
      </nav>


      <!-- AI consent -->
      <details id="ai-consent" class="card mt-16" :open="route.query.section === 'ai'">
        <summary>AI 授权 <small>{{ aiStatus?.configured ? "可用 " + usableCount + " 类摘要" : "未配置" }}</small></summary>
        <div class="notice notice-lilac mb-12">
          <Icon name="shield" :size="18" />
          <div>
            <strong>默认全部未授权。</strong> 每次调用前，网站都会在这台服务器上按当前授权重新整理必要摘要，不缓存旧摘要；撤回后，后续请求不再携带对应内容。撤回无法收回已经发送给服务商的信息。
            <template v-if="!aiStatus?.configured"> 当前 AI 接口尚未配置，你仍然可以预先选择；未配置时不会向任何外部服务发送内容。</template>
            <template v-else> 当前模型：{{ aiStatus.model || "已配置" }}（兼容 OpenAI 格式的接口）。</template>
          </div>
        </div>
        <div class="consent-summary">
          本轮可用：<strong>{{ usableCount }}</strong> / {{ consents?.categories?.length || 0 }} 类摘要
          <span class="faint"> · 共同类别需要所有相关成员都授权；私人日记不进入空间摘要。仅在日记 AI 写作时发送你当次确认的文字，已发送内容无法收回。分享给其他成员不会自动授权 AI。</span>
        </div>
        <div class="consent-list">
          <article v-for="cat in consents?.categories || []" :key="cat.key" class="consent-card card" :class="{ allowed: cat.allowed, usable: cat.usable }">
            <div class="grow">
              <div class="row wrap">
                <h3>{{ cat.label }}</h3>
                <span class="tag" :class="cat.scope === 'joint' ? 'tag-lilac' : 'tag-muted'">{{ cat.scope === "joint" ? "共同类别 · 需所有相关成员授权" : "仅自己 · 只需你授权" }}</span>
                <span v-if="cat.usable" class="tag tag-green">当前可用于 AI</span>
              </div>
              <p class="consent-desc">{{ cat.description }}</p>
              <div class="consent-state-row">
                <span class="consent-state" :class="{ active: cat.usable, waiting: cat.allowed && !cat.usable }">{{ consentState(cat) }}</span>
                <span v-if="cat.scope === 'joint' && consents?.partner_present" class="small faint">
                  你的选择：{{ cat.allowed ? "允许" : "不允许" }} · 其他成员：{{ cat.partner_allowed ? "均允许" : "尚未全部允许" }}
                </span>
              </div>
            </div>
            <button
              type="button"
              class="switch"
              :class="{ on: cat.allowed }"
              role="switch"
              :aria-checked="cat.allowed"
              :aria-label="`${cat.allowed ? '撤回' : '允许'} AI 使用${cat.label}`"
              :disabled="busyCategory === cat.key"
              @click="toggleConsent(cat)"
            ><span></span></button>
          </article>
        </div>
        <p class="small faint consent-foot">
          <Icon name="info" :size="13" /> 共同兴趣只包含所有当前成员明确匹配后的主题；已分享的复盘只包含作者主动勾选分享的字段；已分享的日记只包含主动复制到共同时间线的片段。私人日记原文、未分享的评分与单项偏好永远不会进入授权摘要。
        </p>
      </details>

      <!-- preference changes -->
      <details class="card mt-12">
        <summary>偏好变化 <small>{{ history.length }} 项</small></summary>
          <RouterLink :to="{ name: 'explore', query: { tab: 'preferences' } }" class="btn btn-ghost btn-sm">去回答偏好卡</RouterLink>
        <div v-if="history.length === 0" class="card-soft history-empty">
          <Icon name="layers" :size="20" />
          <p class="small muted">你还没有回答过偏好卡。每次改变选择都会记录在这里，只有你自己能看到。</p>
        </div>
        <div v-else class="history-list">
          <article v-for="item in history" :key="item.topic_id" class="history-card card-soft">
            <div class="row between wrap">
              <h3>{{ item.title }}</h3>
              <span class="small faint">{{ item.category }}</span>
            </div>
            <div class="history-flow">
              <template v-for="(change, i) in [...item.changes].reverse()" :key="i">
                <span class="history-choice" :class="change.choice">{{ change.choice_label }}<small>{{ formatDateTimeShort(change.changed_at) }}</small></span>
                <Icon v-if="i < item.changes.length - 1" name="arrow-right" :size="14" />
              </template>
            </div>
          </article>
        </div>
      </details>

      <!-- admin & privacy -->
      <section class="mt-12">
        <RouterLink v-if="store.user.is_admin" to="/admin" class="admin-link card">
          <Icon name="layers" :size="18" /> 内容管理后台
          <Icon name="chevron-right" :size="16" />
        </RouterLink>
        <details class="card mt-12">
          <summary>隐私与数据安全</summary>
            <p class="small muted">
              日记、偏好与复盘等敏感字段使用字段级加密保存，数据库与备份中的敏感内容为密文；备份另有加密并需要单独的备份密钥。密钥与数据库分开保管，丢失密钥将无法解密已有数据。
            </p>
            <p class="small faint mt-8">
              信任范围：你们信任 VPS 管理者。网站限制了账号读取对方的私密内容，但同时掌握服务器与解密密钥的人仍可能读取原文。AI 只在你们明确授权且主动发送请求时，才会收到按当前授权整理的摘要。
            </p>
        </details>
        <button type="button" class="btn btn-rose logout-btn" @click="doLogout"><Icon name="arrow-right" :size="15" /> 退出登录</button>
      </section>
    </template>
  </div>
</template>

<style scoped>
.profile-links { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; padding: 10px; }
.profile-links a { padding: 10px 0; text-align: center; color: var(--gold); font-size: 14px; }
.profile-links a:hover { background: var(--line); border-radius: 10px; }
.profile-card { display: flex; align-items: center; gap: 15px; padding: 19px 20px; margin-bottom: 13px; }
.profile-avatar { width: 64px; height: 64px; flex: none; border-radius: 50%; display: grid; place-items: center; font-family: var(--font-serif); font-size: 28px; color: #2a1c0d; background: radial-gradient(circle at 30% 25%, #fff5d8, #efc77d 62%, #b98546); box-shadow: 0 0 28px rgba(245, 206, 134, 0.28), inset 0 1px 2px rgba(255, 255, 255, 0.6); }
.profile-name { margin: 0; font-family: var(--font-serif); font-size: 24px; font-weight: 600; color: #fff6e4; letter-spacing: 0.04em; }
.invite-card { display: flex; align-items: flex-start; gap: 13px; padding: 18px; margin-bottom: 8px; border-color: rgba(245, 206, 134, 0.28); background: linear-gradient(155deg, rgba(66, 51, 78, 0.62), rgba(23, 20, 56, 0.85)); }
.invite-card.compact { border-color: var(--line); background: linear-gradient(155deg, rgba(38, 35, 81, 0.6), rgba(20, 19, 48, 0.85)); }
.invite-card h3 { margin: 0 0 5px; font-family: var(--font-serif); font-size: 17px; font-weight: 500; color: #fff3df; }
.invite-card p { margin: 0; line-height: 1.75; }
.invite-code-row { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-top: 11px; }
.invite-code { font-family: "Courier New", monospace; letter-spacing: 0.08em; font-size: 16px; color: #ffe6b5; padding: 7px 13px; border-radius: 10px; background: rgba(8, 8, 24, 0.55); border: 1px dashed rgba(245, 206, 134, 0.4); }
.me-section { margin-top: 24px; }
.section-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 11px; }
.section-head .eyebrow { margin-bottom: 2px; }
.me-section-title { margin: 0; font-size: 20px; }
.consent-summary { padding: 9px 13px; margin-bottom: 10px; border-radius: 13px; background: rgba(255, 255, 255, 0.03); border: 1px solid var(--line); font-size: 12.5px; color: #e7dff8; line-height: 1.7; }
.consent-summary strong { color: var(--gold); font-family: Georgia, serif; font-size: 16px; font-weight: 500; }
.consent-list { display: flex; flex-direction: column; gap: 9px; }
.consent-card { display: flex; align-items: flex-start; gap: 14px; padding: 15px 16px; transition: border-color 0.2s ease, background 0.2s ease; }
.consent-card.allowed { border-color: rgba(188, 179, 240, 0.26); background: linear-gradient(155deg, rgba(49, 41, 98, 0.68), rgba(23, 21, 56, 0.84)); }
.consent-card.usable { border-color: rgba(245, 206, 134, 0.28); }
.consent-card h3 { margin: 0; font-family: var(--font-serif); font-size: 16.5px; font-weight: 500; color: #fbf2e2; }
.consent-desc { margin: 6px 0 7px; font-size: 12.5px; line-height: 1.75; color: var(--muted); }
.consent-state-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
.consent-state { font-size: 11.5px; color: var(--faint); }
.consent-state.active { color: var(--green); }
.consent-state.waiting { color: #f0cd95; }
.switch { width: 46px; height: 27px; flex: none; border-radius: 99px; background: rgba(255, 255, 255, 0.09); border: 1px solid var(--line-strong); position: relative; transition: background 0.22s ease, border-color 0.22s ease; margin-top: 2px; }
.switch span { position: absolute; top: 2px; left: 2px; width: 21px; height: 21px; border-radius: 50%; background: #a7a1c6; transition: transform 0.22s ease, background 0.22s ease; box-shadow: 0 2px 5px rgba(0, 0, 0, 0.3); }
.switch.on { background: rgba(245, 206, 134, 0.24); border-color: rgba(245, 206, 134, 0.55); }
.switch.on span { transform: translateX(19px); background: linear-gradient(135deg, #fff1cc, #f0c47a); }
.consent-foot { display: flex; align-items: flex-start; gap: 5px; margin: 12px 4px 0; line-height: 1.75; }
.consent-foot .icon { margin-top: 3px; flex: none; }
.history-empty { display: flex; align-items: center; gap: 10px; padding: 16px; color: var(--gold); }
.history-empty p { margin: 0; line-height: 1.7; }
.history-list { display: flex; flex-direction: column; gap: 8px; }
.history-card h3 { margin: 0; font-family: var(--font-serif); font-size: 16px; font-weight: 500; color: #f8efdf; }
.history-flow { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.history-flow > .icon { color: var(--faint); }
.history-choice { display: inline-flex; flex-direction: column; gap: 1px; padding: 4px 10px; border-radius: 10px; font-size: 12px; color: #e7dff8; background: rgba(255, 255, 255, 0.05); border: 1px solid var(--line); line-height: 1.5; }
.history-choice small { font-size: 9.5px; color: var(--faint); }
.history-choice.interested { color: #ffe1a6; border-color: rgba(245, 206, 134, 0.28); }
.history-choice.curious { color: #d7ccff; border-color: rgba(188, 179, 240, 0.25); }
.history-choice.refuse { color: #f2c2cd; border-color: rgba(243, 163, 181, 0.22); }
.admin-link { display: flex; align-items: center; gap: 13px; padding: 16px 17px; margin-bottom: 10px; transition: border-color 0.2s ease, transform 0.2s ease; }
.admin-link:hover { border-color: rgba(245, 206, 134, 0.35); transform: translateY(-1px); }
.admin-link h3, .privacy-card h3 { margin: 0 0 4px; font-family: var(--font-serif); font-size: 17px; font-weight: 500; color: #fff3df; }
.admin-link p, .privacy-card p { margin: 0; line-height: 1.75; }
.admin-link > .icon { color: var(--gold); flex: none; }
.icon-box.gold { color: var(--gold); }
.privacy-card { display: flex; align-items: flex-start; gap: 13px; padding: 16px 17px; }
.logout-btn { margin-top: 16px; }
@media (max-width: 759px) {
  /* reserve the bottom-right corner for the global assistant orb */
  .consent-card { padding-right: 78px; }
}
</style>
