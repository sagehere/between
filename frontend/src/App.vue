<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { openAssistant, store } from "./store";
import BottomNav from "./components/BottomNav.vue";
import AssistantPanel from "./components/AssistantPanel.vue";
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
    <header class="topbar">
      <div class="topbar-inner">
        <RouterLink :to="store.space ? `/s/${store.spaceId}/home` : '/account'" class="brand" aria-label="之间 · 返回首页">
          <span class="brand-name">之间</span>
          <span class="brand-sub">Between</span>
        </RouterLink>
        <BottomNav v-if="store.space" />
        <div v-if="store.space" class="top-space">
          <select :value="store.spaceId" aria-label="切换、创建或加入空间" @change="switchSpace">
            <option v-for="item in store.spaces" :key="item.id" :value="item.id">{{ item.name }}</option>
            <option value="create">＋ 创建空间</option>
            <option value="join">加入空间</option>
            <option value="spaces">我的空间</option>
          </select>
          <RouterLink :to="`/s/${store.spaceId}/settings`" class="top-link">空间</RouterLink>
        </div>
        <button v-if="store.space" class="assistant-button" type="button" aria-label="打开之间助手" title="之间助手" @click="openAssistant">
          <Icon name="sparkle" :size="22" />
        </button>
        <RouterLink :to="store.space ? `/s/${store.spaceId}/me` : '/account'" class="user-chip" aria-label="打开我的">
          <span class="avatar-sm">{{ initial }}</span>
          <span class="user-chip-name">{{ store.user.display_name }}</span>
        </RouterLink>
        <RouterLink to="/account" class="top-account-link">账号</RouterLink>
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
.top-link, .top-account-link {
  color: var(--muted); font-size: 12px; white-space: nowrap; padding: 5px 6px; border-radius: 8px;
}
.top-link:hover, .top-account-link:hover { color: var(--gold); }
@media (max-width: 560px) {
  .top-space select { max-width: 82px; }
  .top-link, .top-account-link, .user-chip-name { display: none; }
  .top-space { margin-left: 0; }
  .topbar-inner { gap: 5px; }
}
@media (max-width: 1050px) {
  .brand-sub, .user-chip-name { display: none; }
}
</style>
