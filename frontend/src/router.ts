import { createRouter, createWebHistory } from "vue-router";
import type { RouteRecordRaw } from "vue-router";
import { bootstrap, ensureSpace, store } from "./store";

const Empty = { render: () => null };

const routes: RouteRecordRaw[] = [
  { path: "/welcome", name: "welcome", component: () => import("./views/WelcomeView.vue"), meta: { public: true } },
  { path: "/join/:token", name: "invite", component: () => import("./views/InviteView.vue"), meta: { public: true } },
  { path: "/privacy", name: "privacy", component: () => import("./views/PrivacyView.vue") },
  { path: "/account", name: "account", component: () => import("./views/AccountView.vue") },
  { path: "/admin", name: "admin", component: () => import("./views/AdminView.vue"), meta: { admin: true } },
  { path: "/s/:spaceId", redirect: { name: "home" } },
  { path: "/s/:spaceId/home", name: "home", component: () => import("./views/HomeView.vue") },
  { path: "/s/:spaceId/explore", name: "explore", component: () => import("./views/ExploreView.vue") },
  { path: "/s/:spaceId/lessons/:id", name: "lesson", component: () => import("./views/LessonView.vue") },
  { path: "/s/:spaceId/plans", name: "plans", component: () => import("./views/PlansView.vue") },
  { path: "/s/:spaceId/plans/new", name: "plan-new", component: () => import("./views/PlanEditView.vue") },
  { path: "/s/:spaceId/plans/:id/edit", name: "plan-edit", component: () => import("./views/PlanEditView.vue") },
  { path: "/s/:spaceId/plans/:id", name: "plan-detail", component: () => import("./views/PlanDetailView.vue") },
  { path: "/s/:spaceId/records", name: "records", component: () => import("./views/RecordsView.vue") },
  { path: "/s/:spaceId/guides", name: "guides", component: () => import("./views/GuidesView.vue") },
  { path: "/s/:spaceId/me", name: "me", component: () => import("./views/MeView.vue") },
  { path: "/s/:spaceId/settings", name: "space-settings", component: () => import("./views/SpaceSettingsView.vue") },
  { path: "/s/:spaceId/library", name: "space-library", component: () => import("./views/LibraryView.vue"), meta: { owner: true } },
  { path: "/:pathMatch(.*)*", name: "legacy", component: Empty },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior(to, from, savedPosition) {
    if (to.path==="/account" && ["#create","#join","#spaces"].includes(to.hash)) return {el:to.hash,top:85};
    if (savedPosition) return savedPosition;
    if (to.path === from.path) return;
    return { top: 0 };
  },
});

router.beforeEach(async (to) => {
  await bootstrap();
  if (store.user?.purge_at && to.path !== "/privacy") return "/privacy";
  if (to.path === "/" && store.user) {
    return store.spaceId ? `/s/${store.spaceId}/home` : "/account";
  }
  const publicPage = to.meta.public === true;
  if (!publicPage && !store.user) {
    return { path: "/welcome", query: to.fullPath && to.fullPath !== "/" ? { redirect: to.fullPath } : {} };
  }
  if (to.name === "welcome" && store.user) {
    return store.spaceId ? `/s/${store.spaceId}/home` : "/account";
  }
  if (to.meta.admin === true) {
    if (!store.user?.is_admin) return store.spaceId ? `/s/${store.spaceId}/me` : "/account";
    return true;
  }
  if (publicPage) return true;
  if (to.name === "account") return true;

  if (to.name === "legacy") {
    if (!store.spaceId) return "/account";
    // Accept old unscoped links only when the corresponding space page exists.
    const path = `/s/${store.spaceId}${to.path}`;
    if (router.resolve(path).name === "legacy") return "/account";
    return { path, query: to.query, hash: to.hash, replace: true };
  }
  if (to.params.spaceId) {
    const id = Number(to.params.spaceId);
    if (!Number.isInteger(id) || id < 1) return "/account";
    if (!(await ensureSpace(id))) return "/account";
    if (to.meta.owner === true && !store.space?.is_owner) return `/s/${id}/home`;
  }
  return true;
});

export default router;
