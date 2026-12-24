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
  const id = Number((event.target as HTMLSelectElement).value);
  if (id && id !== store.spaceId) router.push(`/s/${id}/home`);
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
        <div v-if="store.space" class="top-space">
          <select :value="store.spaceId" aria-label="切换空间" @change="switchSpace">
            <option v-for="item in store.spaces" :key="item.id" :value="item.id">{{ item.name }}</option>
          </select>
          <RouterLink :to="`/s/${store.spaceId}/settings`" class="top-link">空间</RouterLink>
        </div>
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

    <button
      v-if="store.space && !store.assistantOpen"
      class="assistant-fab"
      type="button"
      aria-label="打开之间助手"
      title="之间助手"
      @click="openAssistant"
    >
      <span class="fab-halo"></span>
      <Icon name="sparkle" :size="27" :stroke-width="1.5" />
    </button>

    <BottomNav v-if="store.space" />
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

.assistant-fab {
  position: fixed;
  z-index: 46;
  right: max(18px, calc((100vw - 820px) / 2 - 74px));
  bottom: calc(84px + env(safe-area-inset-bottom));
  width: 58px;
  height: 58px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  color: #2b1b12;
  background: radial-gradient(circle at 32% 26%, #fff8dc 0%, #ffe1a0 22%, #f2c06d 52%, #b77b3b 100%);
  box-shadow:
    0 0 0 1px rgba(255, 235, 190, 0.7),
    0 10px 28px rgba(3, 3, 16, 0.55),
    0 0 34px rgba(245, 194, 100, 0.55),
    inset 0 1px 3px rgba(255, 255, 255, 0.65);
  transition: transform 0.2s ease, box-shadow 0.25s ease;
}

.top-space { display: flex; align-items: center; gap: 8px; margin-left: auto; min-width: 0; }
.top-space select {
  max-width: 130px; padding: 5px 24px 5px 9px; border-radius: 999px; color: #f5e8cf;
  background: rgba(13, 12, 35, .72); border: 1px solid var(--line); font-size: 12px;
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
.assistant-fab:hover {
  transform: translateY(-2px) scale(1.04);
  box-shadow:
    0 0 0 1px rgba(255, 240, 200, 0.85),
    0 14px 34px rgba(3, 3, 16, 0.6),
    0 0 48px rgba(245, 194, 100, 0.75),
    inset 0 1px 3px rgba(255, 255, 255, 0.65);
}
.assistant-fab:active { transform: scale(0.96); }
.fab-halo {
  position: absolute;
  inset: -8px;
  border-radius: 50%;
  border: 1px solid rgba(245, 206, 134, 0.28);
  animation: fab-pulse 3.6s ease-in-out infinite;
  pointer-events: none;
}
@keyframes fab-pulse {
  0%, 100% { transform: scale(0.92); opacity: 0.25; }
  50% { transform: scale(1.12); opacity: 0.7; }
}
@media (min-width: 760px) {
  .assistant-fab { bottom: 104px; width: 60px; height: 60px; }
}
</style>
