<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { get, post, errorMessage } from "../api";
import { logout, refreshMe, store, toast } from "../store";
import { useRouter } from "vue-router";

const router = useRouter();
const data = ref<any>(null);
const maintenance = ref<any>(null);
const busy = ref(false);
const error = ref("");
const username = ref("");
const closePassword = ref("");
const password = ref("");
const adminName = ref("");
const adminPassword = ref("");
const sourceList = ref<any[]>([]);
const sourceSpace = ref<number>();
const sourceDetail = ref<any>();
const immediate = ref(false);
const selected = ref<any>(null);
const opened = ref<any>(null);
const filter = ref("");
const labels: Record<string, string> = {
  diary_entries: "日记",
  photos: "照片",
  moments: "时刻",
  diary_drafts: "草稿",
  play_guides: "指南",
  reviews: "复盘",
};
const jobLabels: Record<string, string> = {
  space: "空间",
  user: "账号",
  membership: "成员资料",
  waiting: "等待",
  failed: "失败",
  done: "完成",
};
const items = computed(() =>
  (data.value?.items || []).filter((i: any) => !filter.value || i.kind === filter.value),
);
const when = (v: string) => new Date(v).toLocaleString("zh-CN");
const root = "/api/privacy";

async function run(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = errorMessage(e);
    toast(error.value, "error");
  } finally {
    busy.value = false;
  }
}
async function load() {
  sourceSpace.value = undefined;
  sourceDetail.value = null;
  data.value = await get(root);
  if (store.user?.is_admin) maintenance.value = await get(root + "/maintenance");
}
onMounted(() => {
  if (store.user) run(load);
});
function browse(mid: number) {
  run(async () => {
    sourceDetail.value = null;
    sourceList.value = await get(root + "/originals/" + mid);
    sourceSpace.value = mid;
  });
}
function preview(mid: number, i: any) {
  run(async () => {
    const params = new URLSearchParams({ kind: i.kind, source: i.source });
    sourceDetail.value = await get(root + "/originals/" + mid + "?" + params);
  });
}
function promote() {
  if (!confirm("授予 " + adminName.value + " 全站管理员权限？该用户将可管理公共内容、系统配置及任务。"))
    return;
  run(async () => {
    const body = { username: adminName.value, password: adminPassword.value };
    adminPassword.value = "";
    await post(root + "/promote", body);
    adminName.value = "";
    toast("已指定管理员", "success");
  });
}

