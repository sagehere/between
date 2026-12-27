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

function legacySuffix(path: string): string | null {
  if (path === "/explore") return "explore";
  if (path === "/plans/new") return "plans/new";
  const lesson = path.match(/^\/lessons\/([^/]+)$/);
  if (lesson) return `lessons/${lesson[1]}`;
  if (path === "/plans") return "plans";
  const edit = path.match(/^\/plans\/([^/]+)\/edit$/);
  if (edit) return `plans/${edit[1]}/edit`;
  const plan = path.match(/^\/plans\/([^/]+)$/);
  if (plan) return `plans/${plan[1]}`;
  if (path === "/records") return "records";
  if (path === "/me") return "me";
  return null;
}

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

  const suffix = legacySuffix(to.path);
  if (suffix) {
    if (!store.spaceId) return "/account";
    return { path: `/s/${store.spaceId}/${suffix}`, query: to.query, hash: to.hash, replace: true };
  }
  if (to.params.spaceId) {
    const id = Number(to.params.spaceId);
    if (!Number.isInteger(id) || id < 1) return "/account";
    if (!(await ensureSpace(id))) return "/account";
  }
  return true;
});

export default router;
