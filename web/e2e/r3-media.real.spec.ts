/** Actual HTTP + MinIO + Defender + FFmpeg + ComfyUI. No route/provider mocks.
 * Public photography and an explicitly synthetic video are test inputs only.
 */
import { expect, test, type APIRequestContext } from "@playwright/test";
import { createHash, randomUUID } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { execFileSync } from "node:child_process";

test.skip(
  process.env.VOYAURA_E2E_R3_REAL !== "1",
  "Use scripts/verify_r3_live.py; never use a personal database.",
);
const api = process.env.VOYAURA_E2E_API_URL!;
const token = process.env.VOYAURA_E2E_TOKEN!;
const headers = { Authorization: `Bearer ${token}` };
const folder = process.env.VOYAURA_E2E_R3_FOLDER ?? "../.local/r3-not-run";
const digest = (data: Buffer) =>
  createHash("sha256").update(data).digest("hex");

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

test("R3真实链路：记录照片上传→私有扫描→视频播放→授权模型→保存回源→确认删除", async ({
  page,
  request,
}, info) => {
  test.setTimeout(240000);
  page.setDefaultTimeout(15000);
  const shots = join(folder, info.project.name);
  mkdirSync(shots, { recursive: true });
  const errors: string[] = [],
    outside: string[] = [],
    imageCreates: string[] = [];
  page.on("pageerror", (value) => errors.push(value.message));
  page.on("request", (value) => {
    const url = new URL(value.url());
    if (
      url.protocol.startsWith("http") &&
      !["localhost", "127.0.0.1"].includes(url.hostname)
    )
      outside.push(url.origin);
    if (url.pathname === "/api/v1/image-jobs" && value.method() === "POST")
      imageCreates.push(value.postData() ?? "");
  });
  const t = (
    await post(request, "/trips", {
      client_request_id: randomUUID(),
      title: `[R3软件验收] 媒体流程 ${info.project.name}`,
      destination_city_name: "广州市",
      destination_city_adcode: "440100",
      start_date: "2025-01-01",
      day_count: 2,
    })
  ).trip;
  const draft = {
    client_request_id: randomUUID(),
    expected_trip_revision: t.revision,
    title: `[R3软件验收] 公开摄影 ${info.project.name}`,
    body: "用公开西湖摄影及合成视频验证处理链路，不代表私人旅行或现场拍摄。",
    occurred_on: "2025-01-01",
    time_precision: "date",
    mark_city_visited: true,
  };
  const proof = await post(request, `/trips/${t.id}/records/preview`, draft);
  const record = (
    await post(request, `/trips/${t.id}/records/confirm`, {
      draft,
      confirmation_token: proof.confirmation_token,
    })
  ).record;
  await page.addInitScript((value) => {
    sessionStorage.setItem("voyaura.access-token", value);
    sessionStorage.setItem("voyaura.owner", "AuroraRovella");
  }, token);
  const recordUrl = `/journey/stories?trip=${t.id}`;
  await page.goto(recordUrl);
  await page
    .getByRole("button", {
      name: `查看照片与 Vlog：${record.title}`,
      exact: true,
    })
    .click();
  const panel = page.locator(".record-media-panel");
  await expect(panel).toContainText("把这一天的光");
  await panel
    .getByRole("button", { name: "添加照片或 Vlog", exact: true })
    .click();
  let dialog = page.getByRole("dialog", { name: "添加照片或 Vlog" });
  await dialog
    .locator("input[type=file]")
    .last()
    .setInputFiles(join(folder, "public-photo-test.jpg"));
  await dialog.getByRole("button", { name: "预览上传", exact: true }).focus();
  await page.keyboard.press("Tab");
  await expect(
    dialog.getByRole("button", { name: "关闭媒体上传", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(
    dialog.getByRole("button", { name: "预览上传", exact: true }),
  ).toBeFocused();
  await dialog.getByRole("button", { name: "预览上传", exact: true }).click();
  await expect(dialog).toContainText("不自动发送给模型");
  await page.screenshot({
    path: join(shots, "01-upload-consent.png"),
    fullPage: true,
  });
  expect(imageCreates).toHaveLength(0);
  await dialog.getByRole("button", { name: "确认上传", exact: true }).click();
  await expect(dialog).toContainText("媒体已经加入这条记录", {
    timeout: 45000,
  });
  await dialog.getByRole("button", { name: "返回记录", exact: true }).click();
  let media = await get(request, `/trips/${t.id}/records/${record.id}/media`);
  const photo = media.media.find(
    (item: { kind: string }) => item.kind === "photo",
  );
  expect(photo.scan_status).toBe("clean");
  expect(photo.exif_status).toBe("removed");
  expect(photo.source_sha256).toBe(
    digest(readFileSync(join(folder, "public-photo-test.jpg"))),
  );
  expect(photo.content_sha256).not.toBe(photo.source_sha256);
  const bytes = await request.get(photo.content_url);
  expect(bytes.ok()).toBeTruthy();
  expect(digest(await bytes.body())).toBe(photo.content_sha256);
  writeFileSync(join(shots, "private-photo.jpg"), await bytes.body());
  const unsigned = new URL(photo.content_url);
  unsigned.search = "";
  expect((await request.get(unsigned.toString())).status()).toBe(403);
  expect(imageCreates).toHaveLength(0);

  // Upload a real MP4 with explicit synthetic provenance, then decode/play it.
  await panel
    .getByRole("button", { name: "添加照片或 Vlog", exact: true })
    .click();
  dialog = page.getByRole("dialog", { name: "添加照片或 Vlog" });
  await dialog
    .locator("input[type=file]")
    .last()
    .setInputFiles(join(folder, "synthetic-video-test.mp4"));
  await dialog.getByRole("button", { name: "预览上传", exact: true }).click();
  await dialog.getByRole("button", { name: "确认上传", exact: true }).click();
  await expect(dialog).toContainText("媒体已经加入这条记录", {
    timeout: 45000,
  });
  await dialog.getByRole("button", { name: "返回记录", exact: true }).click();
  const video = panel.locator("video");
  await expect
    .poll(() =>
      video.evaluate((element: HTMLVideoElement) => element.readyState),
    )
    .toBeGreaterThanOrEqual(1);
  await video.evaluate(async (element: HTMLVideoElement) => {
    element.muted = true;
    await element.play();
  });
  await expect
    .poll(() =>
      video.evaluate((element: HTMLVideoElement) => element.currentTime),
    )
    .toBeGreaterThan(0);
  await video.evaluate((element: HTMLVideoElement) => element.pause());
  const videoMedia = (
    await get(request, `/trips/${t.id}/records/${record.id}/media`)
  ).media.find((item: { kind: string }) => item.kind === "vlog");
  const videoBytes = await request.get(videoMedia.content_url);
  expect(videoBytes.ok()).toBeTruthy();
  writeFileSync(join(shots, "private-video.mp4"), await videoBytes.body());
  await page.screenshot({
    path: join(shots, "02-private-media.png"),
    fullPage: true,
  });

  // Preview cannot create/dispatch a model task; only the confirm button grants permission.
  await panel
    .getByRole("button", { name: "创作这张照片", exact: true })
    .click();
  const style = page.getByRole("dialog", { name: "照片风格创作" });
  await style.getByText("水彩明信片", { exact: true }).click();
  await style
    .locator("textarea")
    .first()
    .fill(
      "watercolor painting of West Lake, paper grain, soft pigment, no lettering",
    );
  await style.getByRole("button", { name: /预览/ }).click();
  await expect(
    style.getByRole("button", { name: "开始生成", exact: true }),
  ).toBeEnabled();
  await page.screenshot({
    path: join(shots, "03-model-consent.png"),
    fullPage: true,
  });
  expect(imageCreates).toHaveLength(0);
  const started = Date.now();
  await style.getByRole("button", { name: "开始生成", exact: true }).click();
  await expect(style).toContainText("私有 WebP 已生成", { timeout: 150000 });
  const generationSeconds = (Date.now() - started) / 1000;
  expect(imageCreates).toHaveLength(1);
  expect(JSON.parse(imageCreates[0]!).allow_source_processing).toBe(true);
  const jobs = await get(request, "/image-jobs");
  const job = jobs.items.find(
    (item: { source_asset_id: string }) => item.source_asset_id === photo.id,
  );
  expect(job.status).toBe("succeeded");
  expect(job.provider_job_id).toBe(job.id);
  expect(job.model_names).toEqual(["v1-5-pruned-emaonly-fp16.safetensors"]);
  expect(job.source_snapshot.content_sha256).toBe(photo.content_sha256);
  const output = await request.get(job.download_url);
  expect(output.ok()).toBeTruthy();
  expect(digest(await output.body())).toBe(job.output_sha256);
  writeFileSync(join(shots, "generated.webp"), await output.body());
  await page.screenshot({
    path: join(shots, "04-model-result.png"),
    fullPage: true,
  });
  await style.getByRole("button", { name: "完成", exact: true }).click();
  await page.goto("/studio");
  await expect(page.locator(".studio-canvas")).toBeVisible();
  await expect(page.getByRole("link", { name: "查看源图" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "回到这条旅行记录" }),
  ).toHaveAttribute("href", new RegExp(`trip=${t.id}.*record=${record.id}`));
  await expect(page.getByRole("link", { name: "下载作品" })).toBeVisible();
  await page.screenshot({
    path: join(shots, "05-saved-work.png"),
    fullPage: true,
  });
  await page.reload();
  await expect(page.locator(".studio-canvas img").last()).toBeVisible();

  if(process.env.VOYAURA_E2E_R4_MEDIA === "1") {
    // Explicit fault injection, not a claim that a real provider execution crashed.
    const interrupted=execFileSync(process.env.VOYAURA_E2E_PYTHON!,[resolve('../scripts/r4_inject_interrupted_test.py'),job.id],{encoding:'utf8',env:process.env}).trim()
    await page.reload()
    await expect(page.locator('.studio-canvas')).toContainText('结果待核对')
    await page.getByRole('button',{name:'核对并结束跟踪',exact:true}).click()
    const close=page.getByRole('dialog',{name:'核对并结束本次跟踪'})
    await expect(close).toContainText('没有提交生成')
    await expect(close.getByRole('button',{name:'确认结束跟踪',exact:true})).toBeDisabled()
    await close.getByRole('checkbox').check()
    await close.getByRole('button',{name:'确认结束跟踪',exact:true}).click()
    await expect(close).toHaveCount(0)
    await expect(page.locator('.studio-canvas')).toContainText('已结束跟踪')
    await page.screenshot({path:join(shots,'07-controlled-close.png'),fullPage:true})
    expect((await get(request,`/image-jobs/${interrupted}`)).status).toBe('closed')
    await post(request,`/image-jobs/${interrupted}/delete-confirm`,{client_request_id:randomUUID()})
    writeFileSync(join(shots,'r4-recovery.json'),JSON.stringify({type:'explicit-upload-stage-fault-injection',provider_queries:'actual-local-ComfyUI',generation_submitted:false,closed_with_user_ack:true,delete_status:'deleted'},null,2))
  }

  // Delete preview must disclose the generated work that will be removed.
  await page.goto(recordUrl);
  await page
    .getByRole("button", {
      name: `查看照片与 Vlog：${record.title}`,
      exact: true,
    })
    .click();
  await panel
    .getByRole("button", {
      name: "删除媒体：public-photo-test.jpg",
      exact: true,
    })
    .click();
  const deletion = page.getByRole("dialog", { name: "删除媒体", exact: true });
  await expect(deletion).toContainText("同时删除 1 份关联创作作品");
  await page.screenshot({
    path: join(shots, "06-delete-impact.png"),
    fullPage: true,
  });
  await deletion.getByRole("button", { name: "确认删除", exact: true }).click();
  await expect(deletion).toContainText("媒体已经删除");
  expect((await request.get(job.output_url)).status()).toBe(404);
  expect((await request.get(photo.content_url)).status()).toBe(404);
  expect(
    (await request.get(api + `/image-jobs/${job.id}`, { headers })).status(),
  ).toBe(404);
  media = await get(request, `/trips/${t.id}/records/${record.id}/media`);
  expect(
    media.media.every((item: { kind: string }) => item.kind === "vlog"),
  ).toBe(true);
  expect(media.media).toHaveLength(1);
  expect(errors).toEqual([]);
  expect(outside).toEqual([]);
  const widths = await page.evaluate(() => ({
    screen: innerWidth,
    document: document.documentElement.scrollWidth,
  }));
  expect(widths.document).toBeLessThanOrEqual(widths.screen);
  writeFileSync(
    join(shots, "evidence.json"),
    JSON.stringify(
      {
        type: "actual-local-services",
        trip_id: t.id,
        record_id: record.id,
        asset_id: photo.id,
        provider_job_id: job.provider_job_id,
        source_sha256: photo.source_sha256,
        content_sha256: photo.content_sha256,
        output_sha256: job.output_sha256,
        model_names: job.model_names,
        generation_seconds: generationSeconds,
        private_unsigned_status: 403,
        deleted_source_status: 404,
        deleted_output_status: 404,
        video_playback: true,
        all_remote_requests: outside,
        browser_errors: errors,
        input_notice:
          "Public Takashishin West Lake photo (CC BY 4.0), synthetic EXIF and 1.2s MP4; software test only.",
      },
      null,
      2,
    ),
  );
});