async function exit() {
  await logout();
  await router.replace("/welcome");
}
function apply(path: string, action: string, message: string, verify = false) {
  if (verify && !password.value) return toast("请先填写当前密码", "error");
  if (!confirm(message)) return;
  run(async () => {
    const body = { action, password: verify ? password.value : "" };
    password.value = "";
    await post(root + path, body);
    selected.value = opened.value = null;
    await refreshMe();
    await load();
    toast("操作已完成", "success");
  });
}
function view(i: any) {
  run(async () => {
    opened.value = await get(root + "/items/" + i.id);
    selected.value = i;
  });
}
function download() {
  if (!confirm("下载文件包含未加密的个人资料和照片。请在安全的设备上保存。")) return;
  run(async () => {
    const json = await get(root + "/export");
    const url = URL.createObjectURL(new Blob([JSON.stringify(json, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "between-private.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  });
}
function closeAccount() {
  if (
    !confirm(
      immediate.value
        ? "永久删除账号与全部个人资料？此操作无法撤销。"
        : "所有设备将退出登录。15 天内可重新登录并撤销注销。继续吗？",
    )
  )
    return;
  run(async () => {
    const body = {
      confirm_username: username.value,
      password: closePassword.value,
      immediate: immediate.value,
    };
    closePassword.value = "";
    await post(root + "/close", body);
    await exit();
  });
}
</script>

<template>
  <div class="page privacy">
    <header class="page-head">
      <div>
        <p class="eyebrow">账号 · 数据与隐私</p>
        <h1 class="page-title">我的资料</h1>
        <p class="page-sub">只展示你自己的资料。转存的副本由账号保管，空间解散后仍可查看。</p>
      </div>
      <button class="btn btn-ghost btn-sm" @click="run(exit)">退出登录</button>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="data">
      <section class="card">
        <template v-if="data.purge_at">
          <h2>账号正在注销</h2>
          <p>预计于 {{ when(data.purge_at) }} 永久删除。撤销后需重新登录并重新授权。</p>
          <button
            class="btn btn-primary"
            @click="
              run(async () => {
                await post(root + '/cancel');
                await exit();
              })
            "
          >
            撤销注销
          </button>
        </template>
        <template v-else>
          <h2>个人数据副本</h2>
          <p class="muted">
            导出账号资料、学习进度、空间中的私人原件及转存副本。JSON 文件包含照片，请妥善保管。
          </p>
        </template>
        <button class="btn btn-ghost" :disabled="busy" @click="download">导出我的数据</button>
      </section>
      <template v-if="!data.purge_at">
        <section v-if="data.notices.length" class="card">
          <h2>最近通知</h2>
          <p v-for="n in data.notices" :key="n.id">
            {{ n.message }} <small>{{ when(n.created_at) }}</small>
          </p>
        </section>
        <section class="card">
          <h2>空间原件与待解散空间</h2>
          <p class="muted">
            转存会更新同一原件的个人副本。冻结期间可以取回资料，恢复空间不会恢复偏好、邀请或授权。
          </p>
          <label
            >恢复空间或永久删除前，请输入当前密码
            <input
              v-model="password"
              type="password"
              autocomplete="current-password"
              placeholder="当前密码"
            />
          </label>
          <article v-for="s in data.spaces" :key="s.id">
            <strong>{{ s.name }}</strong>
            <p v-if="s.purge_at">已冻结 · {{ when(s.purge_at) }} 清理未转存资料</p>
            <div class="actions">
              <button class="btn btn-ghost btn-sm" @click="browse(s.id)">浏览私人原件</button>
              <button
                class="btn btn-primary btn-sm"
                :disabled="busy"
                @click="apply('/memberships/' + s.id, 'save', '转存此空间中的私人原件？')"
              >
                转存到我的资料
              </button>
              <template v-if="s.status === 'pending'">
                <button
                  v-if="s.role === 'owner'"
                  class="btn btn-ghost btn-sm"
                  @click="apply('/memberships/' + s.id, 'restore', '恢复空间访问？计划将保持暂停。', true)"
                >
                  恢复空间
                </button>
                <button
                  v-else
                  class="btn btn-ghost btn-sm"
                  @click="
                    apply('/memberships/' + s.id, 'leave', '转存资料并永久退出？空间恢复后你不会重新加入。')
                  "
                >
                  转存并退出
                </button>
                <button
                  class="btn btn-rose btn-sm"
                  @click="
                    apply(
                      '/memberships/' + s.id,
                      'erase',
                      '永久删除此次加入的私人原件、分享和对应转存副本？无法撤销。',
                      true,
                    )
                  "
                >
                  永久删除本人资料
                </button>
              </template>
            </div>
            <div v-if="sourceSpace === s.id">
              <p v-if="!sourceList.length">没有私人原件</p>
              <div class="actions">
                <button
                  v-for="i in sourceList"
                  :key="i.kind + i.source"
                  class="btn btn-ghost btn-sm"
                  @click="preview(s.id, i)"
                >
                  {{ labels[i.kind] }} #{{ i.source }} · {{ when(i.created) }}
                </button>
              </div>
              <div v-if="sourceDetail">
                <img
                  v-if="sourceDetail.jpeg"
                  :src="'data:image/jpeg;base64,' + sourceDetail.jpeg"
                  alt="私人照片原件"
                />
                <template v-else>
                  <h3>{{ sourceDetail.title || sourceDetail.data?.title }}</h3>
                  <p class="body">{{ sourceDetail.content || sourceDetail.data?.content }}</p>
                  <pre>{{
                    sourceDetail.body || sourceDetail.answers || sourceDetail.extra || sourceDetail.data
                  }}</pre>
                </template>
              </div>
              <button
                class="btn btn-ghost btn-sm"
                @click="
                  sourceSpace = undefined;
                  sourceDetail = null;
                "
              >
                收起原件
              </button>
            </div>
          </article>
          <p v-if="!data.spaces.length">暂无关联空间。离开后可在下方查看待取回资料。</p>
        </section>
        <section class="card">
          <h2>个人资料库 · {{ data.items.length }}</h2>
          <p>待取回的资料到期后将永久删除。点击转存可保留同一次离开的全部资料。</p>
          <select v-model="filter" aria-label="资料类型">
            <option value="">全部类型</option>
            <option v-for="(name, k) in labels" :key="k" :value="k">{{ name }}</option>
          </select>
          <article v-for="i in items" :key="i.id">
            <strong>{{ labels[i.kind] }} #{{ i.source }}</strong>
            <p>{{ i.expires ? "待取回 · " + when(i.expires) + " 到期" : "已转存 · " + when(i.saved_at) }}</p>
            <div class="actions">
              <button class="btn btn-ghost btn-sm" @click="view(i)">查看</button>
              <button
                v-if="i.expires"
                class="btn btn-primary btn-sm"
                @click="apply('/items/' + i.id, 'save', '保留此次离开的全部资料？')"
              >
                全部转存
              </button>
              <button
                class="btn btn-rose btn-sm"
                @click="apply('/items/' + i.id, 'erase', '永久删除这份个人副本？', true)"
              >
                删除副本
              </button>
            </div>
            <div v-if="selected?.id === i.id">
              <img v-if="opened.jpeg" :src="'data:image/jpeg;base64,' + opened.jpeg" alt="私人照片" />
              <template v-else>
                <h3>{{ opened.title || opened.data?.title || labels[i.kind] }}</h3>
                <p class="body">{{ opened.content || opened.data?.content }}</p>
                <pre v-if="opened.body || opened.answers || opened.extra || opened.data">{{
                  opened.body || opened.answers || opened.extra || opened.data
                }}</pre>
              </template>
              <button class="btn btn-ghost btn-sm" @click="selected = opened = null">收起</button>
            </div>
          </article>
          <p v-if="!items.length" class="muted">暂无此类资料</p>
        </section>
        <details :open="$route.hash === '#maintenance'" v-if="maintenance" class="card" id="maintenance">
          <summary>系统数据维护</summary>
          <p>
            数据库 {{ (maintenance.bytes / 1048576).toFixed(1) }} MB · 外键异常 {{ maintenance.violations }} ·
            自动加密备份 {{ maintenance.backups }} 份 · 90 天内安全操作 {{ maintenance.audit_count }} 次
          </p>
          <p v-if="!maintenance.backup_enabled">尚未设置备份密钥，自动备份未启用。</p>
          <p>每小时检查到期任务。空间、待取回资料及自动备份保留 30 天，账号注销冷静期 15 天。</p>
          <p v-for="j in maintenance.jobs" :key="j.kind + j.status">
            {{ jobLabels[j.kind] }} · {{ jobLabels[j.status] }} {{ j.total }} {{ j.error }}
          </p>
          <button
            class="btn btn-ghost"
            @click="
              run(async () => {
                await post(root + '/retry');
                await load();
              })
            "
          >
            执行到期任务并重试失败项
          </button>
          <form @submit.prevent="promote">
            <h3>指定其他站点管理员</h3>
            <label>目标用户名<input v-model="adminName" required /></label>
            <label
              >你的当前密码<input
                v-model="adminPassword"
                type="password"
                autocomplete="current-password"
                required
            /></label>
            <button class="btn btn-ghost" :disabled="busy">授予管理员权限</button>
          </form>
        </details>
        <details class="card">
          <summary>注销账号</summary>
          <p>
            请先导出资料，并转移或解散多人空间。注销会暂停计划并立即清除偏好、授权、分享、空间笔记、评论和推送绑定，撤销注销也无法还原这些内容。15
            天后账号和私人资料永久删除，必要的共同历史将去除账号关联。自动备份按 30 天轮换，手工或离线备份由部署方管理。
          </p>
          <form @submit.prevent="closeAccount">
            <label>输入完整用户名 <input v-model="username" required autocomplete="username" /></label>
            <label
              >当前密码
              <input type="password" v-model="closePassword" required autocomplete="current-password"
            /></label>
            <label><input type="checkbox" v-model="immediate" /> 跳过 15 天冷静期，立即永久注销</label>
            <button class="btn btn-rose" :disabled="busy || username !== store.user?.username">
              {{ immediate ? "立即永久注销" : "申请注销" }}
            </button>
          </form>
        </details>
      </template>
    </template>
  </div>
</template>

<style scoped>
.privacy {
  max-width: 820px;
}
.card {
  margin-bottom: 16px;
}
article {
  border-top: 1px solid var(--line);
  padding: 16px 0;
}
p,
label,
select,
summary {
  display: block;
  margin: 12px 0;
  line-height: 1.7;
}
summary {
  cursor: pointer;
  font-weight: 600;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
img {
  display: block;
  max-width: 100%;
  margin: 12px 0;
}
pre,
.body {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
input:not([type="checkbox"]) {
  display: block;
  max-width: 100%;
  margin-top: 6px;
}
</style>
