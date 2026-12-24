<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import { errorMessage, get, put } from "../api";
import { toast } from "../store";
import { formatDateTimeShort } from "../utils";

const props = defineProps<{ space: number }>();
const router = useRouter();
const endpoint = "/api/spaces/" + props.space + "/notifications/inbox";
type Message = { id:number; title:string; created:string; path:string; read:boolean };
const panel = ref<HTMLDialogElement>();
const items = ref<Message[]>([]);
const unread = ref(0);
const more = ref(false);
const busy = ref(false);
const error = ref("");
let timer: number;
let active = true;
let version = 0;

async function refresh() {
  if (document.hidden || busy.value) return;
  const request = ++version;
  try {
    const data = await get(endpoint + "?count_only=true");
    if (request === version) unread.value = data.unread;
  } catch { /* Retry on the next visible tick. Opening the list exposes errors. */ }
}
async function load(append = false) {
  if (busy.value) return;
  busy.value = true;
  version++;
  error.value = "";
  if (!append) {
    items.value = [];
    more.value = false;
    panel.value?.showModal();
  }
  try {
    const data = await get(endpoint + (append ? "?before=" + items.value[items.value.length-1].id : ""));
    items.value.push(...data.items);
    more.value = data.more;
    unread.value = data.unread;
  } catch (e) { error.value = errorMessage(e); }
  finally { busy.value = false; }
}
async function mark(message?: Message) {
  if (busy.value || !items.value.length) return;
  busy.value = true;
  version++;
  try {
    const id = message?.id ?? items.value[0].id;
    const data = await put(endpoint + "/" + id + "/read" + (message ? "" : "?through=true"));
    if (!active) return;
    unread.value = data.unread;
    if (message) {
      message.read = true;
      panel.value?.close();
      await router.push(message.path);
    } else items.value.forEach(item => item.read = true);
  } catch (e) { toast(errorMessage(e), "error"); }
  finally { busy.value = false; }
}
onMounted(() => {
  refresh();
  timer = window.setInterval(refresh, 30000);
  document.addEventListener("visibilitychange", refresh);
});
onUnmounted(() => {
  active = false;
  clearInterval(timer);
  document.removeEventListener("visibilitychange", refresh);
});
</script>

<template>
  <button class="bell" :aria-label="'消息中心，'+unread+' 条未读'" @click="load()">
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">
      <path d="M4 17c0-2 2-2 2-8a6 6 0 0 1 12 0c0 6 2 6 2 8H4ZM10 20q2 3 4 0M12 2v1"/>
    </svg>
    <span v-if="unread">{{ unread > 99 ? "99+" : unread }}</span>
  </button>
  <dialog ref="panel" aria-labelledby="inbox-heading" @click.self="panel?.close()">
    <div class="inbox-body">
      <div class="row">
        <h3 id="inbox-heading" class="grow">消息中心</h3>
        <button class="link" :disabled="busy || !items.length || !unread" @click="mark()">全部已读</button>
        <button class="btn btn-ghost btn-sm" aria-label="关闭消息中心" @click="panel?.close()">关闭</button>
      </div>
      <p v-if="error" role="alert">{{ error }} <button class="link" @click="load()">重试</button></p>
      <p v-else-if="!items.length" class="muted">{{ busy ? "正在读取…" : "暂无消息" }}</p>
      <button v-for="item in items" :key="item.id" class="entry" :class="{fresh:!item.read}" :disabled="busy" @click="mark(item)">
        <small>{{ item.read ? "已读" : "未读" }} · {{ formatDateTimeShort(item.created) }}</small>
        {{ item.title }}
      </button>
      <button v-if="more" class="btn btn-soft" :disabled="busy" @click="load(true)">加载更多</button>
    </div>
  </dialog>
</template>

<style scoped>
.bell { position:relative; display:grid; place-items:center; color:var(--gold); flex:none; width:38px; height:40px; background:transparent; border:0 }
.bell span { position:absolute; top:0; right:-3px; min-width:17px; padding:1px 4px; border-radius:12px; color:#251333; background:#ffa5bf; font:bold 11px/15px system-ui }
dialog { width:min(430px,94vw); max-height:76dvh; margin:auto; padding:0; color:#f8efdf; background:#201c43; border:1px solid var(--line); border-radius:21px; box-shadow:0 24px 90px #07031f99 }
dialog::backdrop { background:#07051bc4 }
.inbox-body { padding:18px }
.entry { display:block; width:100%; padding:14px 10px; text-align:left; border:0; border-bottom:1px solid var(--line); background:transparent; color:var(--muted) }
.entry small { display:block; font-size:12px; margin-bottom:5px }
.entry.fresh { color:#fff3da }
.fresh small { color:var(--gold) }
.entry:hover { background:#ffffff09 }
</style>
