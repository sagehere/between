<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { pushNames, api, errorMessage, get, patch, post, put } from "../api";
import { refreshMe, store, toast } from "../store";

const router = useRouter();
const space = computed(() => store.space);
const isOwner = computed(() => !!space.value?.is_owner);
const edit = reactive({ name: "", max_members: 3 });
const invitations = ref<any[]>([]);
const createdLink = ref("");
const levels = ["简单提醒", "内容摘要", "完整正文"];
const notifications = ref<any>(null);
const prefs = reactive<Record<string, Record<string, { enabled: boolean; detail: number; include_title: boolean }>>>({});
const policies = reactive<Record<string, { allowed: boolean; detail: number; allow_title: boolean }>>({});
const transferTo = ref(0);
const password=ref("");
const leaveMode=ref("save");
const deleteConfirm = ref("");
const busy = ref(false);

const categories = { diary: "共享日记及评论", guides: "已分享的 AI 指导", moments: "全空间纪念时刻", lesson: "课程笔记", topic: "偏好笔记" };
const selected = ref<(keyof typeof categories)[]>([]);

async function resetSpace() {
  const labels = selected.value.map(key => categories[key]).join("、");
  if (!labels || !confirm("确定重置「" + space.value.name + "」中的" + labels + "？所选类别的分享将撤回，评论或笔记将永久清空，涉及所有成员。")) return;
  busy.value = true;
  try {
    await post("/api/spaces/" + store.spaceId + "/reset", { categories: selected.value });
    selected.value = [];
    toast("已重置所选共享内容", "success");
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}

function fillNotifications(data: any) {
  notifications.value = data;
  Object.assign(prefs, data.preferences);
  for (const category of data.categories) {
    policies[category.key] = { detail: category.detail, allowed: category.owner_allowed, allow_title: category.allow_title };
  }
}

async function load() {
  await refreshMe();
  const data = await get(`/api/spaces/${store.spaceId}`);
  store.space = data.space;
  edit.name = data.space.name;
  edit.max_members = data.space.max_members;
  if (isOwner.value) {
    const inv = await get(`/api/spaces/${store.spaceId}/invitations`);
    invitations.value = inv.items || [];
  }
  fillNotifications(await get("/api/notifications"));
}

async function saveSpace() {
  busy.value = true;
  try {
    const data = await patch(`/api/spaces/${store.spaceId}`, {
      name: edit.name, max_members: Number(edit.max_members),
    });
    store.space = data.space;
    store.spaces = store.spaces.map((item: any) => item.id === data.space.id ? data.space : item);
    toast("空间信息已保存", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}

async function createInvite() {
  try {
    const data = await post(`/api/spaces/${store.spaceId}/invitations`, { max_uses: 1, expires_hours: 72 });
    createdLink.value = `${window.location.origin}${data.join_path}`;
    await load();
    toast("邀请链接已生成，复制后发给对方", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function copyLink() {
  try {
    await navigator.clipboard.writeText(createdLink.value);
    toast("邀请链接已复制", "success");
  } catch {
    toast("请手动选择并复制链接", "info");
  }
}

async function revokeInvite(id: number) {
  try {
    await api(`/api/spaces/${store.spaceId}/invitations/${id}`, { method: "DELETE" });
    await load();
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function removeMember(id: number) {
  if (!window.confirm("移除后，对方会立即失去这个空间的访问，相关计划会暂停，分享、评论、笔记和偏好会清除，对方有 30 天取回私人资料。确定移除吗？")) return;
  try {
    await api(`/api/spaces/${store.spaceId}/members/${id}`, { method: "DELETE" });
    await load();
    toast("成员已移除", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function transferOwner() {
  if (!transferTo.value) return;
  if (!window.confirm("转移后你将不再是空间所有者，确定继续吗？")) return;
  try {
    await post(`/api/spaces/${store.spaceId}/transfer`, { user_id: Number(transferTo.value) });
    await load();
    toast("所有权已转移", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function leaveSpace() {
  if (leaveMode.value==="erase" && !confirm("永久删除私人原件和本次转存的副本？此操作不可撤销。")) return;
  if (!window.confirm("退出将立即撤回分享、删除偏好和笔记、暂停相关计划。确定按所选方式处理私人资料吗？")) return;
  try {
    await post(`/api/spaces/${store.spaceId}/leave`, {mode:leaveMode.value,password:password.value});
    await refreshMe();
    await router.replace("/account");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function deleteSpace() {
  if (!deleteConfirm.value.trim()) return;
  if (!window.confirm("冻结后立即清除偏好、邀请和授权，30 天后永久删除未转存数据。确定继续吗？")) return;
  try {
    await api(`/api/spaces/${store.spaceId}`, { method: "DELETE", body: { confirm_name: deleteConfirm.value.trim(), password:password.value } });
    await refreshMe();
    await router.replace("/account");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function saveNotifications() {
  try {
    const data = await put("/api/notifications/preferences", { preferences: prefs });
    fillNotifications(data);
    toast("通知偏好已保存", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

async function savePolicy() {
  try {
    await put("/api/notifications/policy", { policies });
    await load();
    toast("空间推送范围已保存", "success");
  } catch (e: any) {
    toast(errorMessage(e), "error");
  }
}

onMounted(async () => {
  try { await load(); } catch (e: any) { toast(errorMessage(e), "error"); }
});
</script>

<template>
  <div v-if="space" class="page settings-page">
    <header class="page-head">
      <div>
        <p class="eyebrow">空间管理</p>
        <h1 class="page-title">{{ space.name }}</h1>
        <p class="page-sub">{{ space.member_count }} / {{ space.max_members }} 位成员 · {{ isOwner ? "你是所有者" : "你是成员" }}</p>
      </div>
    </header>

    <details v-if="isOwner" class="card mb-16" :open="space.member_count === 1">
      <summary>邀请成员 <small>{{ space.full ? "人数已满" : "可邀请 " + (space.max_members - space.member_count) + " 人" }}</small></summary>
      <button v-if="!space.full" class="btn btn-primary btn-sm" @click="createInvite">生成邀请链接</button>
      <p v-else class="small muted">如需邀请更多成员，可在基本信息中调整人数上限。</p>
      <div v-if="createdLink" class="invite-result">
        <code>{{ createdLink }}</code><button class="btn btn-ghost btn-sm" @click="copyLink">复制</button>
      </div>
      <p class="small muted">邀请 72 小时内有效、只能使用一次。加入的人看不到加入前的共享历史和旧计划。</p>
      <details v-if="invitations.length" class="invite-history">
        <summary>邀请记录 <small>{{ invitations.length }} 条</small></summary>
        <div v-for="item in invitations" :key="item.id" class="invite-row">
          <span class="small">{{ item.created_at }} · {{ item.used_count }}/{{ item.max_uses }} · {{ item.active ? "有效" : item.revoked_at ? "已撤销" : "失效" }}</span>
          <button v-if="item.active" class="btn btn-ghost btn-sm" @click="revokeInvite(item.id)">撤销</button>
        </div>
      </details>
    </details>

    <details v-if="isOwner" class="card mb-16">
      <summary>基本信息与内容库</summary>
      <form class="settings-form" @submit.prevent="saveSpace">
        <label class="field"><span class="label">空间名称</span><input v-model="edit.name" maxlength="40" /></label>
        <label class="field"><span class="label">人数上限 <small>2–50，不能低于当前成员数</small></span><input v-model.number="edit.max_members" type="number" min="2" max="50" /></label>
        <button class="btn btn-primary" :disabled="busy">保存</button>
      </form>
      <RouterLink :to="`/s/${space.id}/library`" class="btn btn-ghost mt-12">管理空间内容库与批量导入</RouterLink>
    </details>

    <details class="card mb-16">
      <summary>成员管理 <small>{{ space.members.length }} 人</small></summary>
      <div class="member-list">
        <div v-for="member in space.members" :key="member.id" class="member-row">
          <div><strong>{{ member.display_name }}</strong> <span v-if="member.id === store.user?.id" class="tag tag-lilac">你</span> <span v-if="member.is_owner" class="tag tag-gold">所有者</span></div>
          <button v-if="isOwner && !member.is_owner" class="btn btn-ghost btn-sm" @click="removeMember(member.id)">移除</button>
        </div>
      </div>
      <div v-if="isOwner && space.members.length > 1" class="transfer-row mt-12">
        <select v-model.number="transferTo" aria-label="选择新的所有者">
          <option :value="0">转移所有权给…</option>
          <option v-for="member in space.members.filter((m: any) => !m.is_owner)" :key="member.id" :value="member.id">{{ member.display_name }}</option>
        </select>
        <button class="btn btn-ghost btn-sm" :disabled="!transferTo" @click="transferOwner">转移</button>
      </div>
      <div v-if="!isOwner" class="mt-12">
        <RouterLink to="/privacy">先导出我的数据</RouterLink>
        <p>退出将撤回分享、删除笔记、评论与偏好。重新加入不会恢复历史授权。</p>
        <select v-model="leaveMode" aria-label="退出时处理私人资料">
          <option value="save">转存到个人资料库</option>
          <option value="hold">保留 30 天供取回</option>
          <option value="erase">永久删除私人原件和本次加入的转存副本</option>
        </select>
        <input v-if="leaveMode==='erase'" type="password" v-model="password" placeholder="确认当前密码" />
        <button class="btn btn-ghost mt-12" @click="leaveSpace">退出这个空间</button>
      </div>
    </details>

    <details v-if="notifications" class="card mb-16">
      <summary>我的通知</summary>
      <RouterLink to="/account#push" class="small link">渠道绑定与免打扰</RouterLink>
      <p class="small muted">默认全部关闭。未绑定时先保存选择，连接后生效。开启摘要或全文会将已分享的文字、评论和回复发送至外部平台，送达后无法保证撤回。超长正文会截断。</p>
      <div v-for="(name, channel) in pushNames" :key="channel" class="notify-list mt-12">
        <h3>{{ name }}</h3>
        <div v-for="category in notifications.categories" :key="category.key" class="notify-row">
          <label class="inline-check">
            <input v-model="prefs[channel][category.key].enabled" type="checkbox" :disabled="!category.owner_allowed" />
            <span><strong>{{ category.label }}</strong><small class="small muted">{{ category.description }}</small></span>
          </label>
          <label v-if="category.allow_title && category.key.startsWith('plan_')" class="small inline-check">
            <input v-model="prefs[channel][category.key].include_title" type="checkbox" :disabled="!prefs[channel][category.key].enabled" /> 允许显示计划标题
          </label>
          <label v-if="category.key === 'shared_record'" class="small">推送内容
            <select v-model.number="prefs[channel][category.key].detail" :disabled="!category.owner_allowed">
              <option v-for="(name, i) in levels" :key="i" :value="i" :disabled="i > category.detail">{{ name }}</option>
            </select>
            <small>空间上限为{{ levels[category.detail] }}</small>
          </label>
          <span v-if="!category.owner_allowed" class="tag tag-muted">空间已关闭此类</span>
        </div>
      </div>
      <button class="btn btn-primary btn-sm mt-12" @click="saveNotifications">保存我的通知选择</button>
    </details>

    <details v-if="isOwner && notifications" class="card mb-16">
      <summary>空间推送权限</summary>
      <p class="small muted">这里只是允许上限，成员仍可单独关闭；关闭某类会取消尚未发送的同类通知。标题默认不带，只有你和成员都允许时才会出现。</p>
      <div class="notify-list mt-12">
        <div v-for="category in notifications.categories" :key="category.key" class="notify-row">
          <label class="inline-check"><input v-model="policies[category.key].allowed" type="checkbox" /> <span><strong>{{ category.label }}</strong></span></label>
          <label v-if="category.key === 'shared_record'" class="small">内容上限
            <select v-model.number="policies[category.key].detail" :disabled="!policies[category.key].allowed">
              <option v-for="(name,i) in levels" :key="i" :value="i">{{ name }}</option>
            </select>
          </label>
          <label v-if="category.key.startsWith('plan_')" class="small inline-check"><input v-model="policies[category.key].allow_title" type="checkbox" :disabled="!policies[category.key].allowed" /> 允许成员选择显示标题</label>
        </div>
      </div>
      <button class="btn btn-primary btn-sm mt-12" @click="savePolicy">保存空间范围</button>
    </details>

    <details v-if="isOwner" class="card mb-16 danger-card">
      <summary>重置空间共享内容</summary>
      <p class="small muted mt-12">仅重置勾选的类别。私人原件、计划、复盘和指定成员可见的内容会保留。</p>
      <label v-for="(label,key) in categories" :key="key" class="check-row mt-12">
        <input type="checkbox" v-model="selected" :value="key" :disabled="busy" /> {{ label }}
      </label>
      <button class="btn btn-rose btn-sm mt-12" :disabled="busy || !selected.length" @click="resetSpace">重置所选内容</button>
    </details>
    <details v-if="isOwner" class="card danger-card">
      <summary>解散空间</summary>
      <p class="small muted">立即冻结空间，暂停计划并清除偏好、邀请和授权。30 天内可在「我的资料」恢复空间，成员可转存自己的私人资料。到期将永久删除所有未转存的日记、照片及其他空间内容。请输入完整空间名称和密码。</p>
      <input type="password" autocomplete="current-password" placeholder="当前密码" v-model="password" />
      <div class="delete-row mt-12">
        <input v-model="deleteConfirm" :placeholder="space.name" />
        <button class="btn btn-ghost btn-sm" :disabled="deleteConfirm.trim() !== space.name" @click="deleteSpace">申请解散</button>
      </div>
    </details>
  </div>
</template>

<style scoped>
.settings-form { display: grid; gap: 12px; max-width: 520px; }
.member-row, .invite-row, .notify-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--line); }
.member-row:last-child, .notify-row:last-child { border-bottom: 0; }
.transfer-row, .delete-row, .invite-result { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.member-list { display: grid; }
.invite-result code { flex: 1; min-width: 240px; overflow-wrap: anywhere; padding: 8px; border: 1px dashed var(--line); border-radius: 8px; }
.invite-history { margin-top: 12px; }
.notify-list { display: grid; }
.notify-row p, .notify-row small { display: block; }
.inline-check { display: inline-flex; align-items: flex-start; gap: 7px; }
.danger-card { border-color: rgba(218, 127, 127, .3); }
</style>
