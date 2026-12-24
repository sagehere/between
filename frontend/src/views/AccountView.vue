<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { errorMessage, get, post, put } from "../api";
import { logout, refreshMe, store, toast } from "../store";
import Icon from "../components/Icon.vue";

const router = useRouter();
const route = useRoute();
const spaceName = ref("");
const capacity = ref(3);
const inviteCode = ref("");
const busy = ref(false);
const push = ref<any>(null);
const quiet = reactive({ quiet_enabled: false, quiet_start: "22:00", quiet_end: "08:00" });
const creating = ref(false);
const joining = ref(false);

async function loadPush() {
  try {
    push.value = await get("/api/push/status");
    Object.assign(quiet, push.value.settings || {});
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function createSpace() {
  if (busy.value) return;
  if (!spaceName.value.trim()) return;
  busy.value = true;
  try {
    const data = await post("/api/spaces", { name: spaceName.value.trim(), max_members: capacity.value });
    await refreshMe();
    spaceName.value = "";
    toast(`已创建「${data.space.name}」`, "success");
    await router.push(`/s/${data.space.id}/settings`);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}

async function acceptCode() {
  if (!inviteCode.value.trim()) return;
  const token = inviteCode.value.trim().split("/").filter(Boolean).pop() || "";
  busy.value = true;
  try {
    const data = await post(`/api/invitations/${token}/accept`, {});
    await refreshMe();
    inviteCode.value = "";
    toast(`已加入「${data.space.name}」`, "success");
    await router.push(`/s/${data.space.id}/home`);
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}

async function bindWechat() {
  try {
    const data = await post("/api/push/wechat/bind");
    window.location.href = data.authorize_url;
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function unbindWechat() {
  try {
    await post("/api/push/wechat/unbind");
    await loadPush();
    toast("已解除微信绑定", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function testWechat() {
  try {
    await post("/api/push/wechat/test");
    toast("测试消息已发送，请查看微信", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function saveQuiet() {
  try {
    await put("/api/push/settings", quiet);
    toast("免打扰时间已保存", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function signOut() {
  await logout();
  await router.replace("/welcome");
}

onMounted(async () => {
  await refreshMe();
  await loadPush();
  if (route.query.wechat) {
    const map: Record<string, string> = { bound: "微信已连接", invalid: "授权链接已失效，请重新连接", error: "微信授权失败，请重试", cancelled: "已取消授权" };
    toast(map[String(route.query.wechat)] || "微信授权未完成", route.query.wechat === "bound" ? "success" : "error");
  }
});
</script>

<template>
  <div class="page account-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">账号</p>
        <h1 class="page-title">{{ store.user?.display_name }}</h1>
        <p class="page-sub">@{{ store.user?.username }} · 这是账号级设置；每个空间的通知和内容由该空间单独管理。</p>
      </div>
    </header>

    <section class="card mb-16">
      <div class="section-head">
        <div><p class="eyebrow">我的空间</p><h2>创建、加入与切换</h2></div>
      </div>
      <div class="space-list">
        <div v-for="space in store.spaces" :key="space.id" class="account-space-row">
          <div><strong>{{ space.name }}</strong><p class="small muted">{{ space.member_count }} / {{ space.max_members }} 位成员 · {{ space.is_owner ? "所有者" : "成员" }}</p></div>
          <RouterLink :to="`/s/${space.id}/home`" class="btn btn-ghost btn-sm">进入</RouterLink>
        </div>
        <p v-if="!store.spaces.length" class="small muted">你还没有加入空间。创建一个，或接受一条空间邀请。</p>
      </div>
    </section>

    <div class="account-grid">
      <section class="card">
        <p class="eyebrow">创建空间</p>
        <form class="auth-form" @submit.prevent="createSpace">
          <label class="field"><span class="label">空间名称</span><input v-model="spaceName" maxlength="40" placeholder="例如：周末同好会" /></label>
          <label class="field"><span class="label">人数上限 <small>2–50，创建后还可调整</small></span><input v-model.number="capacity" type="number" min="2" max="50" /></label>
          <button class="btn btn-primary" :disabled="busy">创建空间</button>
        </form>
      </section>
      <section class="card">
        <p class="eyebrow">接受邀请</p>
        <label class="field"><span class="label">邀请链接或邀请码</span><input v-model="inviteCode" placeholder="粘贴完整的邀请链接或邀请码" /></label>
        <button class="btn btn-primary mt-12" :disabled="busy || !inviteCode.trim()" @click="acceptCode">检查并加入</button>
        <p class="small faint mt-12">加入前会再次确认空间名称、人数，以及加入后看不到旧历史。</p>
      </section>
    </div>

    <section class="card mt-16">
      <div class="section-head">
        <div><p class="eyebrow"><Icon name="shield" :size="13" /> 微信通知</p><h2>连接你的微信</h2></div>
        <span class="tag" :class="push?.bound ? 'tag-green' : 'tag-muted'">{{ push?.bound ? "已连接" : "未连接" }}</span>
      </div>
      <p class="small muted">{{ push?.message || "正在读取微信连接状态…" }} 推送默认关闭；请在进入空间后的「通知设置」里按类别选择。</p>
      <div v-if="push?.configured" class="button-row mt-12">
        <button v-if="!push.bound" class="btn btn-primary btn-sm" @click="bindWechat">连接微信</button>
        <button v-else class="btn btn-ghost btn-sm" @click="testWechat">发送测试</button>
        <button v-if="push.bound" class="btn btn-ghost btn-sm" @click="unbindWechat">解除绑定</button>
      </div>
      <div class="quiet-row mt-12">
        <label class="inline-check"><input v-model="quiet.quiet_enabled" type="checkbox" /> 免打扰</label>
        <input v-model="quiet.quiet_start" aria-label="开始时间" placeholder="22:00" :disabled="!quiet.quiet_enabled" />
        <span class="faint">至</span>
        <input v-model="quiet.quiet_end" aria-label="结束时间" placeholder="08:00" :disabled="!quiet.quiet_enabled" />
        <button class="btn btn-ghost btn-sm" @click="saveQuiet">保存</button>
      </div>
      <p class="small faint mt-8">免打扰按服务器时区 {{ push?.timezone || "（由服务器设置）" }} 处理。通知不含私密正文。</p>
    </section>

    <div class="button-row mt-16">
      <RouterLink v-if="store.user?.is_admin" to="/admin" class="btn btn-ghost">站点内容管理</RouterLink>
      <button class="btn btn-ghost" @click="signOut">退出登录</button>
    </div>
  </div>
</template>

<style scoped>
.account-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
.space-list { display: grid; gap: 8px; }
.account-space-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 12px 0; border-bottom: 1px solid var(--line); }
.account-space-row:last-child { border-bottom: 0; }
.account-space-row p { margin: 4px 0 0; }
.button-row { display: flex; flex-wrap: wrap; gap: 8px; }
.quiet-row { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.quiet-row input { width: 74px; padding: 6px; text-align: center; }
.inline-check { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; }
</style>
