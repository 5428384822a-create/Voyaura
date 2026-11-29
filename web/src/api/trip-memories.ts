import { request } from "./client";
import type { AgentRun } from "./agent";

export interface TripRecord {
  id: string;
  trip_id: string | null;
  trip_revision: number | null;
  city_adcode: string;
  title: string;
  body: string | null;
  occurred_on: string;
  occurred_at: string | null;
  time_precision: "date" | "minute" | "legacy_datetime";
  timezone: string;
  local_time: string | null;
  provenance: string;
  revision: number;
  place_id: string | null;
  place: {
    name: string;
    provider: string;
    verification: string;
    address?: string | null;
  } | null;
  media_count: number;
  updated_at: string;
}
export interface PageResult<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
export interface RecordDraft {
  client_request_id: string;
  operation: "create" | "update" | "link" | "delete";
  expected_trip_revision: number;
  record_id?: string;
  expected_revision?: number;
  stop_id?: string;
  title?: string;
  body?: string;
  occurred_on?: string;
  time_precision?: "date" | "minute";
  local_time?: string | null;
  mark_city_visited?: boolean;
}
export interface RecordPreview {
  operation: RecordDraft["operation"];
  trip_id: string;
  trip_title: string;
  city_name: string;
  title: string;
  body: string | null;
  occurred_on: string;
  local_time: string | null;
  time_precision: string;
  timezone: string;
  place: TripRecord["place"];
  city_will_be_added: boolean;
  media_count: number;
  saved_story_policy: string;
  confirmation_token: string;
  expires_at: string;
}
export interface StorySummary {
  id: string;
  title: string;
  revision: number;
  run_id: string;
  updated_at: string;
}
export interface StoryVersions
  extends PageResult<{
    revision: number;
    run_id: string;
    title: string;
    created_at: string;
    sources: Array<{
      id: string;
      title: string;
      status: "current" | "changed" | "deleted";
    }>;
  }> {
  story_id: string;
  current_revision: number;
}

const base = (id: string) => `/trips/${encodeURIComponent(id)}`;
export const getTripRecords = (id: string, offset = 0, unlinked = false) =>
  request<PageResult<TripRecord>>(
    `${base(id)}/records?${new URLSearchParams({ offset: String(offset), limit: "20", unlinked: String(unlinked) })}`,
  );
export const getTripRecord = (id: string, record: string) =>
  request<TripRecord>(`${base(id)}/records/${encodeURIComponent(record)}`);
export const previewTripRecord = (id: string, draft: RecordDraft) =>
  request<RecordPreview>(`${base(id)}/records/preview`, {
    method: "POST",
    body: JSON.stringify(draft),
  });
export const confirmTripRecord = (
  id: string,
  draft: RecordDraft,
  token: string,
) =>
  request<{ status: string; record_id: string; record: TripRecord | null }>(
    `${base(id)}/records/confirm`,
    {
      method: "POST",
      body: JSON.stringify({ draft, confirmation_token: token }),
    },
  );
export const createTripStory = (
  id: string,
  sources: TripRecord[],
  requestId: string,
) =>
  request<AgentRun>(`${base(id)}/story-drafts`, {
    method: "POST",
    body: JSON.stringify({
      client_request_id: requestId,
      memory_ids: sources.map((item) => item.id),
      source_revisions: Object.fromEntries(
        sources.map((item) => [item.id, item.revision]),
      ),
      allow_memory_access: true,
    }),
  });
export const getTripStories = (id: string, offset = 0) =>
  request<PageResult<StorySummary>>(
    `${base(id)}/stories?limit=20&offset=${offset}`,
  );
export const getStoryVersions = (id: string, storyId: string, offset = 0) =>
  request<StoryVersions>(
    `${base(id)}/stories/${encodeURIComponent(storyId)}/versions?limit=20&offset=${offset}`,
  );
