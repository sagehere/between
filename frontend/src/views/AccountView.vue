<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { pushNames, errorMessage, get, post, put } from "../api";
import { logout, refreshMe, store, toast } from "../store";
import Icon from "../components/Icon.vue";

const router = useRouter();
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
  const token = inviteCode.value.trim().split(/[?#]/)[0].split("/").filter(Boolean).pop();
  if (token) await router.push("/join/"+encodeURIComponent(token));
}

const links = reactive<Record<string, string>>({});
const codes = reactive<Record<string, string>>({});
const friendRequest = ref("");
const ownerRequest = ref(false);
const pending = ref(false);

async function handlePush(channel: string, action: string, mode?: "existing" | "owner") {
  if (action === "unbind" && !window.confirm("解除绑定并取消此渠道的待发通知？")) return;
  pending.value = true;
  try {
    const result = await post("/api/push/" + channel + "/" + action + (mode ? "?" + mode + "=true" : ""),
      action === "verify" ? { code: codes[channel] } : {});
    if (channel === "pushplus") {
      ownerRequest.value = !!result.owner;
      friendRequest.value = result.request_id || "";
    }
    if (action === "bind") {
      links[channel] = result.url || "";
      codes[channel] = "";
    } else {
      links[channel] = codes[channel] = "";
      push.value = await get("/api/push/status");
      toast(action === "test" ? "测试消息已提交，请查看是否收到" : "渠道设置已更新", "success");
    }
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    pending.value = false;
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
  const target = document.getElementById(router.currentRoute.value.hash.slice(1));
  if (target instanceof HTMLDetailsElement) target.open = true;
  target?.querySelector("input")?.focus({ preventScroll: true });
  target?.scrollIntoView({ block: "center" });
  await refreshMe();
  await loadPush();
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

    <RouterLink class="btn btn-ghost mb-16" to="/privacy">我的资料 · 待取回、恢复空间与注销账号</RouterLink>
    <section id="spaces" class="card mb-16">
      <div class="section-head">
        <h2>我的空间</h2>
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
      <details id="create" class="card" :open="!store.spaces.length && !$route.hash">
        <summary>创建空间</summary>
        <form class="auth-form" @submit.prevent="createSpace">
          <label class="field"><span class="label">空间名称</span><input v-model="spaceName" maxlength="40" placeholder="例如：周末同好会" /></label>
          <label class="field"><span class="label">人数上限 <small>2–50，创建后还可调整</small></span><input v-model.number="capacity" type="number" min="2" max="50" /></label>
          <button class="btn btn-primary" :disabled="busy">创建空间</button>
        </form>
      </details>
      <details id="join" class="card">
        <summary>加入空间</summary>
        <label class="field"><span class="label">邀请链接或邀请码</span><input v-model="inviteCode" placeholder="粘贴完整的邀请链接或邀请码" /></label>
        <button class="btn btn-primary mt-12" :disabled="busy || !inviteCode.trim()" @click="acceptCode">查看邀请</button>
        <p class="small faint mt-12">加入前会再次确认空间名称、人数，以及加入后看不到旧历史。</p>
      </details>
    </div>

    <details id="push" class="card mt-16">
      <summary>消息推送与免打扰</summary>
      <p class="small muted">绑定后，请在各空间的「我的通知」中选择通知类别。两个渠道可以同时开启。</p>
      <template v-if="push">
        <div v-for="(name, channel) in pushNames" :key="channel" class="card-soft mt-12 push-item">
          <div class="section-head">
            <h3>{{ name }}</h3>
            <span class="tag" :class="push.channels[channel].enabled ? 'tag-green' : 'tag-muted'">
              {{ !push.channels[channel].configured ? "管理员未启用" : !push.channels[channel].bound ? "未绑定" : push.channels[channel].enabled ? "已开启" : "已暂停" }}
            </span>
          </div>
          <fieldset v-if="push.channels[channel].configured" :disabled="pending">
            <div v-if="push.channels[channel].bound" class="button-row">
              <button class="btn btn-primary btn-sm" @click="handlePush(channel, push.channels[channel].enabled ? 'disable' : 'enable')">{{ push.channels[channel].enabled ? "暂停推送" : "开启推送" }}</button>
              <button class="btn btn-ghost btn-sm" @click="handlePush(channel, 'test')">发送测试</button>
              <button class="btn btn-ghost btn-sm" @click="handlePush(channel, 'unbind')">解除绑定</button>
            </div>
            <template v-else>
              <button class="btn btn-primary btn-sm" @click="handlePush(channel, 'bind')">{{ links[channel] ? "重新申请" : "绑定 " + name }}</button>
              <button v-if="channel === 'pushplus' && !links[channel]" class="btn btn-ghost btn-sm" @click="handlePush(channel, 'bind', 'existing')">{{ friendRequest ? '重新申请编号' : '已是好友，免扫码绑定' }}</button>
              <button v-if="channel === 'pushplus' && store.user?.is_admin" class="btn btn-ghost btn-sm" @click="handlePush(channel, 'bind', 'owner')">{{ ownerRequest ? '重新发送本人验证码' : '绑定本人' }}</button>
              <div v-if="links[channel] || (channel === 'pushplus' && (friendRequest || ownerRequest))" class="mt-12">
                <p v-if="channel === 'pushplus' && ownerRequest" class="small">请在本站配置的 PushPlus 账号所绑定的微信中查看验证码。</p>
                <template v-else-if="channel === 'pushplus'">
                  <img v-if="links[channel]" :src="links[channel]" width="180" alt="微信扫码添加 PushPlus 好友" />
                  <p v-if="links[channel]" class="small">用微信扫码添加好友。若提示「好友已存在」，无需再扫码。</p>
                  <p class="small">已有好友未收到验证码时，请把申请编号 <strong>{{ friendRequest }}</strong> 发给站点管理员，等待微信收码。</p>
                </template>
                <a v-else :href="links[channel]" class="link" target="_blank" rel="noopener noreferrer">打开 Telegram 并点击「开始」</a>
                <p class="small">请在申请后 10 分钟内输入验证码。不要转发验证码、绑定链接或二维码。</p>
                <div class="button-row">
                  <input v-model.trim="codes[channel]" :aria-label="name + ' 验证码'" inputmode="numeric" maxlength="6" placeholder="6 位验证码" />
                  <button class="btn btn-primary btn-sm" :disabled="codes[channel]?.length !== 6" @click="handlePush(channel, 'verify')">确认绑定</button>
                </div>
              </div>
            </template>
          </fieldset>
        </div>
      </template>
      <div class="quiet-row mt-12">
        <label class="inline-check"><input v-model="quiet.quiet_enabled" type="checkbox" /> 免打扰</label>
        <input v-model="quiet.quiet_start" aria-label="开始时间" placeholder="22:00" :disabled="!quiet.quiet_enabled" />
        <span class="faint">至</span>
        <input v-model="quiet.quiet_end" aria-label="结束时间" placeholder="08:00" :disabled="!quiet.quiet_enabled" />
        <button class="btn btn-ghost btn-sm" @click="saveQuiet">保存</button>
      </div>
      <p v-if="push?.has_public_url === false" class="small muted">未配置站点访问地址，推送无法附带全文链接。请联系管理员配置 PUBLIC_BASE_URL。</p>
      <p class="small faint mt-8">免打扰按服务器时区 {{ push?.timezone || "（由服务器设置）" }} 处理。共享文字是否外发取决于空间上限和个人渠道设置。已送达的内容无法保证撤回。</p>
    </details>

    <div class="button-row mt-16">
      <RouterLink v-if="store.user?.is_admin" to="/admin" class="btn btn-ghost">站点内容管理</RouterLink>
      <button class="btn btn-ghost" @click="signOut">退出登录</button>
    </div>
  </div>
</template>

<style scoped>
.account-grid { display: grid; align-items: start; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }
.space-list { display: grid; gap: 8px; }
.account-space-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 12px 0; border-bottom: 1px solid var(--line); }
.account-space-row:last-child { border-bottom: 0; }
.account-space-row p { margin: 4px 0 0; }
.button-row { display: flex; flex-wrap: wrap; gap: 8px; }
.quiet-row { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.quiet-row input { width: 74px; padding: 6px; text-align: center; }
.inline-check { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; }
</style>

<style scoped>
.push-item { padding: 16px; }
.push-item fieldset { padding: 0; margin: 0; border: 0; min-width: 0; }
.push-item input { max-width: 10em; }
</style>
