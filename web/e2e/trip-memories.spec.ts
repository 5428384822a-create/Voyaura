/** R2 real browser + HTTP + database; no route mocks, cloud calls or real travel claims. */
import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const api = process.env.VOYAURA_E2E_API_URL!;
const token = process.env.VOYAURA_E2E_TOKEN!;
const headers = { Authorization: `Bearer ${token}` };
const folder = new URL("../../.local/r2-browser-shots/", import.meta.url);
mkdirSync(folder, { recursive: true });
const shot = (name: string) => fileURLToPath(new URL(name, folder));

async function post(request: APIRequestContext, path: string, data: unknown) {
  const response = await request.post(api + path, { headers, data });
  expect(response.ok(), await response.text()).toBeTruthy();
  return response.json();
}
async function get(request: APIRequestContext, path: string) {
  const response = await request.get(api + path, { headers });
  expect(response.ok(), await response.text()).toBeTruthy();
  return response.json();
}
async function makeTrip(request: APIRequestContext, suffix = "") {
  return (
    await post(request, "/trips", {
      client_request_id: randomUUID(),
      title: `[R2验收输入] 广州旅行${suffix}`,
      destination_city_name: "广州市",
      destination_city_adcode: "440100",
      start_date: "2025-01-01",
      day_count: 7,
    })
  ).trip;
}
async function addRecord(
  request: APIRequestContext,
  trip: { id: string; revision: number },
  title: string,
  body: string,
  date = "2025-01-02",
) {
  const draft = {
    client_request_id: randomUUID(),
    expected_trip_revision: trip.revision,
    title,
    body,
    occurred_on: date,
    time_precision: "date",
    mark_city_visited: true,
  };
  const preview = await post(
    request,
    `/trips/${trip.id}/records/preview`,
    draft,
  );
  return (
    await post(request, `/trips/${trip.id}/records/confirm`, {
      draft,
      confirmation_token: preview.confirmation_token,
    })
  ).record;
}
async function signIn(page: Page) {
  await page.addInitScript((value) => {
    sessionStorage.setItem("voyaura.access-token", value);
    sessionStorage.setItem("voyaura.owner", "AuroraRovella");
  }, token);
}
async function saveRecord(page: Page) {
  const acknowledge = page.getByLabel(/我确认去过/);
  if (await acknowledge.count()) await acknowledge.check();
  await page.getByRole("button", { name: "确认保存记录", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "已保存到这次旅行" }),
  ).toBeVisible();
}

