// Mirrors the hub's JSON API (hub/models.py and hub/api/routes_*.py).
// Field names match the Python dataclasses exactly.

export type LightMode = "color" | "white";

export interface LightState {
  power: boolean;
  mode: LightMode;
  hue: number; // 0-359
  sat: number; // 0-100
  brightness: number; // 1-100
  temp: number; // 0 = warmest, 100 = coolest
}

export type DeviceKind = "color_light" | "white_light" | "plug" | "unsupported";

export interface Device {
  id: number;
  tuya_id: string;
  name: string;
  address: string;
  version: string;
  kind: DeviceKind;
  group_id: number | null;
  online: boolean;
  needs_key: boolean;
  last_state: LightState | null;
}

/** PATCH /devices/{id}. Send `group_id: null` to unassign. */
export interface DevicePatch {
  name?: string;
  group_id?: number | null;
}

/** A device found by key sync that has not been added yet (POST /devices/sync). */
export interface Candidate {
  tuya_id: string;
  name: string;
  kind: DeviceKind;
  address: string | null;
  version: string | null;
}

export interface Group {
  id: number;
  name: string;
}

export interface Scene {
  id: number;
  name: string;
  /** Keyed by device id (JSON object keys are strings). */
  states: Record<string, LightState>;
}

export interface SceneInput {
  name: string;
  states: Record<string, LightState>;
}

export interface ActionResult {
  ok: number[]; // device ids
  failed: number[]; // device ids
}

export type ScheduleTrigger = "fixed" | "sunrise" | "sunset";
export type ScheduleAction = "scene" | "on" | "off" | "fade";

export interface ScheduleInput {
  name: string;
  enabled?: boolean; // defaults to true
  trigger: ScheduleTrigger;
  time?: string | null; // "HH:MM", required for fixed
  offset_min?: number; // -180 to 180, sunrise/sunset only
  days: number[]; // 0 = Monday ... 6 = Sunday
  action: ScheduleAction;
  scene_id?: number | null; // scene and fade
  group_id?: number | null; // on and off
  fade_minutes?: number; // 1 to 180 for fade
}

export interface Schedule {
  id: number;
  name: string;
  enabled: boolean;
  trigger: ScheduleTrigger;
  time: string | null;
  offset_min: number;
  days: number[];
  action: ScheduleAction;
  scene_id: number | null;
  group_id: number | null;
  fade_minutes: number;
  last_result: "ok" | "partial" | "failed" | null;
  next_fire: string | null; // ISO 8601
}

export interface HubEvent {
  id: number;
  ts: string; // ISO 8601 UTC
  kind: string;
  schedule_id: number | null;
  device_id: number | null;
  ok: boolean;
  detail: string;
  acknowledged: boolean;
}

export interface Status {
  alerts: HubEvent[]; // unacknowledged failures, newest first
  fading: number[]; // device ids with an active fade
  time: string; // ISO 8601, hub local time
  clock_synced: boolean | null; // NTP sync; null when the hub can't tell
}

export interface TuyaCloud {
  region: string;
  access_id: string;
  access_secret: string;
}

export interface Settings {
  lat: number;
  lon: number;
  tz: string;
  pin_set: boolean;
  tuya_cloud_set: boolean;
}

export interface SettingsInput {
  lat: number;
  lon: number;
  tz: string;
  /** Omit to keep the current PIN; "" removes it. */
  pin?: string;
  tuya_cloud?: TuyaCloud;
}

export interface HardwareCheckResult {
  device_id: number;
  name: string;
  ok: boolean;
  detail: string;
}
