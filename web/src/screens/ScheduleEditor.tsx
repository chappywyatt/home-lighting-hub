import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { createSchedule, deleteSchedule, getGroups, getScenes, updateSchedule } from "../api";
import DayPicker from "../components/DayPicker";
import Segmented from "../components/Segmented";
import { errorMessage } from "../lib";
import { EVERY_DAY, WEEKDAYS } from "../scheduleText";
import type { Group, Scene, Schedule, ScheduleAction, ScheduleInput, ScheduleTrigger } from "../types";

export type Preset = "blank" | "wake" | "wind";

export const PRESETS: { id: Preset; title: string; description: string }[] = [
  { id: "blank", title: "Blank", description: "Start from nothing" },
  { id: "wake", title: "Wake-up fade", description: "Weekdays at 6:30 AM, fade in over 30 min" },
  { id: "wind", title: "Wind-down fade", description: "Every day, 1 hr after sunset, fade over 45 min" },
];

/** Form state. Numbers are kept as text so fields can be cleared while typing. */
interface Draft {
  name: string;
  enabled: boolean;
  trigger: ScheduleTrigger;
  time: string;
  offset: string; // minutes, 0-180
  direction: "before" | "after";
  days: number[];
  action: ScheduleAction;
  sceneId: string;
  groupId: string;
  fade: string; // minutes, 1-180
}

const BLANK: Draft = {
  name: "",
  enabled: true,
  trigger: "fixed",
  time: "",
  offset: "0",
  direction: "before",
  days: [...EVERY_DAY],
  action: "scene",
  sceneId: "",
  groupId: "",
  fade: "30",
};

function presetDraft(preset: Preset): Draft {
  switch (preset) {
    case "wake":
      return { ...BLANK, name: "Wake up", time: "06:30", days: [...WEEKDAYS], action: "fade", fade: "30" };
    case "wind":
      return {
        ...BLANK,
        name: "Wind down",
        trigger: "sunset",
        offset: "60",
        direction: "after",
        action: "fade",
        fade: "45",
      };
    default:
      return { ...BLANK };
  }
}

function scheduleDraft(s: Schedule): Draft {
  return {
    name: s.name,
    enabled: s.enabled,
    trigger: s.trigger,
    time: s.time ?? "",
    offset: String(Math.abs(s.offset_min)),
    direction: s.offset_min < 0 ? "before" : "after",
    days: [...s.days],
    action: s.action,
    sceneId: s.scene_id === null ? "" : String(s.scene_id),
    groupId: s.group_id === null ? "" : String(s.group_id),
    fade: String(s.fade_minutes || 30),
  };
}

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

function wholeIn(text: string, min: number, max: number): boolean {
  if (!/^\d+$/.test(text.trim())) return false;
  const n = Number(text);
  return n >= min && n <= max;
}

const usesScene = (a: ScheduleAction) => a === "scene" || a === "fade";

/** First thing stopping the form from being saved (Task 7's rules), or null. */
function problem(d: Draft, scenes: Scene[], groups: Group[]): string | null {
  if (!d.name.trim()) return "Give the schedule a name.";
  if (d.trigger === "fixed" && !HHMM.test(d.time)) return "Choose a time.";
  if (d.trigger !== "fixed" && !wholeIn(d.offset, 0, 180)) return "Offset must be 0 to 180 minutes.";
  if (d.days.length === 0) return "Choose at least one day.";
  if (usesScene(d.action) && !scenes.some((s) => String(s.id) === d.sceneId)) return "Choose a scene.";
  if (!usesScene(d.action) && !groups.some((g) => String(g.id) === d.groupId)) return "Choose a room.";
  if (d.action === "fade" && !wholeIn(d.fade, 1, 180)) return "Fade length must be 1 to 180 minutes.";
  return null;
}

function toInput(d: Draft): ScheduleInput {
  const offset = Number(d.offset);
  return {
    name: d.name.trim(),
    enabled: d.enabled,
    trigger: d.trigger,
    time: d.trigger === "fixed" ? d.time : null,
    offset_min: d.trigger === "fixed" ? 0 : d.direction === "before" ? -offset : offset,
    days: [...d.days].sort((a, b) => a - b),
    action: d.action,
    scene_id: usesScene(d.action) ? Number(d.sceneId) : null,
    group_id: usesScene(d.action) ? null : Number(d.groupId),
    fade_minutes: d.action === "fade" ? Number(d.fade) : 0,
  };
}

const TRIGGERS = [
  ["fixed", "At a time"],
  ["sunrise", "Sunrise"],
  ["sunset", "Sunset"],
] as const;

const ACTIONS = [
  ["scene", "Apply scene"],
  ["fade", "Fade to scene"],
  ["on", "Turn on"],
  ["off", "Turn off"],
] as const;

const DIRECTIONS = [
  ["before", "Before"],
  ["after", "After"],
] as const;

interface Props {
  /** Edit this schedule; omit to create a new one from `preset`. */
  schedule?: Schedule;
  preset?: Preset;
  onSaved: (s: Schedule) => void;
  onDeleted: (id: number) => void;
  onCancel: () => void;
}

