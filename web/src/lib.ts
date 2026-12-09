// Small helpers shared by screens. Kept out of api.ts so tests can mock the
// API module wholesale without losing these.
import type { Device } from "./types";

/** Names of the schedules a delete would also remove (the hub's 409 reply), or null. */
export function blockingSchedules(e: unknown): string[] | null {
  if (!(e instanceof Error) || (e as { status?: unknown }).status !== 409) return null;
  const data = (e as { data?: unknown }).data;
  const names = data && typeof data === "object" ? (data as { schedules?: unknown }).schedules : null;
  return Array.isArray(names) ? names.map(String) : null;
}

export function errorMessage(e: unknown): string {
  if (e instanceof Error && e.message) return e.message;
  return "Something went wrong";
}

/** Devices that can be switched (everything except unsupported ones). */
export function isControllable(d: Device): boolean {
  return d.kind !== "unsupported";
}

/** Devices a room command can reach right now. */
export function isReachable(d: Device): boolean {
  return isControllable(d) && d.online && !d.needs_key;
}

export function isOn(d: Device): boolean {
  return isControllable(d) && !!d.last_state?.power;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}
