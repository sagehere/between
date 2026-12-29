// Browser smoke for multi-space, invitation and multi-participant plans.
// Run against a fresh local database with the built frontend served by FastAPI.
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

const base = process.env.BASE_URL || "http://127.0.0.1:8010";
const chromePath = process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const outDir = process.env.OUT_DIR || path.resolve(process.cwd(), ".testdata/spaces-e2e");
fs.mkdirSync(outDir, { recursive: true });
const problems = [];

function attach(page, label) {
  page.on("pageerror", (err) => problems.push(`[${label}] pageerror: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    const text = msg.text();
    if (!text.includes("Failed to load resource")) problems.push(`[${label}] console: ${text}`);
  });
  page.on("response", (response) => {
    if (response.status() < 400) return;
    const routePath = new URL(response.url()).pathname;
    if (response.status() === 401 && routePath === "/api/auth/me") return;
    problems.push(`[${label}] HTTP ${response.status()} ${routePath}`);
  });
  page.on("dialog", (dialog) => dialog.accept());
}

async function shot(page, name) {
  await page.screenshot({ path: path.join(outDir, name), fullPage: false });
}

async function createAccount(context, label) {
  const page = await context.newPage();
  attach(page, label);
  await page.goto(`${base}/welcome`, { waitUntil: "networkidle" });
  await page.locator('.auth-form input[autocomplete="nickname"]').fill(label === "alice" ? "小月" : label === "bob" ? "阿川" : "小岚");
  await page.locator('.auth-form input[autocomplete="username"]').fill(label);
  await page.locator('.auth-form input[type="password"]').fill(`${label}pass12345`);
  await page.getByRole("button", { name: "创建我们的私密空间" }).click();
  await page.waitForURL(/\/s\/\d+\/home$/);
  return page;
}

async function inviteLink(page, spaceId) {
  await page.goto(`${base}/s/${spaceId}/settings`, { waitUntil: "networkidle" });
  const summary = page.locator("summary").filter({ hasText: "邀请成员" });
  await summary.waitFor();
  if (!await summary.evaluate(el => el.parentElement.open)) await summary.click();
  await page.getByRole("button", { name: "生成邀请链接" }).click();
  const link = page.locator(".invite-result code");
  await link.waitFor();
  return (await link.innerText()).trim();
}

async function registerViaInvite(context, url, username) {
  const page = await context.newPage();
  attach(page, username);
  await page.goto(url, { waitUntil: "networkidle" });
  await page.locator(".invite-card h1").waitFor();
  await page.locator(".auth-form input").nth(0).fill(username === "bob" ? "阿川" : "小岚");
  await page.locator(".auth-form input").nth(1).fill(username);
  await page.locator(".auth-form input").nth(2).fill(`${username}pass12345`);
  await page.getByRole("button", { name: "创建账号并加入" }).click();
  await page.waitForURL(/\/s\/\d+\/home$/);
  return page;
}

const browser = await chromium.launch({
  executablePath: chromePath, headless: true,
  args: ["--no-sandbox", "--disable-gpu"],
});
try {
  const aliceContext = await browser.newContext({
    viewport: { width: 1280, height: 900 }, locale: "zh-CN", timezoneId: "Asia/Shanghai",
  });
  const alice = await createAccount(aliceContext, "alice");
  const spaceId = Number(new URL(alice.url()).pathname.split("/")[2]);
  await alice.locator(".hero-title").waitFor();
  await shot(alice, "01-home.png");
  const spaceRoot = `/s/${spaceId}`;
  const quickLinks = await alice.locator(".quick a").evaluateAll(links => links.map(link => link.pathname));
  if (quickLinks.length !== 3 || quickLinks.some(path => !path.startsWith(spaceRoot + "/"))) {
    throw Error("首页快捷链接缺少当前空间");
  }
  await alice.goto(base + spaceRoot);
  await alice.waitForURL(base + spaceRoot + "/home");
  await alice.locator(".hero-title").waitFor();
  await alice.goto(base + spaceRoot + "/missing-page");
  await alice.waitForURL(base + "/account");
  await alice.locator("#spaces").waitFor();
  await alice.setViewportSize({width:390, height:844});
  await alice.goto(`${base}/s/${spaceId}/explore?tab=courses`);
  await alice.locator(".chip-scroll.mt-12 button").nth(1).click();
  const titles = await alice.locator(".lesson-card-title").allTextContents();
  await alice.locator(".lesson-card").first().click();
  await alice.locator(".steps button:disabled").waitFor();
  await alice.locator(".steps a").filter({hasText:"下节课"}).click();
  await alice.locator(".lesson-title").filter({hasText:titles[1]}).waitFor();
  await alice.locator(".steps .link").click();
  await alice.locator(".lesson-card").first().waitFor();
  if (await alice.locator(".lesson-card").count() !== titles.length) throw Error("分类未保留");
  await alice.getByRole("tab", {name:"偏好与创意"}).click();
  const card = alice.locator(".swipe-card");
  await card.waitFor();
  const topic = await alice.locator(".swipe-title").innerText();
  await card.locator(".guide-entry").click();
  await alice.waitForURL(url => url.pathname === `/s/${spaceId}/guides` && url.searchParams.get("target_kind") === "topic");
  await alice.locator(".guide-form .privacy-box pre").waitFor();
  if (await alice.getByLabel("选择具体主题或玩法").locator("option:checked").innerText() !== topic) {
    throw Error("玩法指导未选中原主题");
  }
  await alice.goBack();
  await card.waitFor();
  let writes = 0;
  alice.on("request", req => {
    if (req.method() === "PUT" && req.url().includes("/preferences/")) writes++;
  });
  await card.dispatchEvent("pointerdown", {clientX:100,clientY:100});
  await card.dispatchEvent("pointermove", {clientX:240,clientY:100});
  await card.dispatchEvent("pointerup");
  await alice.keyboard.press("ArrowUp");
  await alice.locator(".choice-btn.curious").click();
  if (writes) throw Error("意外提交偏好");
  await alice.locator(".save-pref").click();
  await alice.locator(".swipe-title").filter({hasText:topic}).waitFor({state:"hidden"});
  await alice.getByRole("button",{name:"全部偏好"}).click();
  await alice.locator(".pref-list input").fill(topic);
  await alice.locator(".pref-list button").filter({hasText:"可以了解"}).first().click();
  await alice.locator(".choice-btn.not_now").click();
  await alice.locator(".save-pref").click();
  await alice.locator(".swipe-current").filter({hasText:"暂不考虑"}).waitFor();
  if (writes !== 2) throw Error("偏好写入次数异常");
  await alice.reload();
  await alice.getByRole("button",{name:"全部偏好"}).click();
  await alice.locator(".pref-list button").filter({hasText:topic}).filter({hasText:"暂不考虑"}).first().waitFor();
  await alice.setViewportSize({width:1280, height:900});


  // Raise the cap and invite Bob through the account-creation path.
  await alice.goto(`${base}/s/${spaceId}/settings`, { waitUntil: "networkidle" });
  await alice.locator("summary").filter({ hasText: "基本信息" }).click();
  await alice.locator('.settings-form input[type="number"]').fill("3");
  await alice.locator(".settings-form").getByRole("button", { name: "保存" }).click();
  await alice.waitForTimeout(200);
  const bobInvite = await inviteLink(alice, spaceId);
  const bobContext = await browser.newContext({
    viewport: { width: 1280, height: 900 }, locale: "zh-CN", timezoneId: "Asia/Shanghai",
  });
  const bob = await registerViaInvite(bobContext, bobInvite, "bob");
  await bob.locator(".hero-title").waitFor();
  await shot(bob, "02-bob-home.png");

  await alice.goto(base + "/admin");
  await alice.getByRole("button", { name: "AI 服务", exact: true }).click();
  await alice.getByLabel("配置来源").selectOption("admin");
  await alice.locator(".ai-config input[type=url]").fill("https://example.invalid/v1");
  await alice.route("**/api/admin/ai-config/models", route => route.fulfill({ json: { models: ["offline-test", "other"] } }));
  await alice.getByRole("button", { name: "拉取模型列表" }).click();
  await alice.getByLabel("可用模型").selectOption("offline-test");
  if (await alice.getByLabel("模型 ID").inputValue() !== "offline-test") throw new Error("model selection failed");
  await alice.unroute("**/api/admin/ai-config/models");
  await alice.getByRole("button", { name: "保存配置" }).click();
  await alice.locator(".ai-config .tag").filter({ hasText: "offline-test" }).waitFor();
  await alice.getByLabel("配置来源").selectOption("off");
  await alice.getByRole("button", { name: "保存配置" }).click();
  await alice.locator(".ai-config").getByText("已停用").waitFor();

  // Both members explicitly choose the first topic, then see the common match.
  for (const [page, name] of [[alice, "alice"], [bob, "bob"]]) {
    await page.goto(`${base}/s/${spaceId}/explore?tab=preferences`, { waitUntil: "networkidle" });
    await page.locator(".swipe-card").waitFor();
    if (name === "alice") {
      await page.getByRole("button", {name:"上一张"}).click();
      await page.locator(".swipe-title").filter({hasText:topic}).waitFor();
      await page.getByLabel("空间笔记正文").fill("一起讨论第一张卡");
      await page.getByRole("button", { name: "发布笔记" }).click();
    }
    await page.getByText("一起讨论第一张卡", { exact: true }).waitFor();
    await page.getByText("相关创意", { exact: true }).waitFor();
    await page.locator(".choice-btn.interested").click();
    await page.locator(".save-pref").click();
    await page.locator(".save-pref:disabled").waitFor();
    await page.waitForTimeout(350);
    console.log(`${name} answered first preference`);
  }
  await alice.goto(`${base}/s/${spaceId}/explore?tab=matches`, { waitUntil: "networkidle" });
  await alice.locator(".match-card").first().waitFor();
  await shot(alice, "03-match.png");

  await alice.goto(base + "/s/" + spaceId + "/explore?tab=courses");
  await alice.locator(".lesson-grid a").first().click();
  await alice.getByLabel("空间笔记正文").fill("课程补充");
  await alice.getByRole("button", { name: "发布笔记" }).click();
  await alice.getByText("课程补充", { exact: true }).waitFor();
  const lessonURL = alice.url();
  await alice.goto(base + "/s/" + spaceId + "/settings");
  await alice.getByText("重置空间共享内容", { exact: true }).click();
  await alice.getByLabel("课程笔记", { exact: true }).check();
  await alice.getByRole("button", { name: "重置所选内容" }).click();
  await alice.getByText("已重置所选共享内容").waitFor();
  await alice.goto(lessonURL, { waitUntil: "networkidle" });
  if (await alice.getByText("课程补充", { exact: true }).count()) throw new Error("reset failed");

  // A third member is visible to both existing members and included in a new plan.
  const carolInvite = await inviteLink(alice, spaceId);
  const carolContext = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
    locale: "zh-CN", timezoneId: "Asia/Shanghai",
  });
  const carol = await registerViaInvite(carolContext, carolInvite, "carol");
  await carol.locator(".hero-title").waitFor();
  if (await carol.locator(".topbar .user-chip").isVisible()) throw new Error("duplicate mobile avatar");
  await carol.locator(".top-space select").waitFor();
  await carol.locator(".toast-item").first().waitFor({ state: "hidden" });
  await shot(carol, "mobile-space.png");
  await carol.setViewportSize({width:320, height:720});
  await carol.locator(".top-space select").evaluate(el => el.selectedOptions[0].textContent = "这是一个特别长的空间名称用来检查手机显示效果");
  if (await carol.locator(".topbar").evaluate(el => el.scrollWidth > el.clientWidth)) throw new Error("header overflow");
  await shot(carol, "mobile-long-name.png");
  await carol.setViewportSize({width:390, height:844});
  await alice.goto(`${base}/s/${spaceId}/plans/new`, { waitUntil: "networkidle" });
  await alice.locator(".plan-form").waitFor();
  await alice.locator('.plan-form input[type="text"]').first().fill("三个人的新计划");
  const boxes = alice.locator(".participant-options input[type=checkbox]");
  if ((await boxes.count()) !== 3) throw new Error("participant selector should list all three members");
  await alice.locator(".plan-form").getByRole("button", { name: "保存计划，等待参与者确认" }).click();
  await alice.waitForURL(/\/s\/\d+\/plans\/p_/);
  await alice.getByRole("heading", { name: "三个人的新计划" }).first().waitFor();
  const planUrl = alice.url();
  await bob.goto(planUrl, { waitUntil: "networkidle" });
  await bob.getByRole("heading", { name: "三个人的新计划" }).first().waitFor();
  await bob.getByText("小月").first().waitFor();
  await shot(alice, "04-plan-three-members.png");

  const apiPlan = planUrl.replace("/s/", "/api/spaces/");
  for (const round of [1, 2]) {
    for (const page of [alice, bob, carol]) {
      const response = await page.request.post(apiPlan + "/confirmations", { data: { round, version: 1 } });
      if (!response.ok()) throw new Error(await response.text());
    }
  }
  for (const action of ["start", "end"]) {
    const response = await alice.request.post(apiPlan + "/" + action);
    if (!response.ok()) throw new Error(await response.text());
  }
  for (const page of [bob, carol]) {
    await page.goto(planUrl);
    await page.getByText("开始填写复盘").click();
    for (const row of await page.locator(".scale-row").all()) await row.locator("button").first().click();
    await page.locator(".share-toggle").first().click();
    await page.getByText("提交我的复盘").click();
    await page.getByText("保存分享修改").waitFor();
  }
  await alice.reload();
  const names = alice.locator(".shared-label strong");
  for (const name of ["阿川", "小岚"]) await names.filter({hasText:name}).waitFor();
  const stale = await bob.context().newPage();
  await stale.goto(planUrl);
  await stale.locator(".review-field textarea").first().fill("只保留在本页");
  await bob.locator(".share-toggle").first().click();
  await bob.getByText("保存分享修改").click();
  await bob.getByText("已保存，分享设置立即生效。").waitFor();
  await stale.getByText("保存分享修改").click();
  await stale.locator(".review-error").filter({hasText:"其他页面"}).waitFor();
  if (await stale.locator(".share-toggle input").first().isChecked() ||
      !(await stale.getByLabel("冲突前的回答").inputValue()).includes("只保留在本页"))
    throw new Error("review conflict did not preserve answers and refresh sharing");
  await stale.close();
  await alice.reload();
  await names.filter({hasText:"小岚"}).waitFor();
  if (await names.count() !== 1) throw new Error("withdrawn answer returned");

  // The guide page is usable without AI; it shows the exact target text before sending.
  await alice.goto(`${base}/s/${spaceId}/guides`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: "生成新指导" }).click();
  await alice.locator(".target-row select").nth(1).selectOption({ index: 1 });
  await alice.getByRole("button", { name: "查看将发送的内容" }).click();
  await alice.locator(".privacy-box").waitFor();
  await shot(alice, "05-guide-preview.png");

  // The owner can open the management library; ordinary members cannot.
  await alice.goto(`${base}/s/${spaceId}/library`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "偏好与创意" }).waitFor();
  const libraryStatus = await bobContext.request.get(`${base}/api/spaces/${spaceId}/library`);
  if (libraryStatus.status() !== 403) throw new Error(`member library access should be 403, got ${libraryStatus.status()}`);
  await alice.goto(`${base}/account`, { waitUntil: "networkidle" });
  await alice.getByText("消息推送").first().waitFor();
  if (await alice.locator("#create[open], #join[open], #push[open]").count())
    throw new Error("Account settings should initially be collapsed");
  await shot(alice, "06-account.png");
  await alice.goto(base + "/s/" + spaceId + "/me");
  await alice.locator("#ai-consent:not([open])").waitFor();
  await alice.locator(".profile-links a[href='/account#push']").click();
  await alice.locator("#push[open]").waitFor();
  await alice.goto(base + "/s/" + spaceId + "/me?section=ai");
  await alice.locator("#ai-consent[open]").waitFor();
  await alice.goto(base + "/admin");
  await alice.getByRole("button", { name: "推送配置" }).click();
  await alice.getByRole("heading", { name: "Telegram" }).waitFor();
  await alice.goto(base + "/s/" + spaceId + "/settings");
  const policy = alice.locator("details").filter({hasText:"空间推送权限"});
  await policy.locator("summary").click();
  await policy.locator("select").selectOption("2");
  await policy.getByRole("button", {name:"保存空间范围"}).click();
  await alice.getByText("空间推送范围已保存").first().waitFor();
  const notifications = alice.locator("details").filter({ hasText: "我的通知" });
  await notifications.locator("summary").click();
  await notifications.locator(".notify-list").nth(1).locator("input").first().check();
  await notifications.locator("select").nth(1).selectOption("2");
  await notifications.getByRole("button", { name: "保存我的通知选择" }).click();
  await alice.getByText("通知偏好已保存").first().waitFor();
  await alice.reload();
  await notifications.locator("summary").click();
  await notifications.getByRole("heading", { name: "Telegram" }).waitFor();
  if (await notifications.locator("select").nth(1).inputValue() !== "2" ||
      await notifications.locator("select").first().inputValue() !== "0")
    throw new Error("notification detail levels did not persist independently");
  if (await notifications.locator(".notify-list input:checked").count() !== 1)
    throw new Error("channel preferences did not persist independently");
  await alice.goto(base + "/s/" + spaceId + "/home");
  await alice.locator(".quick a").first().click();
  await alice.locator(".composer[contenteditable=true]").fill("一起看海");
  await alice.locator(".photo-picker").setInputFiles(path.join(outDir, "01-home.png"));
  await alice.getByPlaceholder("图片说明").fill("海边");
  for (const name of ["插入正文", "保存日记", "分享整篇"]) {
    await alice.getByRole("button", { name, exact: true }).click();
  }
  await alice.locator(".preview-modal").getByText(/推送到外部平台/).waitFor();
  await alice.locator(".preview-modal input[type=checkbox]").first().check();
  await alice.getByRole("button", { name: "确认分享" }).click();
  await alice.locator(".diary-shared-section > summary").click();
  await alice.locator(".diary-shared-item").first().waitFor();

  await bob.goto(base + "/s/" + spaceId + "/records?tab=timeline");
  const snapshot = bob.locator(".type-snapshot").filter({ hasText: "一起看海" });
  await snapshot.locator("img").first().evaluate(img => img.decode());
  await snapshot.locator("summary").click();
  await snapshot.getByPlaceholder("写下评论…").fill("下次再去");
  await snapshot.getByRole("button", { name: "发送" }).click();
  await snapshot.getByText("下次再去").waitFor();
  await alice.locator(".diary-shared-item summary").first().click();
  await alice.locator(".message").getByText("下次再去").waitFor();
  const bell = alice.getByRole("button", {name:/消息中心，/});
  await bell.click();
  await alice.locator("dialog .entry.fresh").filter({hasText:"你的日记收到新评论"}).first().click();
  await alice.locator(".type-snapshot .message.target").getByText("下次再去").waitFor();
  await bell.click();
  await alice.locator("dialog .entry").first().waitFor();
  const markAll = alice.getByRole("button", {name:"全部已读"});
  if (await markAll.isEnabled()) await markAll.click();
  await alice.getByRole("button", {name:"关闭消息中心"}).click();
  await alice.getByRole("button", {name:"消息中心，0 条未读"}).waitFor();
  await alice.goto(base + "/admin");
  const checks = alice.locator(".admin-row input[type=checkbox]");
  await checks.first().check();
  await checks.nth(1).check();
  await alice.getByRole("button", {name:"批量隐藏"}).click();
  await alice.getByText("已处理 2 项").first().waitFor();
  await checks.first().check();
  await checks.nth(1).check();
  await alice.getByRole("button", {name:"批量显示"}).click();
  const login = await browser.newPage({viewport:{width:390,height:844}});
  await login.goto(base+"/explore?tab=preferences#cards");
  await login.getByRole("button",{name:"进入空间"}).waitFor();
  if (await login.locator(".auth-tabs").count()) throw new Error("duplicate login tab");
  await login.getByPlaceholder("字母", {exact:false}).fill("alice");
  await login.locator('input[type=password]').fill("alicepass12345");
  await login.locator('input[type=password]').press("Enter");
  await login.waitForURL(/\/s\/\d+\/explore\?tab=preferences#cards$/);
  await login.locator(".swipe-card").waitFor();
  await login.close();
  await bob.locator(".top-space select").selectOption("join");
  await bob.locator("#join input").first().waitFor();
  console.log("spaces browser smoke passed");
} finally {
  await browser.close();
}

if (problems.length) {
  console.error("Browser smoke recorded problems:");
  for (const issue of problems) console.error(" -", issue);
  process.exitCode = 1;
} else {
  console.log("browser errors: none");
}
