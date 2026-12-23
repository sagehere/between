// Browser-level smoke test against a locally running instance.
//
// Usage (from repository root, after building frontend and starting FastAPI):
//   set BASE_URL=http://127.0.0.1:8010
//   node frontend/e2e/smoke.mjs
//
// Optional: CHROME_PATH, OUT_DIR. It expects a fresh database (no accounts).
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

const base = process.env.BASE_URL || "http://127.0.0.1:8010";
const chromePath = process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const outDir = process.env.OUT_DIR || path.resolve(process.cwd(), ".testdata/e2e-shots");
fs.mkdirSync(outDir, { recursive: true });

const problems = [];
const consoleNoise = [];

function attach(page, label) {
  page.on("response", response => {
    if (response.status() < 400) return;
    const route = new URL(response.url()).pathname;
    console.log(label, response.status(), route);
    if (response.status() === 401 && route === "/api/auth/me") return;
    if (response.status() === 503 && route.startsWith("/api/ai/")) return;
    problems.push([label, response.status(), route].join(" "));
  });
  page.on("pageerror", (err) => problems.push(`[${label}] pageerror: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const text = msg.text();
      if (text.includes("Failed to load resource")) consoleNoise.push(`[${label}] ${text}`);
      else problems.push(`[${label}] console error: ${text}`);
    }
  });
  page.on("dialog", (dialog) => dialog.accept());
}

async function shot(page, name) {
  const file = path.join(outDir, name);
  await page.screenshot({ path: file, fullPage: false });
  return file;
}

async function waitText(page, text, timeout = 8000) {
  await page.getByText(text, { exact: false }).first().waitFor({ state: "visible", timeout });
}

const browser = await chromium.launch({
  executablePath: chromePath,
  headless: true,
  args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
});

try {
  // -------- Alice: mobile --------
  const aliceCtx = await browser.newContext({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
  });
  const alice = await aliceCtx.newPage();
  attach(alice, "alice");
  await alice.goto(`${base}/welcome`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /创建我们的私密空间/ }).waitFor();
  await alice.waitForTimeout(700);
  await shot(alice, "01-welcome-mobile.png");
  if (process.env.APP_SETUP_TOKEN) {
    await alice.getByPlaceholder("部署时生成的 APP_SETUP_TOKEN").fill(process.env.APP_SETUP_TOKEN);
  }
  await alice.getByPlaceholder("例如：小月").fill("小月");
  await alice.getByPlaceholder("字母、数字或中文，2–32 位").fill("alice");
  await alice.getByPlaceholder("至少 10 位，包含字母和数字").fill("alicepass123");
  await alice.getByRole("button", { name: /创建我们的私密空间/ }).click();
  await alice.waitForURL(`${base}/`, { timeout: 12000 });
  await waitText(alice, "小月");
  await alice.locator(".assistant-fab").waitFor({ state: "visible" });
  const inviteCode = (await alice.locator(".invite-code").first().innerText()).trim();
  if (!/^MOON-[A-Z0-9]{4}-[A-Z0-9]{4}$/.test(inviteCode)) throw new Error(`bad invite code: ${inviteCode}`);
  await shot(alice, "02-home-mobile.png");
  console.log("alice setup ok, invite", inviteCode);

  // -------- Bob: desktop --------
  const bobCtx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    locale: "zh-CN",
    timezoneId: "Asia/Shanghai",
  });
  const bob = await bobCtx.newPage();
  attach(bob, "bob");
  await bob.goto(`${base}/welcome`, { waitUntil: "networkidle" });
  await bob.getByRole("tab", { name: "使用邀请码加入" }).click();
  await bob.getByPlaceholder("例如：小月").fill("阿川");
  await bob.getByPlaceholder("字母、数字或中文，2–32 位").fill("bob");
  await bob.getByPlaceholder("至少 10 位，包含字母和数字").fill("bobpass12345");
  await bob.getByPlaceholder("MOON-XXXX-XXXX").fill(inviteCode);
  await bob.getByRole("button", { name: "加入小空间" }).click();
  await bob.waitForURL(`${base}/`, { timeout: 12000 });
  await waitText(bob, "阿川");
  await bob.locator(".hero-title").waitFor({ state: "visible", timeout: 8000 });
  await bob.waitForTimeout(500);
  if ((await bob.locator(".invite-banner").count()) !== 0) throw new Error("invite banner should disappear for bob");
  await shot(bob, "03-home-desktop-bob.png");
  console.log("bob joined ok");

  // -------- explore: preferences --------
  await alice.goto(`${base}/explore?tab=preferences`, { waitUntil: "networkidle" });
  await alice.locator(".swipe-card").waitFor();
  await shot(alice, "04-preferences-mobile.png");
  const firstTopic = (await alice.locator(".swipe-title").innerText()).trim();
  await alice.locator(".choice-btn.interested").click();
  await alice.waitForTimeout(450);
  // Drag the next card to the right ("interested") to exercise pointer/swipe handling.
  const box = await alice.locator(".swipe-card").boundingBox();
  if (!box) throw new Error("no swipe card box");
  const secondTopic = (await alice.locator(".swipe-title").innerText()).trim();
  await alice.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await alice.mouse.down();
  await alice.mouse.move(box.x + box.width / 2 + 40, box.y + box.height / 2, { steps: 3 });
  await alice.mouse.move(box.x + box.width / 2 + 130, box.y + box.height / 2, { steps: 6 });
  await alice.mouse.up();
  await alice.waitForTimeout(500);
  const progressAfterSwipe = await alice.locator(".prefs-status .gold").innerText();
  console.log("preferences answered (button + swipe):", firstTopic, "/", secondTopic, "progress", progressAfterSwipe);
  if (!progressAfterSwipe.trim().startsWith("2")) throw new Error(`swipe did not save second answer: ${progressAfterSwipe}`);

  const beforeSkip = await alice.locator(".swipe-title").innerText();
  await alice.keyboard.press("ArrowDown");
  if (await alice.locator(".swipe-title").innerText() === beforeSkip) throw new Error("skip did not advance");
  if (await alice.locator(".prefs-status .gold").innerText() !== progressAfterSwipe) throw new Error("skip saved an answer");

  // Bob answers t001 via button (he is on the first unanswered card = t001).
  await bob.goto(`${base}/explore?tab=preferences`, { waitUntil: "networkidle" });
  await bob.locator(".swipe-card").waitFor();
  const bobFirst = (await bob.locator(".swipe-title").innerText()).trim();
  if (bobFirst !== firstTopic) throw new Error(`bob first topic mismatch: ${bobFirst} vs ${firstTopic}`);
  await bob.locator(".choice-btn.interested").click();
  await bob.waitForTimeout(450);
  await shot(bob, "05-preferences-desktop.png");

  // Shared matches: Alice interested + Bob interested on t001 -> creative level.
  await alice.goto(`${base}/explore?tab=matches`, { waitUntil: "networkidle" });
  await alice.locator(".match-card").first().waitFor();
  const matchText = await alice.locator(".match-card").first().innerText();
  if (!matchText.includes("可以一起探索创意") || !matchText.includes("可以探索的创意")) {
    throw new Error("expected creative-level match for t001, got: " + matchText.slice(0, 200));
  }
  await shot(alice, "06-matches-mobile.png");
  console.log("shared creative match visible");

  // -------- plan via UI --------
  await alice.getByRole("link", { name: /用这个主题新建计划/ }).first().click();
  await alice.waitForURL(/\/plans\/new/);
  await alice.getByPlaceholder("例如：周六的温柔探索").fill("月色下的第一次探索");
  await alice.getByPlaceholder(/想怎样开始/).fill("先喝茶聊天，再一起尝试低强度的灯光与感官体验。");
  await alice.locator('input[type="datetime-local"]').fill("2030-01-05T20:00");
  await alice.getByPlaceholder("搜索创意标题、类别或标签…").fill("月光暖灯夜");
  await alice.locator(".activity-option").filter({ hasText: "月光暖灯夜" }).click();
  await alice.getByPlaceholder(/例如：\s*红灯或/).fill("红灯或「停」立即停止，不需要理由\n不触碰颈部\n任何一方不舒服就回到拥抱");
  await alice.getByPlaceholder("准备温水\n放好毛毯\n确认安全词与暂停信号").fill("准备温水\n放好毛毯\n确认安全词");
  await shot(alice, "07-plan-edit-mobile.png");
  await alice.getByRole("button", { name: /保存计划，等待双方确认/ }).click();
  await alice.waitForURL(/\/plans\/p_/, { timeout: 12000 });
  const planUrl = alice.url();
  await alice.locator(".plan-detail-title").waitFor();
  await waitText(alice, "等待双方确认");
  await shot(alice, "08-plan-detail-mobile.png");
  console.log("plan created via UI:", planUrl);

  await alice.getByRole("link", { name: "修改计划" }).click();
  await alice.getByPlaceholder(/想怎样开始/).fill("先喝茶聊天，再一起决定。");
  await alice.getByRole("button", { name: "保存修改并重新确认" }).click();
  await alice.waitForURL(planUrl);
  await waitText(alice, "第 2 版");

  await alice.getByRole("button", { name: /我确认这一版计划/ }).click();
  await waitText(alice, "等待 阿川 确认");
  await bob.goto(`${base}${new URL(planUrl).pathname}`, { waitUntil: "networkidle" });
  await bob.locator(".plan-detail-title").waitFor();
  await bob.getByRole("button", { name: /我确认这一版计划/ }).click();
  await waitText(bob, "计划已商定");
  await alice.reload({ waitUntil: "networkidle" });
  await waitText(alice, "计划已商定");
  await shot(alice, "09-plan-agreed-mobile.png");

  // Second round: both confirm readiness.
  await alice.getByRole("button", { name: /此刻仍愿意，确认开始/ }).click();
  await waitText(alice, "等待 阿川 确认");
  await bob.getByRole("button", { name: /此刻仍愿意，确认开始/ }).click();
  await waitText(bob, "双方当前愿意开始");
  await shot(bob, "10-plan-ready-desktop.png");
  await alice.reload({ waitUntil: "networkidle" });
  await waitText(alice, "双方当前愿意开始");
  await alice.getByRole("button", { name: /开始探索/ }).click();
  await waitText(alice, "正在探索");
  await alice.getByRole("button", { name: /结束本次探索/ }).click();
  await waitText(alice, "已结束");
  await alice.locator("#review-section").waitFor();
  console.log("plan lifecycle via UI: ready -> in_progress -> ended");

  // -------- reviews: independent, selective sharing --------
  await bob.reload({ waitUntil: "networkidle" });
  await bob.locator("#review-section").waitFor();
  await alice.getByRole("button", { name: /开始填写复盘/ }).click();
  await alice.locator(".review-field").first().waitFor();
  async function setScale(label, value) {
    const field = alice.locator(".review-field").filter({ has: alice.locator(".label", { hasText: label }) });
    await field.locator(".scale-btn", { hasText: new RegExp(`^${value}$`) }).click();
  }
  await setScale("舒适度", 5);
  await setScale("满意度", 4);
  await setScale("信任感", 4);
  await setScale("再次尝试的意愿", 5);
  const favoriteField = alice.locator(".review-field").filter({ has: alice.locator(".label", { hasText: "最想记住的一刻" }) });
  await favoriteField.locator("textarea").fill("REVIEW_SHARE_月光落在毯子上，很安静很安心");
  await favoriteField.locator(".share-toggle").click();
  const adjustField = alice.locator(".review-field").filter({ has: alice.locator(".label", { hasText: "下次想调整的地方" }) });
  await adjustField.locator("textarea").fill("REVIEW_PRIVATE_只给自己看的悄悄话");
  await shot(alice, "11-review-form-mobile.png");
  await alice.getByRole("button", { name: /提交我的复盘/ }).click();
  await waitText(alice, "已提交");
  // Bob must not see Alice's unshared text.
  const bobReviewText = await bob.locator("#review-section").innerText();
  if (bobReviewText.includes("REVIEW_PRIVATE")) throw new Error("private review text leaked to partner view");
  await bob.reload({ waitUntil: "networkidle" });
  await waitText(bob, "REVIEW_SHARE_月光落在毯子上", 8000);
  const bobReviewText2 = await bob.locator("#review-section").innerText();
  if (bobReviewText2.includes("REVIEW_PRIVATE")) throw new Error("private review text leaked after reload");
  await shot(bob, "12-review-partner-desktop.png");
  console.log("reviews selective sharing verified in browser");

  // -------- diary: private + excerpt preview + snapshot + revoke from partner denied by UI --------
  await alice.goto(`${base}/records?tab=diary`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /写一篇新日记/ }).click();
  await alice.getByPlaceholder("给这篇日记起个名字…").fill("只有我能看到的日记");
  await alice.locator(".diary-editor textarea").fill("DIARY_PRIVATE_SENTENCE_永远只属于我\n\nDIARY_SHARED_SENTENCE_愿意说给你听");
  await alice.getByRole("button", { name: /保存日记/ }).click();
  await alice.locator(".diary-reading").waitFor();
  // Select the second sentence inside the reading area using a DOM Range.
  await alice.evaluate(() => {
    const el = document.querySelector(".diary-reading");
    if (!el) throw new Error("no diary reading");
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const idx = node.textContent.indexOf("DIARY_SHARED_SENTENCE_愿意说给你听");
      if (idx >= 0) {
        const range = document.createRange();
        range.setStart(node, idx);
        range.setEnd(node, idx + "DIARY_SHARED_SENTENCE_愿意说给你听".length);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
        return;
      }
    }
    throw new Error("text node not found");
  });
  await alice.locator(".selected-preview").waitFor();
  await alice.getByRole("button", { name: /分享所选文字/ }).click();
  await alice.locator(".preview-modal").waitFor();
  await alice.waitForTimeout(350);
  const previewText = await alice.locator(".preview-text").innerText();
  if (previewText.includes("DIARY_PRIVATE_SENTENCE")) throw new Error("preview leaks unselected paragraph");
  if (!previewText.includes("DIARY_SHARED_SENTENCE")) throw new Error("preview missing selected text");
  await shot(alice, "13-diary-share-preview.png");
  await alice.getByRole("button", { name: /确认分享/ }).click();
  await waitText(alice, "已分享到共同时间线");
  // Bob timeline should show only the selected sentence.
  await bob.goto(`${base}/records?tab=timeline`, { waitUntil: "networkidle" });
  await bob.locator(".timeline").waitFor();
  const timelineText = await bob.locator(".timeline").innerText();
  if (!timelineText.includes("DIARY_SHARED_SENTENCE")) throw new Error("shared diary excerpt missing on partner timeline");
  if (timelineText.includes("DIARY_PRIVATE_SENTENCE") || timelineText.includes("只有我能看到的日记")) {
    throw new Error("private diary content leaked to partner timeline");
  }
  if (timelineText.includes("REVIEW_PRIVATE")) throw new Error("private review leaked to timeline");
  await shot(bob, "14-timeline-desktop.png");
  // Change original: shared snapshot must not change.
  await alice.getByRole("button", { name: /^编辑$/ }).click();
  await alice.locator(".diary-editor textarea").fill("原文已经改写，没有旧句子了。");
  await alice.getByRole("button", { name: /保存日记/ }).click();
  await alice.locator(".diary-reading").waitFor();
  await bob.reload({ waitUntil: "networkidle" });
  await bob.locator(".timeline").waitFor();
  const timelineAfter = await bob.locator(".timeline").innerText();
  if (!timelineAfter.includes("DIARY_SHARED_SENTENCE")) throw new Error("snapshot changed after original edit");
  await alice.getByRole("button", { name: "分享整篇" }).click();
  await alice.locator(".preview-text").filter({ hasText: "原文已经改写" }).waitFor();
  await alice.getByRole("button", { name: /确认分享/ }).click();
  await alice.locator(".preview-modal").waitFor({ state: "detached" });
  await bob.reload({ waitUntil: "networkidle" });
  await waitText(bob, "原文已经改写");
  await bob.goto(`${base}/records?tab=badges`, { waitUntil: "networkidle" });
  await bob.locator(".badge-card").first().waitFor();
  await shot(bob, "15-badges-desktop.png");
  console.log("diary sharing / snapshot / badges verified");

  // -------- assistant: open / close without submitting page content --------
  await alice.goto(`${base}/`, { waitUntil: "networkidle" });
  await alice.locator(".assistant-fab").click();
  await alice.locator(".assistant-panel").waitFor();
  await waitText(alice, "今晚想聊点什么");
  await alice.waitForTimeout(600);
  await shot(alice, "16-assistant-mobile.png");
  await alice.locator(".assistant-panel").getByRole("button", { name: "关闭助手" }).click();
  await alice.locator(".assistant-panel").waitFor({ state: "detached" });
  // Quick action without configured AI should produce a graceful error bubble, not crash.
  await alice.locator(".assistant-fab").click();
  await alice.getByRole("button", { name: /推荐下一步/ }).first().click();
  await alice.locator(".msg-bubble.error").first().waitFor({ timeout: 8000 });
  await alice.waitForTimeout(400);
  await shot(alice, "17-assistant-ai-unavailable.png");
  await alice.locator(".assistant-panel").getByRole("button", { name: "关闭助手" }).click();
  console.log("assistant open/close and graceful AI-unavailable state verified");

  // -------- Me: AI consent toggle + admin page --------
  await alice.goto(`${base}/me`, { waitUntil: "networkidle" });
  await alice.locator("#ai-consent").waitFor();
  await shot(alice, "18-me-mobile.png");
  const common = alice.locator(".consent-card").filter({ hasText: "共同兴趣" });
  await common.locator(".switch").click();
  await waitText(alice, "等待伴侣也授权");
  await common.locator(".switch").click();
  await alice.waitForTimeout(300);
  await alice.goto(`${base}/admin`, { waitUntil: "networkidle" });
  await alice.locator(".admin-page").waitFor();
  await alice.locator(".overview-card").first().waitFor();
  const adminText = await alice.locator(".admin-page").innerText();
  if (!adminText.includes("内容与审核")) throw new Error("admin page did not render");
  await shot(alice, "19-admin-mobile.png");
  await alice.getByRole("button", { name: /AI 候选稿/ }).click();
  await alice.locator(".generate-card").waitFor();
  if (!(await alice.locator(".generate-card .btn-primary").isDisabled())) throw new Error("AI generate button should be disabled without config");
  await shot(alice, "20-admin-candidates.png");
  console.log("AI consent toggle + admin page verified");

  // -------- Lesson page --------
  await alice.goto(`${base}/explore?tab=courses`, { waitUntil: "networkidle" });
  await alice.locator(".lesson-card").first().waitFor();
  await shot(alice, "21-courses-mobile.png");
  await alice.locator(".lesson-card").first().click();
  await alice.locator(".lesson-title").waitFor();
  await alice.getByRole("button", { name: /完成本节/ }).click();
  await waitText(alice, "已完成");
  await shot(alice, "22-lesson-mobile.png");
  console.log("lesson page verified");

  if (problems.length) {
    console.error("Browser problems:\n" + problems.join("\n"));
    process.exitCode = 1;
  } else {
    console.log(`\nE2E smoke completed. Screenshots: ${outDir}`);
    if (consoleNoise.length) console.log(`(ignored ${consoleNoise.length} network 4xx/5xx console messages)`);
  }
} finally {
  await browser.close();
}