export default function ScheduleEditor({ schedule, preset = "blank", onSaved, onDeleted, onCancel }: Props) {
  const uid = useId();
  const [draft, setDraft] = useState<Draft>(() => (schedule ? scheduleDraft(schedule) : presetDraft(preset)));
  const [scenes, setScenes] = useState<Scene[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    let live = true;
    Promise.all([getScenes(), getGroups()])
      .then(([s, g]) => {
        if (!live) return;
        setScenes(s);
        setGroups(g);
      })
      .catch((e: unknown) => live && setLoadError(errorMessage(e)));
    return () => {
      live = false;
    };
  }, []);

  const set = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setSaveError(null);
  };

  const blocker = problem(draft, scenes, groups);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (blocker || busy) return;
    setBusy(true);
    setSaveError(null);
    try {
      const body = toInput(draft);
      const result = schedule ? await updateSchedule(schedule.id, body) : await createSchedule(body);
      onSaved(result);
    } catch (err) {
      setSaveError(errorMessage(err));
      setBusy(false);
    }
  }

  async function remove() {
    if (!schedule) return;
    setBusy(true);
    try {
      await deleteSchedule(schedule.id);
      onDeleted(schedule.id);
    } catch (err) {
      setSaveError(errorMessage(err));
      setConfirmDelete(false);
      setBusy(false);
    }
  }

  return (
    <main className="screen">
      <button type="button" className="back" onClick={onCancel}>
        <span aria-hidden="true">‹</span> Schedules
      </button>
      <header className="screen-header">
        <h1>{schedule ? "Edit schedule" : "New schedule"}</h1>
      </header>
      {loadError && <p className="status-line status-error">{loadError}</p>}

      <form className="editor" onSubmit={(e) => void save(e)} noValidate>
        <section className="card form-section">
          <label className="field">
            <span className="field-label">Name</span>
            <input
              className="text-input"
              value={draft.name}
              maxLength={60}
              onChange={(e) => set({ name: e.target.value })}
            />
          </label>
        </section>

        <section className="card form-section" aria-labelledby="when-title">
          <h2 id="when-title" className="section-title">
            When
          </h2>
          <Segmented
            label="Trigger"
            className="segmented-3"
            value={draft.trigger}
            options={TRIGGERS}
            onChange={(trigger) => set({ trigger })}
          />
          {draft.trigger === "fixed" ? (
            <label className="field">
              <span className="field-label">Time</span>
              <input
                className="text-input"
                type="time"
                value={draft.time}
                onChange={(e) => set({ time: e.target.value })}
              />
            </label>
          ) : (
            <div className="offset-row">
              <label className="field offset-minutes">
                <span className="field-label">Minutes</span>
                <input
                  className="text-input"
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={180}
                  value={draft.offset}
                  onChange={(e) => set({ offset: e.target.value })}
                />
              </label>
              <div className="field offset-direction">
                <span className="field-label" aria-hidden="true">
                  Before or after
                </span>
                <Segmented
                  label={`Before or after ${draft.trigger}`}
                  value={draft.direction}
                  options={DIRECTIONS}
                  onChange={(direction) => set({ direction })}
                />
              </div>
            </div>
          )}
          <div className="field">
            <span className="field-label">Days</span>
            <DayPicker value={draft.days} onChange={(days) => set({ days })} />
          </div>
        </section>

        <section className="card form-section" aria-labelledby="what-title">
          <h2 id="what-title" className="section-title">
            What
          </h2>
          <Segmented
            label="Action"
            className="segmented-2x2"
            value={draft.action}
            options={ACTIONS}
            onChange={(action) => set({ action })}
          />
          {usesScene(draft.action) ? (
            <div className="field">
              <label htmlFor={`${uid}-scene`} className="field-label">
                Scene
              </label>
              <select
                id={`${uid}-scene`}
                className="text-input select"
                value={draft.sceneId}
                onChange={(e) => set({ sceneId: e.target.value })}
              >
                <option value="">Choose a scene</option>
                {scenes.map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.name}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div className="field">
              <label htmlFor={`${uid}-room`} className="field-label">
                Room
              </label>
              <select
                id={`${uid}-room`}
                className="text-input select"
                value={draft.groupId}
                onChange={(e) => set({ groupId: e.target.value })}
              >
                <option value="">Choose a room</option>
                {groups.map((g) => (
                  <option key={g.id} value={String(g.id)}>
                    {g.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          {usesScene(draft.action) && scenes.length === 0 && !loadError && (
            <p className="muted small">No scenes yet. Open a room and tap “Save as scene”.</p>
          )}
          {draft.action === "fade" && (
            <label className="field">
              <span className="field-label">Fade length (minutes)</span>
              <input
                className="text-input"
                type="number"
                inputMode="numeric"
                min={1}
                max={180}
                value={draft.fade}
                onChange={(e) => set({ fade: e.target.value })}
              />
            </label>
          )}
        </section>

        {saveError && (
          <p className="status-line status-error" role="alert">
            {saveError}
          </p>
        )}
        {blocker && <p className="status-line">{blocker}</p>}

        <div className="form-actions">
          <button type="button" className="btn btn-quiet" onClick={onCancel}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary" disabled={blocker !== null || busy}>
            Save
          </button>
        </div>

        {schedule &&
          (confirmDelete ? (
            <div className="card confirm-row">
              <span>Delete this schedule?</span>
              <div className="form-actions">
                <button type="button" className="btn btn-quiet" onClick={() => setConfirmDelete(false)}>
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={busy}
                  onClick={() => void remove()}
                >
                  Delete
                </button>
              </div>
            </div>
          ) : (
            <button type="button" className="btn btn-danger btn-wide" onClick={() => setConfirmDelete(true)}>
              Delete schedule
            </button>
          ))}
      </form>
    </main>
  );
}
