import { createRouter, createWebHistory } from "vue-router";
import type { RouteRecordRaw } from "vue-router";
import { bootstrap, store } from "./store";

const routes: RouteRecordRaw[] = [
  { path: "/welcome", name: "welcome", component: () => import("./views/WelcomeView.vue"), meta: { public: true } },
  { path: "/", name: "home", component: () => import("./views/HomeView.vue") },
  { path: "/explore", name: "explore", component: () => import("./views/ExploreView.vue") },
  { path: "/lessons/:id", name: "lesson", component: () => import("./views/LessonView.vue") },
  { path: "/plans", name: "plans", component: () => import("./views/PlansView.vue") },
  { path: "/plans/new", name: "plan-new", component: () => import("./views/PlanEditView.vue") },
  { path: "/plans/:id/edit", name: "plan-edit", component: () => import("./views/PlanEditView.vue") },
  { path: "/plans/:id", name: "plan-detail", component: () => import("./views/PlanDetailView.vue") },
  { path: "/records", name: "records", component: () => import("./views/RecordsView.vue") },
  { path: "/me", name: "me", component: () => import("./views/MeView.vue") },
  { path: "/admin", name: "admin", component: () => import("./views/AdminView.vue"), meta: { admin: true } },
  { path: "/:pathMatch(.*)*", redirect: "/" },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition;
    if (to.path === from.path) return;
    return { top: 0 };
  },
});

router.beforeEach(async (to) => {
  await bootstrap();
  const isPublic = to.meta.public === true;
  if (!isPublic && !store.user) {
    return { path: "/welcome", query: to.fullPath && to.fullPath !== "/" ? { redirect: to.fullPath } : {} };
  }
  if (isPublic && store.user) return { path: "/" };
  if (to.meta.admin === true && !store.user?.is_admin) return { path: "/me" };
  return true;
});

export default router;
