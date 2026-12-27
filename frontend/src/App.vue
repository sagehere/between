<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { openAssistant, store } from "./store";
import BottomNav from "./components/BottomNav.vue";
import AssistantPanel from "./components/AssistantPanel.vue";
import Inbox from "./components/Inbox.vue";
import ToastHost from "./components/ToastHost.vue";
import Icon from "./components/Icon.vue";

const route = useRoute();
const router = useRouter();
const shell = computed(() => !!store.user && route.meta.public !== true);
const initial = computed(() => (store.user?.display_name || "月").slice(0, 1));
const viewKey = computed(() =>
  `${store.spaceId || 0}:${route.name === "explore" || route.name === "records" ? String(route.name) : route.fullPath}`,
);

function switchSpace(event: Event) {
  const select=event.target as HTMLSelectElement;
  const value=select.value;
  select.value=String(store.spaceId);
  if(value==="create"||value==="join"||value==="spaces") router.push("/account#"+value);
  else if(value==="settings") router.push("/s/"+store.spaceId+"/settings");
  else if(Number(value)!==store.spaceId) router.push("/s/"+Number(value)+"/home");
}
</script>

<template>
  <div v-if="!store.loaded" class="boot-screen">
    <div class="boot-mark">之间</div>
    <div class="boot-sub">BETWEEN</div>
    <div class="spinner"></div>
  </div>

  <div v-else-if="shell" class="app-shell">
    <header class="topbar" :class="{ 'in-space': store.space }">
      <div class="topbar-inner">
        <RouterLink :to="store.space ? `/s/${store.spaceId}/home` : '/account'" class="brand" aria-label="之间 · 返回首页">
          <span class="brand-name">之间</span>
          <span class="brand-sub">Between</span>
        </RouterLink>
        <BottomNav v-if="store.space" />
        <div v-if="store.space" class="top-space">
          <select :value="store.spaceId" aria-label="切换、创建或加入空间" @change="switchSpace">
            <option v-for="item in store.spaces" :key="item.id" :value="item.id">{{ item.name }}</option>
            <option value="settings">当前空间设置</option>
            <option value="create">＋ 创建空间</option>
            <option value="join">加入空间</option>
            <option value="spaces">我的空间</option>
          </select>
        </div>
        <button v-if="store.space" class="assistant-button" type="button" aria-label="打开之间助手" title="之间助手" @click="openAssistant">
          <Icon name="sparkle" :size="22" />
        </button>
        <Inbox v-if="store.space && store.spaceId" :space="store.spaceId" :key="store.spaceId" />
        <RouterLink :to="store.space ? `/s/${store.spaceId}/me` : '/account'" class="user-chip" aria-label="打开我的">
          <span class="avatar-sm">{{ initial }}</span>
          <span class="user-chip-name">{{ store.user.display_name }}</span>
        </RouterLink>
      </div>
    </header>

    <main class="app-main">
      <RouterView v-slot="{ Component }">
        <Transition name="page" mode="out-in">
          <component :is="Component" :key="viewKey" />
        </Transition>
      </RouterView>
    </main>

    <AssistantPanel v-if="store.space" :key="store.spaceId" />
  </div>

  <RouterView v-else />

  <ToastHost />
</template>

<style scoped>
.boot-screen {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
}
.boot-mark {
  font-family: var(--font-serif);
  font-size: 48px;
  letter-spacing: 0.3em;
  padding-left: 0.3em;
  background: linear-gradient(135deg, #fff3d2, #f5ce86 50%, #d6aeff);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.boot-sub {
  font-family: Georgia, serif;
  letter-spacing: 0.4em;
  font-size: 11px;
  color: var(--faint);
  margin-bottom: 18px;
}

.assistant-button {
  flex: none;
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  color: var(--gold);
  background: var(--night-2);
}
.assistant-button:hover { background: var(--line); }
.top-space { display: flex; align-items: center; gap: 8px; margin-left: auto; min-width: 0; }
.top-space select {
  min-width: 0; max-width: 130px; padding: 5px 24px 5px 9px; border-radius: 999px; color: var(--gold);
  background: var(--card); border: 1px solid var(--line); font-size: 12px;
}
@media (max-width: 1050px) {
  .brand-sub, .user-chip-name { display: none; }
}
@media (min-width: 900px) {
  .top-space { margin-left: 0; }
}
@media (max-width: 899px) {
  .in-space { padding: calc(9px + env(safe-area-inset-top)) 14px 9px 18px; background: var(--night-1); }
  .in-space .brand, .in-space .user-chip { display: none; }
  .topbar-inner { gap: 3px; }
  .top-space { margin: 0 auto 0 0; position: relative; max-width: calc(100% - 100px); }
  .top-space select {
    appearance: none; width: auto; max-width: 100%; height: 44px; text-overflow: ellipsis;
    padding: 0 24px 0 0; border: none; background: transparent; color: var(--ink); font-size: 18px; font-weight: 600;
  }
  .top-space::after {
    content: ""; position: absolute; right: 6px; top: 17px; width: 7px; height: 7px;
    border: solid var(--lilac); border-width: 0 1.5px 1.5px 0; transform: rotate(45deg); pointer-events: none;
  }
  .assistant-button, .in-space :deep(.bell) { width: 44px; height: 44px; background: transparent; }
  .in-space :deep(.bell) { color: var(--ink); }
  .in-space :deep(.bell span) { background: var(--gold); right: 0; }
}
</style>
