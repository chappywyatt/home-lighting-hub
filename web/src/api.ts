// Typed client for the hub's JSON API (all routes live under /api).
// Every request carries X-Hub-Pin when a PIN is stored. A 401 asks the
// registered PIN handler (the in-page prompt in App) for a PIN and retries.
import type {
  ActionResult,
  Candidate,
  Device,
  DevicePatch,
  Group,
  HardwareCheckResult,
  HubEvent,
  LightState,
  Scene,
  SceneInput,
  Schedule,
  ScheduleInput,
  Settings,
  SettingsInput,
  Status,
} from "./types";

const BASE = "/api";
const PIN_KEY = "hub-pin";
const PIN_HEADER = "X-Hub-Pin";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: string,
    /** The parsed JSON error body, when there was one. */
    public readonly data?: unknown,
  ) {
    super(detail);
    this.name = "ApiError";
  }
}

// --- PIN storage: localStorage when available, memory otherwise ------------

let memoryPin: string | null = null;

export function getPin(): string | null {
  try {
    const stored = window.localStorage.getItem(PIN_KEY);
    if (stored !== null) return stored;
  } catch {
    // Private mode or storage disabled: fall back to memory.
  }
  return memoryPin;
}

export function setPin(pin: string): void {
  memoryPin = pin;
  try {
    window.localStorage.setItem(PIN_KEY, pin);
  } catch {
    // Memory copy is enough for this session.
  }
}

export function clearPin(): void {
  memoryPin = null;
  try {
    window.localStorage.removeItem(PIN_KEY);
  } catch {
    // Nothing stored.
  }
}

/** Asked for a PIN after a 401. Resolve with the PIN, or null to give up. */
export type PinHandler = (wrongPin: boolean) => Promise<string | null>;

let pinHandler: PinHandler | null = null;
let pendingPin: Promise<string | null> | null = null;

export function setPinHandler(handler: PinHandler | null): void {
  pinHandler = handler;
}

// Several requests can fail with 401 at once (polling): share one prompt.
function askForPin(wrongPin: boolean): Promise<string | null> {
  if (!pinHandler) return Promise.resolve(null);
  if (!pendingPin) {
    pendingPin = pinHandler(wrongPin).finally(() => {
      pendingPin = null;
    });
  }
  return pendingPin;
}

// --- core request -----------------------------------------------------------

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  for (;;) {
    const pinUsed = getPin();
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (pinUsed) headers[PIN_HEADER] = pinUsed;

    let res: Response;
    try {
      res = await fetch(BASE + path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, "Can't reach the hub");
    }

    if (res.status === 401) {
      const pin = await askForPin(pinUsed !== null);
      if (pin === null) throw new ApiError(401, "PIN required");
      setPin(pin);
      continue;
    }
    if (!res.ok) {
      const data = await res.json().catch(() => undefined);
      throw new ApiError(res.status, errorDetail(res.status, data), data);
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }
}

function errorDetail(status: number, body: unknown): string {
  const detail = body && typeof body === "object" ? (body as { detail?: unknown }).detail : undefined;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{msg, loc, ...}]
    return detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : String(d)))
      .join("; ");
  }
  return `Request failed (${status})`;
}

const forceQuery = (force: boolean) => (force ? "?force=true" : "");

// --- devices ----------------------------------------------------------------

export const getDevices = () => request<Device[]>("GET", "/devices");
/** Sync keys from the Tuya cloud and list devices that can be added. */
export const syncDevices = () => request<Candidate[]>("POST", "/devices/sync");
export const addDevice = (tuya_id: string) => request<Device>("POST", "/devices", { tuya_id });
export const updateDevice = (id: number, patch: DevicePatch) =>
  request<Device>("PATCH", `/devices/${id}`, patch);
export const deleteDevice = (id: number) => request<void>("DELETE", `/devices/${id}`);
/** Partial state, merged over the device's last state by the hub. */
export const setDeviceState = (id: number, state: Partial<LightState>) =>
  request<{ ok: boolean }>("POST", `/devices/${id}/state`, state);

// --- groups (rooms) ---------------------------------------------------------

export const getGroups = () => request<Group[]>("GET", "/groups");
export const createGroup = (name: string) => request<Group>("POST", "/groups", { name });
export const renameGroup = (id: number, name: string) =>
  request<Group>("PATCH", `/groups/${id}`, { name });
/** Without `force`, fails with 409 (ApiError.data.schedules) if schedules use the room. */
export const deleteGroup = (id: number, force = false) =>
  request<void>("DELETE", `/groups/${id}${forceQuery(force)}`);
export const setGroupPower = (id: number, on: boolean) =>
  request<ActionResult>("POST", `/groups/${id}/power`, { on });

// --- scenes -----------------------------------------------------------------

export const getScenes = () => request<Scene[]>("GET", "/scenes");
export const createScene = (scene: SceneInput) => request<Scene>("POST", "/scenes", scene);
export const updateScene = (id: number, scene: SceneInput) =>
  request<Scene>("PUT", `/scenes/${id}`, scene);
/** Without `force`, fails with 409 (ApiError.data.schedules) if schedules use the scene. */
export const deleteScene = (id: number, force = false) =>
  request<void>("DELETE", `/scenes/${id}${forceQuery(force)}`);
/** Save the current state of every light in a room as a new scene. */
export const captureScene = (name: string, group_id: number) =>
  request<Scene>("POST", "/scenes/capture", { name, group_id });
export const applyScene = (id: number) => request<ActionResult>("POST", `/scenes/${id}/apply`);

// --- schedules --------------------------------------------------------------

export const getSchedules = () => request<Schedule[]>("GET", "/schedules");
export const createSchedule = (schedule: ScheduleInput) =>
  request<Schedule>("POST", "/schedules", schedule);
export const updateSchedule = (id: number, schedule: ScheduleInput) =>
  request<Schedule>("PUT", `/schedules/${id}`, schedule);
export const deleteSchedule = (id: number) => request<void>("DELETE", `/schedules/${id}`);

// --- status, events, settings, hardware check ------------------------------

export const getStatus = () => request<Status>("GET", "/status");
export const getEvents = () => request<HubEvent[]>("GET", "/events");
export const ackEvent = (id: number) => request<void>("POST", `/events/${id}/ack`);
export const getSettings = () => request<Settings>("GET", "/settings");
export const saveSettings = (settings: SettingsInput) =>
  request<Settings>("PUT", "/settings", settings);
export const hardwareCheck = () => request<HardwareCheckResult[]>("POST", "/hardware-check");
