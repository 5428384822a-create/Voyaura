import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TripMemoriesView from "./TripMemoriesView.vue";
import * as api from "../api/trip-memories";
import { getTrip } from "../api/trips";
import { ApiClientError } from "../api/client";
import type { TripDetail } from "../types";

vi.mock("../api/trips");
vi.mock("../api/trip-memories");
vi.mock("../api/agent");
const trip = {
  id: "trip-one",
  revision: 1,
  title: "单元测试旅行",
  destination_city_name: "广州市",
  timezone: "Asia/Shanghai",
  days: [],
  day_count: 7,
} as unknown as TripDetail;
const record = (id: string): api.TripRecord => ({
  id,
  trip_id: trip.id,
  trip_revision: 1,
  city_adcode: "440100",
  title: `素材${id}`,
  body: "明确的单元测试输入",
  occurred_on: "2025-01-02",
  occurred_at: null,
  local_time: null,
  timezone: "Asia/Shanghai",
  time_precision: "date",
  provenance: "user_recorded",
  revision: 1,
  place_id: null,
  place: null,
  media_count: 0,
  updated_at: "2025-01-02T00:00:00Z",
});
const button = (wrapper: ReturnType<typeof mount>, text: string) =>
  wrapper.findAll("button").find((item) => item.text() === text)!;

beforeEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
  vi.mocked(getTrip).mockResolvedValue(trip);
  vi.mocked(api.getTripRecords).mockResolvedValue({
    items: [record("A"), record("B")],
    total: 2,
    offset: 0,
    limit: 20,
  });
  vi.mocked(api.getTripStories).mockResolvedValue({
    items: [],
    total: 0,
    offset: 0,
    limit: 20,
  });
});

describe("具体旅行记忆交互边界", () => {
  it("记录服务失败时显示重试，不把失败当作空记录", async () => {
    vi.mocked(api.getTripRecords).mockRejectedValue(new Error("记录查询失败"));
    const wrapper = mount(TripMemoriesView, { props: { tripId: trip.id } });
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toContain("记录查询失败");
    expect(wrapper.text()).not.toContain("还没有实际记录");
    expect(api.confirmTripRecord).not.toHaveBeenCalled();
    wrapper.unmount();
  });
  it("选择来源不能隐式授权；更换选择后必须重新授权", async () => {
    const wrapper = mount(TripMemoriesView, { props: { tripId: trip.id } });
    await flushPromises();
    await wrapper.get('input[aria-label="选择素材：素材A"]').setValue(true);
    expect(
      button(wrapper, "整理所选记录").attributes("disabled"),
    ).toBeDefined();
    const consent = wrapper.get(".r2-selection input[type=checkbox]");
    await consent.setValue(true);
    expect(
      button(wrapper, "整理所选记录").attributes("disabled"),
    ).toBeUndefined();
    await wrapper.get('input[aria-label="选择素材：素材B"]').setValue(true);
    expect((consent.element as HTMLInputElement).checked).toBe(false);
    expect(api.createTripStory).not.toHaveBeenCalled();
    wrapper.unmount();
  });
  it("预览失败保留用户输入，不创建实际记录", async () => {
    vi.mocked(api.previewTripRecord).mockRejectedValue(new Error("版本已变化"));
    const wrapper = mount(TripMemoriesView, { props: { tripId: trip.id } });
    await flushPromises();
    await button(wrapper, "记一笔实际经历").trigger("click");
    await flushPromises();
    await wrapper
      .get('form input[maxlength="160"]')
      .setValue("尚未保存的旅行回忆");
    await wrapper.get("form input[type=date]").setValue("2025-01-02");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(wrapper.get('form input[maxlength="160"]').element).toHaveProperty(
      "value",
      "尚未保存的旅行回忆",
    );
    expect(wrapper.text()).toContain("版本已变化");
    expect(api.confirmTripRecord).not.toHaveBeenCalled();
    wrapper.unmount();
  });
  it("响应丢失时保留同一请求重试，确认成功后清理临时私人内容", async () => {
    vi.mocked(api.previewTripRecord).mockResolvedValue({
      operation: "create",
      title: "测试回忆",
      body: "测试正文",
      occurred_on: "2025-01-02",
      time_precision: "date",
      local_time: null,
      timezone: "Asia/Shanghai",
      city_name: "广州市",
      trip_id: trip.id,
      trip_title: trip.title,
      city_will_be_added: false,
      media_count: 0,
      place: null,
      saved_story_policy: "独立副本",
      confirmation_token: "unit-test-preview-token",
      expires_at: "2099-01-01",
    });
    vi.mocked(api.confirmTripRecord)
      .mockRejectedValueOnce(
        new ApiClientError({
          code: "API_NETWORK_ERROR",
          message: "网络中断",
          retryable: true,
          details: {},
        }),
      )
      .mockResolvedValueOnce({
        status: "existing",
        record_id: "new",
        record: record("new"),
      });
    const wrapper = mount(TripMemoriesView, { props: { tripId: trip.id } });
    await flushPromises();
    await button(wrapper, "记一笔实际经历").trigger("click");
    await flushPromises();
    await wrapper.get('form input[maxlength="160"]').setValue("测试回忆");
    await wrapper.get("form input[type=date]").setValue("2025-01-02");
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    await button(wrapper, "确认保存记录").trigger("click");
    await flushPromises();
    expect(sessionStorage.getItem(`voyaura.r2.pending.${trip.id}`)).toContain(
      "client_request_id",
    );
    await button(wrapper, "核对上次保存").trigger("click");
    await flushPromises();
    expect(api.confirmTripRecord).toHaveBeenCalledTimes(2);
    expect(vi.mocked(api.confirmTripRecord).mock.calls[0]).toEqual(
      vi.mocked(api.confirmTripRecord).mock.calls[1],
    );
    expect(sessionStorage.getItem(`voyaura.r2.pending.${trip.id}`)).toBeNull();
    expect(wrapper.text()).toContain("没有重复创建");
    wrapper.unmount();
  });
});
