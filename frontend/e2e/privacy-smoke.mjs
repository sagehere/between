// Requires a fresh isolated test database, like spaces-smoke.mjs.
import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const base = process.env.BASE_URL || "http://127.0.0.1:8011";
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || "/usr/bin/chromium",
  headless: true,
});
try {
  const pages = await Promise.all(
    [390, 1200].map((width) => browser.newPage({ viewport: { width, height: 880 } })),
  );
  const errors = [];
  for (const page of pages) {
    page.setDefaultTimeout(10000);
    page.on("dialog", (d) => d.accept());
    page.on("pageerror", (e) => errors.push(e.message));
  }
  const [a, b] = pages;
  const alice = { username: "alice", password: "alicepass123", display_name: "小月" };
  const bob = { username: "bob", password: "bobpass12345", display_name: "阿川" };
  const setup = await a.request.post(base + "/api/auth/setup", { data: alice });
  assert.ok(setup.ok());
  const space = (await setup.json()).space;
  assert.ok(
    (
      await b.request.post(base + "/api/auth/join", { data: { ...bob, invite_code: space.invite_code } })
    ).ok(),
  );
  assert.ok(
    (await b.request.post(base + "/api/diary", { data: { title: "测试", content: "只有本人能取回" } })).ok(),
  );
  const button = (p, name) => p.getByRole("button", { name, exact: true });
  const draft = { title: "旧稿", content: "旧文字", extra: {} };
  const entry = await (await a.request.post(base + "/api/diary", { data: draft })).json();
  const diary = base + "/api/diary/" + entry.id;
  const drafts = base + "/api/drafts/" + entry.id;
  const data = { ...draft, version: entry.updated_at };
  assert.ok((await a.request.put(drafts, { data })).ok());
  assert.ok((await a.request.put(diary, { data: { ...data, content: "新版" } })).ok());
  await a.goto(base + "/s/1/records?tab=diary");
  await a.locator(".diary-list-item").click();
  await button(a, "编辑").click();
  await button(a, "另存为新日记").click();
  await a.locator(".diary-read-card").getByText("旧文字").waitFor();
  assert.equal((await (await a.request.get(diary)).json()).content, "新版");
  // A failed read must not clear a legacy draft without a base version.
  assert.ok((await a.request.put(drafts, { data: draft })).ok());
  await a.goto(base + "/s/1/records?tab=diary");
  await a.locator(".diary-list-item").filter({ hasText: "新版" }).click();
  await a.route("**/drafts/" + entry.id, route => route.fulfill({ status: 503 }), { times: 1 });
  await button(a, "编辑").click();
  await button(a, "重新读取草稿").waitFor();
  assert.equal(await button(a, "保存日记").count(), 0);
  await button(a, "重新读取草稿").click();
  await button(a, "另存为新日记").waitFor();
  await a.goto(base + "/s/1/settings");
  await a.locator("summary").filter({ hasText: "解散空间" }).click();
  await a.getByPlaceholder(space.name, { exact: true }).fill(space.name);
  await a.getByPlaceholder("当前密码").fill(alice.password);
  await button(a, "申请解散").click();
  await a.waitForURL("**/account");
  await b.goto(base + "/privacy");
  await button(b, "转存到我的资料").click();
  await button(b, "查看").click();
  await b.getByText("只有本人能取回", { exact: true }).waitFor();
  await a.goto(base + "/privacy");
  await a.getByPlaceholder("当前密码").fill(alice.password);
  await button(a, "恢复空间").click();
  await button(a, "恢复空间").waitFor({ state: "detached" });
  assert.ok(await a.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await b.locator("summary").filter({ hasText: "注销账号" }).click();
  await b.locator("form input[autocomplete=username]").fill(bob.username);
  await b.locator("form input[type=password]").fill(bob.password);
  await button(b, "申请注销").click();
  await b.waitForURL("**/welcome");
  await b.locator(".auth-form input[autocomplete=username]").fill(bob.username);
  await b.locator(".auth-form input[type=password]").fill(bob.password);
  await button(b, "进入空间").click();
  await b.waitForURL("**/privacy");
  await button(b, "撤销注销").click();
  await b.waitForURL("**/welcome");
  assert.deepEqual(errors, []);
  console.log("privacy smoke passed");
} finally {
  await browser.close();
}
