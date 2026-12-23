<script setup lang="ts">
import Icon from "./Icon.vue";

const items = [
  { to: "/", label: "首页", icon: "home", exact: true },
  { to: "/explore", label: "探索", icon: "compass" },
  { to: "/plans", label: "计划", icon: "calendar" },
  { to: "/records", label: "记录", icon: "notebook" },
  { to: "/me", label: "我的", icon: "user" },
];
</script>

<template>
  <nav class="bottom-nav" aria-label="主导航">
    <RouterLink v-for="item in items" :key="item.to" :to="item.to" custom v-slot="{ navigate, isActive, isExactActive }">
      <a
        :href="item.to"
        :class="{ 'router-link-active': item.exact ? isExactActive : isActive }"
        :aria-current="(item.exact ? isExactActive : isActive) ? 'page' : undefined"
        @click.prevent="navigate"
      >
        <span class="nav-icon"><Icon :name="item.icon" :size="22" :stroke-width="1.6" /></span>
        <span class="nav-label">{{ item.label }}</span>
      </a>
    </RouterLink>
  </nav>
</template>
