<script setup lang="ts">
import { store } from "../store";
</script>

<template>
  <Teleport to="body">
    <div class="toast-host" aria-live="polite">
      <TransitionGroup name="toast-list">
        <div v-for="item in store.toasts" :key="item.id" class="toast-item" :class="item.kind">
          {{ item.text }}
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-list-enter-active, .toast-list-leave-active { transition: all 0.25s ease; }
.toast-list-leave-to { opacity: 0; transform: translateY(-8px); }
</style>