test("R2：行程入口→实际记录→只选A/B→故事编辑保存→刷新→同故事修订和回源", async ({
  page,
  request,
}, info) => {
  test.setTimeout(120000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const t = await makeTrip(request, info.project.name);
  const c = await addRecord(
    request,
    t,
    "[验收] 不选的C",
    "C_PRIVATE_NOT_SELECTED",
  );
  const b = await addRecord(
    request,
    t,
    "[验收] 河畔B",
    "B_EXPLICIT_TEXT",
    "2025-01-09",
  );
  const other = await makeTrip(request, "另一次");
  await addRecord(request, other, "[验收] 另一次旅行", "OTHER_TRIP_PRIVATE");
  await signIn(page);
  await page.goto("/account");
  await page.locator(`button[data-trip-id="${t.id}"]`).click();
  await page.getByRole("button", { name: "记录这次旅行", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`trip=${t.id}`));
  await expect(
    page.getByRole("region", { name: "旅行记录", exact: true }),
  ).not.toContainText("另一次旅行");
  await page
    .getByRole("button", { name: "记一笔实际经历", exact: true })
    .click();
  await page
    .getByLabel("给这一刻起个名字", { exact: true })
    .fill("[验收] 日落A");
  await page.getByLabel("实际发生日期", { exact: true }).fill("2025-01-01");
  await page
    .getByLabel("当时的感受", { exact: true })
    .fill("A_EXPLICIT_TEXT · 软件验收输入，不代表真实旅行。");
  await page.getByRole("button", { name: "预览这条记录", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "核对实际记录" }),
  ).toContainText("仅记日期");
  await page.screenshot({
    path: shot(`record-confirm-${info.project.name}.png`),
    fullPage: true,
  });
  await saveRecord(page);
  const fixedChrome = await page.evaluate(() => ({
    shellScroll: document.querySelector('.app-shell')!.scrollTop,
    headerTop: document.querySelector('header.product-header')?.getBoundingClientRect().top ?? 0,
    navBottom: document.querySelector('.product-nav--mobile')!.getBoundingClientRect().bottom,
    viewport: window.innerHeight,
  }));
  expect(fixedChrome.shellScroll).toBe(0);
  expect(fixedChrome.headerTop).toBe(0);
  if (info.project.name === 'mobile') expect(fixedChrome.navBottom).toBe(fixedChrome.viewport);
  await page.getByLabel("选择素材：[验收] 日落A", { exact: true }).check();
  await page.getByLabel("选择素材：[验收] 河畔B", { exact: true }).check();
  await expect(
    page.getByLabel("选择素材：[验收] 不选的C", { exact: true }),
  ).not.toBeChecked();
  await expect(
    page.getByRole("button", { name: "整理所选记录", exact: true }),
  ).toBeDisabled();
  await page.getByLabel("允许本次在本地读取这2条记录", { exact: true }).check();
  await page.getByRole("button", { name: "整理所选记录", exact: true }).click();
  const editor = page.getByRole("region", { name: "旅行故事草案" });
  await expect(editor.getByLabel("故事正文", { exact: true })).toHaveValue(
    /2025-01-09/,
  );
  await expect(editor.getByLabel("故事正文", { exact: true })).not.toHaveValue(
    /C_PRIVATE|OTHER_TRIP/,
  );
  await editor
    .getByLabel("故事标题", { exact: true })
    .fill("[R2验收] 我的广州手记");
  await editor
    .getByLabel("故事正文", { exact: true })
    .fill("A_EXPLICIT_TEXT\nB_EXPLICIT_TEXT\n[用户编辑的验收正文，非实际旅行]");
  await expect(
    page.getByRole("button", { name: "核对并保存故事", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "应用正文修改", exact: true }).click();
  await page
    .getByRole("button", { name: "核对并保存故事", exact: true })
    .click();
  await page
    .getByLabel("我已核对正文，知悉记录未经设备到访核实及副本保留规则。", {
      exact: true,
    })
    .check();
  await page
    .getByRole("button", { name: "确认保存私人故事", exact: true })
    .click();
  await expect(editor).toContainText("私人故事 · 第1版");
  const id = new URL(page.url()).searchParams.get("run")!;
  const original = await get(request, `/agent/runs/${id}`);
  expect(
    original.result.source_memories.map((s: { id: string }) => s.id),
  ).not.toContain(c.id);
  expect(
    original.result.source_memories.map((s: { id: string }) => s.id),
  ).toContain(b.id);
  await page.screenshot({
    path: shot(`story-saved-${info.project.name}.png`),
    fullPage: true,
  });
  await page.reload();
  await expect(editor).toContainText("私人故事 · 第1版");
  await page.getByRole("button", { name: "继续修改故事", exact: true }).click();
  await editor
    .getByLabel("故事正文", { exact: true })
    .fill("第二版 · 仍保留原始材料。");
  await page.getByRole("button", { name: "应用正文修改", exact: true }).click();
  await page
    .getByRole("button", { name: "核对并保存故事", exact: true })
    .click();
  await page
    .getByLabel("我已核对正文，知悉记录未经设备到访核实及副本保留规则。", {
      exact: true,
    })
    .check();
  await page
    .getByRole("button", { name: "确认保存私人故事", exact: true })
    .click();
  await expect(editor).toContainText("私人故事 · 第2版");
  expect((await get(request, `/agent/runs/${id}`)).result).toEqual(
    original.result,
  );
  await page
    .getByRole("button", { name: "查看来源：[验收] 日落A", exact: true })
    .click();
  await expect(
    page.getByRole("region", { name: "来源记录详情" }),
  ).toContainText("A_EXPLICIT_TEXT");
  await editor.locator(".r2-story-versions summary").click();
  await page.screenshot({
    path: shot(`history-source-${info.project.name}.png`),
    fullPage: true,
  });
  await page.goto('/account');
  await page.getByRole('button', { name: /我的广州手记/ }).first().click();
  await expect(page).toHaveURL(new RegExp(`trip=${t.id}`));
  await expect(page.getByRole('region', { name: '旅行故事草案' })).toContainText('私人故事 · 第2版');
  expect(errors).toEqual([]);
});

test("R2：断网保存→刷新恢复未确认请求→在线重试不重复→键盘可操作", async ({
  page,
  request,
  context,
}, info) => {
  test.setTimeout(90000);
  const t = await makeTrip(request, "网络恢复");
  await signIn(page);
  await page.goto(`/journey/stories?trip=${t.id}`);
  await page
    .getByRole("button", { name: "记一笔实际经历", exact: true })
    .click();
  await page
    .getByLabel("给这一刻起个名字", { exact: true })
    .fill("[验收] 断网重试");
  await page.getByLabel("实际发生日期", { exact: true }).fill("2025-01-02");
  await page
    .getByLabel("时间记到什么程度", { exact: true })
    .selectOption("minute");
  await page.getByLabel("当地时间", { exact: true }).fill("18:23");
  await page.getByRole("button", { name: "预览这条记录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "核对这一刻" })).toBeFocused();
  if (await page.getByLabel(/我确认去过/).count())
    await page.getByLabel(/我确认去过/).check();
  await context.setOffline(true);
  await page.getByRole("button", { name: "确认保存记录", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("无法连接");
  // Persist that exact request through the real API while the browser still has
  // no response. This exercises recovery when the server has already committed.
  const pending = await page.evaluate(key => JSON.parse(sessionStorage.getItem(key)!), `voyaura.r2.pending.${t.id}`);
  await post(request, `/trips/${t.id}/records/confirm`, { draft: pending.draft, confirmation_token: pending.preview.confirmation_token });
  await context.setOffline(false);
  // Native navigation asks to leave the unresolved local preview; the request remains in sessionStorage.
  page.once("dialog", (dialog) => dialog.accept());
  await page.reload();
  await expect(
    page.getByRole("button", { name: "核对上次保存", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "核对上次保存", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("status").filter({ hasText: "已核对上次保存结果，没有重复创建。" }),
  ).toBeVisible();
  const data = await get(request, `/trips/${t.id}/records`);
  expect(data.total).toBe(1);
  expect(data.items[0].local_time).toBe("18:23");
  await page.screenshot({
    path: shot(`recovery-${info.project.name}.png`),
    fullPage: true,
  });
});

test("R2：来源更新撤回未存草案并阻止继续保存", async ({
  page,
  request,
}, info) => {
  const t = await makeTrip(request, "来源变化");
  const r = await addRecord(
    request,
    t,
    "[验收] 可变来源",
    "ORIGINAL_PRIVATE_SOURCE",
  );
  const payload = {
    client_request_id: randomUUID(),
    memory_ids: [r.id],
    source_revisions: { [r.id]: r.revision },
    allow_memory_access: true,
  };
  const run = await post(request, `/trips/${t.id}/story-drafts`, payload);
  await signIn(page);
  await page.goto(`/journey/stories?trip=${t.id}&run=${run.id}`);
  await expect(page.getByLabel("故事正文", { exact: true })).toHaveValue(
    /ORIGINAL_PRIVATE_SOURCE/,
  );
  const draft = {
    client_request_id: randomUUID(),
    operation: "update",
    expected_trip_revision: t.revision,
    record_id: r.id,
    expected_revision: r.revision,
    title: r.title,
    body: "UPDATED_PRIVATE_SOURCE",
    occurred_on: r.occurred_on,
  };
  const proof = await post(request, `/trips/${t.id}/records/preview`, draft);
  await post(request, `/trips/${t.id}/records/confirm`, {
    draft,
    confirmation_token: proof.confirmation_token,
  });
  await page
    .getByRole("button", { name: "重新读取当前草案", exact: true })
    .click();
  await expect(
    page.getByRole("region", { name: "旅行故事草案" }),
  ).toContainText("来源记忆或媒体已变化");
  await expect(page.getByLabel("故事正文", { exact: true })).toHaveCount(0);
  await page.screenshot({
    path: shot(`source-changed-${info.project.name}.png`),
    fullPage: true,
  });
});

test("R2：真实记忆页多种屏宽及200%文字可读，无水平溢出", async ({
  page,
  request,
}, info) => {
  const t = await makeTrip(request, "布局验收");
  await addRecord(
    request,
    t,
    "[验收] 标题与留白",
    "这是一条软件验收记录，用于核对字号、排版和响应式布局。",
  );
  await signIn(page);
  await page.goto(`/journey/stories?trip=${t.id}`);
  await expect(
    page.getByRole("heading", { name: "[验收] 标题与留白", exact: true }),
  ).toBeVisible();
  for (const width of [320, 390, 768, 1280, 1600]) {
    await page.setViewportSize({ width, height: 1000 });
    const geometry = await page.evaluate(() => ({
      full: document.documentElement.scrollWidth,
      viewport: document.documentElement.clientWidth,
    }));
    expect(geometry.full, `${width}px`).toBeLessThanOrEqual(
      geometry.viewport + 1,
    );
  }
  await page.setViewportSize(info.project.use.viewport!);
  await page.screenshot({
    path: shot(`overview-${info.project.name}.png`),
    fullPage: true,
  });
  await page.addStyleTag({ content: "html{font-size:200%!important}" });
  expect(await page.locator('.trip-memories').evaluate(el => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(32);
  const geometry = await page.evaluate(() => ({
    full: document.documentElement.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  expect(geometry.full).toBeLessThanOrEqual(geometry.viewport + 1);
});
