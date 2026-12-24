<script setup lang="ts">
import { computed } from "vue";
import Icon from "./Icon.vue";
import { store } from "../store";

const items = computed(() => {
  const base = store.spaceId ? `/s/${store.spaceId}` : "/account";
  return [
    { to: store.spaceId ? `${base}/home` : base, label: "首页", icon: "home", exact: true },
    { to: `${base}/explore`, label: "探索", icon: "compass" },
    { to: `${base}/plans`, label: "计划", icon: "calendar" },
    { to: `${base}/records`, label: "记录", icon: "notebook" },
    { to: `${base}/me`, label: "我的", icon: "user" },
  ];
});
</script>

<template>
  <nav class="bottom-nav" aria-label="主导航">
    <RouterLink v-for="item in items" :key="item.to" :to="item.to" custom v-slot="{ navigate, isActive, isExactActive }">
      <a
        :href="item.to"
        :class="{ 'router-link-active': item.exact ? isExactActive : isActive }"
        :aria-current="(item.exact ? isExactActive : isActive) ? 'page' : undefined"
        @click="navigate"
      >
        <span class="nav-icon"><Icon :name="item.icon" :size="22" :stroke-width="1.6" /></span>
        <span class="nav-label">{{ item.label }}</span>
      </a>
    </RouterLink>
  </nav>
</template>
