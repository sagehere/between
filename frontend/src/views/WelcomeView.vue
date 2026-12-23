<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { errorMessage, post } from "../api";
import { refreshAuthStatus, setSession, store, toast } from "../store";
import DuskScape from "../components/DuskScape.vue";
import Icon from "../components/Icon.vue";

const router = useRouter();
const route = useRoute();
const mode = ref<"login" | "setup" | "join">("login");
const submitting = ref(false);
const error = ref("");
const showPassword = ref(false);
const initialized = computed(() => !!store.authStatus?.initialized);
const spaceFull = computed(() => !!store.authStatus?.space_full);
const form = reactive({
  username: "",
  password: "",
  display_name: "",
  invite_code: "",
  setup_token: "",
  space_name: "",
});

onMounted(async () => {
  if (!store.authStatus) await refreshAuthStatus();
  mode.value = initialized.value ? "login" : "setup";
});

watch(
  () => store.authStatus,
  (status) => {
    if (!status) return;
    if (!status.initialized) mode.value = "setup";
    else if (mode.value === "setup") mode.value = "login";
  },
);

function switchMode(next: "login" | "setup" | "join") {
  mode.value = next;
  error.value = "";
  form.password = "";
}

async function submit() {
  if (submitting.value) return;
  error.value = "";
  if (!form.username.trim() || !form.password) {
    error.value = "请填写用户名和密码";
    return;
  }
  if (mode.value !== "login" && !form.display_name.trim()) {
    error.value = "请填写一个昵称";
    return;
  }
  if (mode.value === "join" && !form.invite_code.trim()) {
    error.value = "请填写伴侣给你的邀请码";
    return;
  }
  submitting.value = true;
  try {
    let data: any;
    if (mode.value === "login") {
      data = await post("/api/auth/login", { username: form.username.trim(), password: form.password });
    } else if (mode.value === "setup") {
      data = await post("/api/auth/setup", {
        setup_token: form.setup_token.trim(),
        username: form.username.trim(),
        password: form.password,
        display_name: form.display_name.trim(),
        space_name: form.space_name.trim() || undefined,
      });
    } else {
      data = await post("/api/auth/join", {
        username: form.username.trim(),
        password: form.password,
        display_name: form.display_name.trim(),
        invite_code: form.invite_code.trim(),
      });
    }
    setSession(data);
    await refreshAuthStatus();
    if (mode.value === "setup") {
      toast("小空间已创建，请把邀请码交给你的伴侣加入。", "success", 5000);
    } else if (mode.value === "join") {
      toast("欢迎回家。", "success");
    }
    const redirect = typeof route.query.redirect === "string" && route.query.redirect.startsWith("/") ? route.query.redirect : "/";
    await router.replace(redirect);
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div class="welcome-page">
    <div class="welcome-scene" aria-hidden="true">
      <DuskScape />
    </div>
    <div class="welcome-shade"></div>

    <div class="welcome-inner">
      <section class="welcome-hero">
        <p class="eyebrow"><span class="dot"></span> 只属于两个人的私密空间</p>
        <h1 class="welcome-logo">
          之间
          <span class="logo-en">Between</span>
        </h1>
        <p class="welcome-tagline">暮色山湖，安静地靠近。</p>
        <p class="welcome-desc">
          从入门知识开始，慢慢发现共同兴趣；一起商量、一起确认，也一起回望走过的每一步。
        </p>
        <ul class="welcome-points">
          <li><span class="point-orb"><Icon name="book" :size="17" /></span><span><strong>一起学习</strong>：循序渐进的入门课程与讨论话题。</span></li>
          <li><span class="point-orb"><Icon name="heart" :size="17" /></span><span><strong>分级匹配</strong>：只有双方都愿意的主题才会出现在共同空间。</span></li>
          <li><span class="point-orb"><Icon name="shield" :size="17" /></span><span><strong>双重确认</strong>：每次计划单独选角色，随时可以暂停或取消。</span></li>
        </ul>
      </section>

      <section class="auth-card">
        <div class="auth-glow"></div>
        <template v-if="!initialized">
          <p class="eyebrow">首次设置</p>
          <h2 class="auth-title">为你们的小空间开一扇门</h2>
          <p class="auth-lead">先创建第一个账号。完成后会得到一枚邀请码，交给你的伴侣加入，空间便只属于你们两个人。</p>
        </template>
        <template v-else>
          <p class="eyebrow">欢迎回来</p>
          <h2 class="auth-title">{{ mode === "login" ? "回到属于你们的夜色里" : "用邀请码加入小空间" }}</h2>
          <p class="auth-lead">
            {{ mode === "login" ? "两个账号相互独立，你的日记、偏好和未分享的复盘始终只属于你自己。" : "输入伴侣给你的邀请码。加入后，这个空间就不能再接受第三个人了。" }}
          </p>
          <div class="auth-tabs" role="tablist">
            <button type="button" role="tab" :aria-selected="mode === 'login'" :class="{ active: mode === 'login' }" @click="switchMode('login')">登录</button>
            <button
              v-if="!spaceFull"
              type="button"
              role="tab"
              :aria-selected="mode === 'join'"
              :class="{ active: mode === 'join' }"
              @click="switchMode('join')"
            >使用邀请码加入</button>
            <span v-else class="tabs-note"><Icon name="lock" :size="12" /> 空间已满，仅两位成员</span>
          </div>
        </template>

        <form class="auth-form" @submit.prevent="submit">
          <template v-if="mode !== 'login'">
            <label class="field">
              <span class="label">你的昵称</span>
              <input v-model="form.display_name" type="text" maxlength="24" placeholder="例如：小月" autocomplete="nickname" />
            </label>
          </template>
          <label class="field">
            <span class="label">用户名</span>
            <input v-model="form.username" type="text" maxlength="32" placeholder="字母、数字或中文，2–32 位" autocomplete="username" autocapitalize="none" />
          </label>
          <label class="field">
            <span class="label">密码</span>
            <span class="password-wrap">
              <input
                v-model="form.password"
                :type="showPassword ? 'text' : 'password'"
                maxlength="200"
                :placeholder="mode === 'login' ? '输入你的密码' : '至少 10 位，包含字母和数字'"
                :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
              />
              <button type="button" class="eye-btn" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">
                <Icon :name="showPassword ? 'eye-off' : 'eye'" :size="18" />
              </button>
            </span>
          </label>
          <template v-if="mode === 'join'">
            <label class="field">
              <span class="label">邀请码</span>
              <input v-model="form.invite_code" type="text" placeholder="MOON-XXXX-XXXX" autocomplete="off" autocapitalize="characters" />
            </label>
          </template>
          <template v-if="mode === 'setup'">
            <label v-if="store.authStatus?.requires_setup_token" class="field">
              <span class="label">初始化口令</span>
              <input v-model="form.setup_token" type="password" placeholder="部署时生成的 APP_SETUP_TOKEN" required autocomplete="off" />
            </label>
            <label class="field">
              <span class="label">小空间的名字 <small>可选</small></span>
              <input v-model="form.space_name" type="text" maxlength="40" placeholder="例如：我们的山湖" />
            </label>
            <p class="input-hint">首位创建者可以管理内容库；这不影响你们在关系里的平等，任何一方都不能替对方确认或同意。</p>
          </template>

          <div v-if="error" class="error-text auth-error" role="alert"><Icon name="alert" :size="15" /> {{ error }}</div>

          <button type="submit" class="btn btn-primary btn-lg btn-block" :disabled="submitting">
            <span v-if="submitting" class="spinner"></span>
            {{ submitting ? "请稍候…" : mode === "login" ? "进入之间" : mode === "setup" ? "创建我们的私密空间" : "加入小空间" }}
          </button>
        </form>

        <p class="auth-foot">
          <Icon name="shield" :size="13" /> 敏感内容加密保存 · 登录失败次数受限 · 两个账号彼此独立
        </p>
      </section>
    </div>

    <footer class="welcome-foot">
      <span>之间 · Between</span>
      <span class="foot-dot">·</span>
      <span>成人 · 自愿 · 私密</span>
      <span class="foot-dot">·</span>
      <span>任何时候都可以说不</span>
    </footer>
  </div>
</template>

<style scoped>
.welcome-page {
  position: relative;
  min-height: 100dvh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  isolation: isolate;
}
.welcome-scene {
  position: absolute;
  inset: 0;
  z-index: -3;
  opacity: 0.96;
}
.welcome-scene :deep(svg) {
  width: 100%;
  height: 100%;
}
.welcome-shade {
  position: absolute;
  inset: 0;
  z-index: -2;
  background:
    linear-gradient(180deg, rgba(8, 9, 24, 0.12) 0%, rgba(8, 9, 24, 0.36) 28%, rgba(9, 10, 26, 0.86) 64%, #0a0b20 100%);
}
.welcome-shade::after {
  content: "";
  position: absolute;
  inset: 0;
  background: radial-gradient(ellipse at 50% 40%, transparent 20%, rgba(5, 6, 20, 0.45) 100%);
}
.welcome-inner {
  position: relative;
  flex: 1;
  width: 100%;
  max-width: 1120px;
  margin: 0 auto;
  padding: clamp(60px, 11vh, 120px) 24px 34px;
  display: grid;
  gap: 34px;
  align-items: center;
}
.welcome-hero {
  max-width: 560px;
  text-shadow: 0 2px 26px rgba(5, 6, 22, 0.75);
  animation: welcome-in 0.8s ease both;
}
@keyframes welcome-in {
  from { opacity: 0; transform: translateY(14px); }
  to { opacity: 1; transform: translateY(0); }
}
.welcome-logo {
  margin: 0 0 8px;
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 16px;
  font-family: var(--font-serif);
  font-weight: 600;
  font-size: clamp(52px, 11vw, 88px);
  line-height: 1.1;
  letter-spacing: 0.16em;
  color: #fff3d6;
  text-shadow: 0 0 44px rgba(245, 206, 134, 0.28), 0 4px 30px rgba(3, 4, 18, 0.65);
}
.logo-en {
  font-family: Georgia, "Times New Roman", serif;
  font-style: italic;
  font-weight: 400;
  font-size: clamp(18px, 3.4vw, 27px);
  letter-spacing: 0.08em;
  color: var(--gold);
  opacity: 0.88;
  text-shadow: none;
}
.welcome-tagline {
  margin: 0 0 14px;
  font-family: var(--font-serif);
  font-size: clamp(19px, 3vw, 25px);
  letter-spacing: 0.1em;
  color: #ffe9c0;
}
.welcome-desc {
  margin: 0 0 24px;
  max-width: 38ch;
  font-size: 14.5px;
  line-height: 1.9;
  color: #d2cbe8;
}
.welcome-points {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 12px;
  max-width: 470px;
}
.welcome-points li {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  font-size: 13.5px;
  color: #c7c0e0;
  line-height: 1.65;
}
.welcome-points strong { color: #fff3dc; font-weight: 500; }
.point-orb {
  width: 34px;
  height: 34px;
  flex: none;
  border-radius: 50%;
  display: grid;
  place-items: center;
  color: var(--gold);
  background: rgba(245, 206, 134, 0.09);
  border: 1px solid rgba(245, 206, 134, 0.2);
  backdrop-filter: blur(8px);
}

.auth-card {
  position: relative;
  width: 100%;
  max-width: 440px;
  justify-self: center;
  padding: 28px 26px 22px;
  border-radius: 28px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  background: linear-gradient(165deg, rgba(42, 35, 88, 0.82), rgba(17, 16, 43, 0.9));
  box-shadow: 0 30px 80px rgba(2, 3, 14, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.08);
  backdrop-filter: blur(24px) saturate(1.15);
  -webkit-backdrop-filter: blur(24px) saturate(1.15);
  animation: welcome-in 0.9s 0.12s ease both;
}
.auth-glow {
  position: absolute;
  top: -1px;
  left: 12%;
  right: 12%;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(255, 225, 165, 0.7), transparent);
}
.auth-card .eyebrow { margin-bottom: 8px; }
.auth-title {
  margin: 0 0 8px;
  font-family: var(--font-serif);
  font-size: 23px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #fff6e4;
  line-height: 1.4;
}
.auth-lead {
  margin: 0 0 16px;
  font-size: 12.8px;
  color: var(--muted);
  line-height: 1.8;
}
.auth-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  margin-bottom: 16px;
  border-radius: 99px;
  border: 1px solid var(--line);
  background: rgba(7, 8, 24, 0.45);
}
.auth-tabs button {
  flex: 1;
  padding: 7px 10px;
  border-radius: 99px;
  color: var(--muted);
  font-size: 12.5px;
  transition: all 0.2s ease;
}
.auth-tabs button.active {
  color: #2b1c0c;
  background: linear-gradient(135deg, #ffe7b0, #eabe73);
  font-weight: 600;
  box-shadow: 0 4px 16px rgba(225, 167, 86, 0.22);
}
.tabs-note {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 7px 10px;
  color: var(--faint);
  font-size: 11.5px;
}
.auth-form {
  display: flex;
  flex-direction: column;
  gap: 13px;
}
.password-wrap { position: relative; display: block; }
.password-wrap input { padding-right: 46px; }
.eye-btn {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  color: var(--faint);
  border-radius: 50%;
}
.eye-btn:hover { color: var(--gold); }
.auth-error { display: flex; align-items: flex-start; gap: 6px; }
.auth-foot {
  margin: 16px 0 0;
  padding-top: 13px;
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: var(--faint);
  line-height: 1.6;
}
.welcome-foot {
  position: relative;
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 16px 20px calc(18px + env(safe-area-inset-bottom));
  font-size: 11.5px;
  letter-spacing: 0.06em;
  color: rgba(200, 193, 226, 0.56);
}
.foot-dot { opacity: 0.45; }

@media (min-width: 900px) {
  .welcome-inner {
    grid-template-columns: 1.15fr 0.85fr;
    gap: 50px;
    padding-top: 10vh;
  }
  .welcome-hero { justify-self: start; padding: 30px 0; }
  .welcome-shade {
    background:
      linear-gradient(90deg, rgba(7, 8, 23, 0.1) 0%, rgba(8, 9, 25, 0.26) 42%, rgba(10, 10, 29, 0.82) 72%, rgba(10, 11, 30, 0.95) 100%),
      linear-gradient(180deg, rgba(8, 9, 24, 0.05) 0%, rgba(8, 9, 24, 0.28) 60%, #090a20 100%);
  }
  .auth-card { padding: 34px 32px 24px; }
}
@media (max-width: 899px) {
  .welcome-inner { padding-top: 46px; gap: 26px; }
  .welcome-hero { text-align: left; }
}
</style>
