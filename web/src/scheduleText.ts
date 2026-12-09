// Plain-language text for schedules. Days are 0 = Monday ... 6 = Sunday.
import type { Schedule, ScheduleInput } from "./types";

export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export const EVERY_DAY = [0, 1, 2, 3, 4, 5, 6];
export const WEEKDAYS = [0, 1, 2, 3, 4];
export const WEEKENDS = [5, 6];

export function sameDays(a: number[], b: number[]): boolean {
  const x = [...new Set(a)].sort();
  const y = [...new Set(b)].sort();
  return x.length === y.length && x.every((d, i) => d === y[i]);
}

export function describeDays(days: number[]): string {
  if (sameDays(days, EVERY_DAY)) return "Every day";
  if (sameDays(days, WEEKDAYS)) return "Weekdays";
  if (sameDays(days, WEEKENDS)) return "Weekends";
  if (days.length === 0) return "No days";
  return [...new Set(days)]
    .sort()
    .map((d) => DAY_SHORT[d])
    .join(", ");
}

/** "06:30" -> "6:30 AM", "21:05" -> "9:05 PM". */
export function formatTime12(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  const suffix = h < 12 ? "AM" : "PM";
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:${String(m).padStart(2, "0")} ${suffix}`;
}

/** 30 -> "30 min", 60 -> "1 hr", 90 -> "1 hr 30 min". */
export function formatDuration(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m === 0 ? `${h} hr` : `${h} hr ${m} min`;
}

/** "At sunrise", "30 min before sunset", "1 hr after sunset". */
export function describeSun(event: "sunrise" | "sunset", offsetMin: number): string {
  if (offsetMin === 0) return `At ${event}`;
  return `${formatDuration(Math.abs(offsetMin))} ${offsetMin < 0 ? "before" : "after"} ${event}`;
}

function describeWhen(s: Schedule): string {
  const days = describeDays(s.days);
  if (s.trigger === "fixed") return `${days} at ${s.time ? formatTime12(s.time) : "?"}`;
  if (s.offset_min === 0) return `${days} at ${s.trigger}`;
  return `${days}, ${describeSun(s.trigger, s.offset_min)}`;
}

function describeAction(
  s: Schedule,
  sceneNames: Map<number, string>,
  roomNames: Map<number, string>,
): string {
  const scene = (s.scene_id !== null && sceneNames.get(s.scene_id)) || "a missing scene";
  const room = (s.group_id !== null && roomNames.get(s.group_id)) || "a missing room";
  switch (s.action) {
    case "fade":
      return `fade to ${scene} over ${formatDuration(s.fade_minutes)}`;
    case "scene":
      return `apply ${scene}`;
    case "on":
      return `turn on ${room}`;
    case "off":
      return `turn off ${room}`;
  }
}

/** "Weekdays at 6:30 AM, fade to Morning over 30 min". */
export function describeSchedule(
  s: Schedule,
  sceneNames: Map<number, string>,
  roomNames: Map<number, string>,
): string {
  return `${describeWhen(s)}, ${describeAction(s, sceneNames, roomNames)}`;
}

/**
 * Short next-run text in the hub's own wall-clock time ("Tue 6:30 AM").
 * The hub sends ISO 8601 with its local offset; reading the wall-clock part
 * directly keeps the text in the hub's timezone whatever the phone's is.
 */
export function formatNextFire(iso: string | null): string {
  if (!iso) return "Not scheduled";
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  if (!m) return "Not scheduled";
  const [, y, mo, d, hh, mm] = m;
  const weekday = new Date(Date.UTC(Number(y), Number(mo) - 1, Number(d))).getUTCDay(); // 0 = Sunday
  const name = DAY_SHORT[(weekday + 6) % 7];
  return `${name} ${formatTime12(`${hh}:${mm}`)}`;
}

/** The PUT body for an existing schedule (everything but id, last_result, next_fire). */
export function scheduleInput(s: Schedule): ScheduleInput {
  return {
    name: s.name,
    enabled: s.enabled,
    trigger: s.trigger,
    time: s.time,
    offset_min: s.offset_min,
    days: s.days,
    action: s.action,
    scene_id: s.scene_id,
    group_id: s.group_id,
    fade_minutes: s.fade_minutes,
  };
}
