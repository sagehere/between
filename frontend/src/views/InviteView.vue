<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { errorMessage, get, post } from "../api";
import { refreshMe, setSession, store, toast } from "../store";
import DuskScape from "../components/DuskScape.vue";

const route = useRoute();
const router = useRouter();
const token = String(route.params.token || "");
const invitation = ref<any>(null);
const loading = ref(true);
const busy = ref(false);
const error = ref("");
const form = reactive({ username: "", password: "", display_name: "" });

async function load() {
  loading.value = true;
  try {
    invitation.value = (await get<any>(`/api/invitations/${token}`)).invitation;
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    loading.value = false;
  }
}

async function accept() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const data = await post<any>(`/api/invitations/${token}/accept`);
    await refreshMe();
    toast(`已加入「${data.space.name}」`, "success");
    await router.push(`/s/${data.space.id}/home`);
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    busy.value = false;
  }
}

async function registerAndJoin() {
  if (busy.value) return;
  error.value = "";
  if (!form.username.trim() || !form.password || !form.display_name.trim()) {
    error.value = "请填写昵称、用户名和密码";
    return;
  }
  busy.value = true;
  try {
    const data = await post<any>("/api/auth/join", {
      username: form.username.trim(), password: form.password,
      display_name: form.display_name.trim(), invite_code: token,
    });
    setSession(data);
    toast("账号已创建并加入空间", "success");
    await router.push(data.spaces?.[0] ? `/s/${data.spaces[0].id}/home` : "/account");
  } catch (e: any) {
    error.value = errorMessage(e);
  } finally {
    busy.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="invite-page">
    <div class="invite-scene" aria-hidden="true"><DuskScape /></div>
    <main class="invite-card card">
      <p class="eyebrow">空间邀请</p>
      <div v-if="loading" class="spinner"></div>
      <template v-else-if="invitation">
        <h1>{{ invitation.space_name }}</h1>
        <p class="muted">这是一个成员互邀的空间。当前 {{ invitation.member_count }} / {{ invitation.max_members }} 人。</p>
        <div v-if="!invitation.available" class="notice notice-gold">{{ invitation.reason }}</div>
        <template v-else>
          <div class="notice notice-lilac invite-privacy">
            加入后只能看到你加入之后分享的内容；旧计划需要重新明确加你为参与者，旧日记、复盘和分享不会向新成员开放。加入后，共同推荐需要所有成员重新明确作答才会出现。
          </div>
          <template v-if="store.user">
            <p class="small muted">你将以 {{ store.user.display_name }} 的身份加入。</p>
            <button class="btn btn-primary btn-lg btn-block" :disabled="busy" @click="accept">{{ busy ? "请稍候…" : "确认加入" }}</button>
          </template>
          <template v-else>
            <div class="invite-or"><span>没有账号？创建一个，再接受邀请</span></div>
            <form class="auth-form" @submit.prevent="registerAndJoin">
              <label class="field"><span class="label">昵称</span><input v-model="form.display_name" maxlength="24" /></label>
              <label class="field"><span class="label">用户名</span><input v-model="form.username" maxlength="32" autocomplete="username" /></label>
              <label class="field"><span class="label">密码</span><input v-model="form.password" type="password" autocomplete="new-password" /></label>
              <button class="btn btn-primary btn-block" :disabled="busy">{{ busy ? "请稍候…" : "创建账号并加入" }}</button>
            </form>
            <p class="small faint mt-16"><RouterLink class="link" :to="{ path: '/welcome', query: { redirect: route.fullPath } }">已有账号？先登录再回来</RouterLink></p>
          </template>
        </template>
      </template>
      <template v-else><div class="error-text">{{ error }}</div></template>
      <p v-if="error && invitation" class="error-text mt-16">{{ error }}</p>
      <RouterLink to="/welcome" class="small link mt-16">返回欢迎页</RouterLink>
    </main>
  </div>
</template>

<style scoped>
.invite-page { min-height: 100dvh; display: grid; place-items: center; padding: 24px; position: relative; isolation: isolate; }
.invite-scene { position: absolute; inset: 0; z-index: -1; opacity: .55; }
.invite-scene :deep(svg) { width: 100%; height: 100%; }
.invite-card { width: min(480px, 100%); padding: 28px; }
.invite-card h1 { font-family: var(--font-serif); font-size: 28px; margin: 0 0 8px; }
.invite-privacy { line-height: 1.8; margin: 16px 0; }
.invite-or { text-align: center; margin: 22px 0 14px; color: var(--faint); font-size: 12px; }
.invite-or span { padding: 0 10px; background: var(--card, #17162f); }
</style>
