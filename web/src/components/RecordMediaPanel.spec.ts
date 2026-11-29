import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RecordMediaPanel from "./RecordMediaPanel.vue";
import { request } from "../api/http";
import { completeMediaUpload, confirmMediaDelete } from "../api/media";

vi.mock("../api/http", () => ({
  request: vi.fn(),
  ApiClientError: class extends Error {},
}));
vi.mock("../api/media", () => ({
  completeMediaUpload: vi.fn(),
  createMediaUploadIntent: vi.fn(),
  getMediaProcessingStatus: vi.fn(),
  previewMediaUpload: vi.fn(),
  uploadMediaFile: vi.fn(),
  previewMediaDelete: vi.fn(),
  confirmMediaDelete: vi.fn(),
}));
vi.mock("../api/images", () => ({
  getImageStyles: vi.fn(),
  previewImageJob: vi.fn(),
  createImageJob: vi.fn(),
  getImageJob: vi.fn(),
}));
const state = {
  trip_id: "explicit-test-trip",
  record_id: "explicit-test-record",
  record_revision: 1,
  city_adcode: "440100",
  city_name: "广州市",
  record_title: "显式测试记录",
  media: [],
  tasks: [],
};

describe("RecordMediaPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(request).mockResolvedValue(state);
    HTMLElement.prototype.scrollIntoView = vi.fn();
  });

  it("打开记录只读取本记录媒体，不上传、不调用模型或删除数据", async () => {
    const wrapper = mount(RecordMediaPanel, {
      props: { tripId: state.trip_id, recordId: state.record_id },
    });
    await flushPromises();
    expect(request).toHaveBeenCalledWith(
      "/trips/explicit-test-trip/records/explicit-test-record/media",
    );
    expect(wrapper.text()).toContain("把这一天的光");
    expect(completeMediaUpload).not.toHaveBeenCalled();
    expect(confirmMediaDelete).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("删除未完成时展示恢复操作，不暴露未完成删除的图片", async () => {
    vi.mocked(request).mockResolvedValue({
      ...state,
      tasks: [
        {
          asset_id: "test-deleting",
          memory_id: state.record_id,
          original_filename: "test.png",
          kind: "photo",
          upload_status: "ready",
          deletion_pending: true,
          retryable: false,
        },
      ],
    });
    const wrapper = mount(RecordMediaPanel, {
      props: { tripId: state.trip_id, recordId: state.record_id },
    });
    await flushPromises();
    expect(wrapper.text()).toContain("删除尚未完成，请重试核对");
    expect(wrapper.text()).toContain("核对删除");
    expect(wrapper.find("img").exists()).toBe(false);
    wrapper.unmount();
  });

  it("媒体服务读取失败保留重试入口，不编造文件或处理成功", async () => {
    vi.mocked(request).mockRejectedValue(new Error("明确的读取失败"));
    const wrapper = mount(RecordMediaPanel, {
      props: { tripId: state.trip_id, recordId: state.record_id },
    });
    await flushPromises();
    expect(wrapper.get("[role=alert]").text()).toContain("明确的读取失败");
    expect(wrapper.find("img").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("安全处理完成");
    wrapper.unmount();
  });
});
