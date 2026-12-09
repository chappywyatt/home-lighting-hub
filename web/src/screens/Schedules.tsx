import { useCallback, useEffect, useState } from "react";
import { getGroups, getScenes, getSchedules, updateSchedule } from "../api";
import Toggle from "../components/Toggle";
import { errorMessage } from "../lib";
import { describeSchedule, formatNextFire, scheduleInput } from "../scheduleText";
import type { Schedule } from "../types";
import ScheduleEditor, { PRESETS } from "./ScheduleEditor";
import type { Preset } from "./ScheduleEditor";

type View =
  | { kind: "list" }
  | { kind: "choose" }
  | { kind: "new"; preset: Preset }
  | { kind: "edit"; schedule: Schedule };

function WarningMark({ result }: { result: Schedule["last_result"] }) {
  if (result !== "partial" && result !== "failed") return null;
  const label = result === "partial" ? "Last run partly failed" : "Last run failed";
  return (
    <span className="warning-mark">
      <svg role="img" aria-label={label} viewBox="0 0 24 24" width="18" height="18">
        <path d="M12 3 2 21h20L12 3Z" fill="currentColor" />
        <path d="M12 10v5M12 18v.01" stroke="var(--surface)" strokeWidth="2.2" strokeLinecap="round" />
      </svg>
      <span aria-hidden="true">{label}</span>
    </span>
  );
}

export default function Schedules() {
  const [schedules, setSchedules] = useState<Schedule[] | null>(null);
  const [sceneNames, setSceneNames] = useState(new Map<number, string>());
  const [roomNames, setRoomNames] = useState(new Map<number, string>());
  const [error, setError] = useState<string | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});
  const [view, setView] = useState<View>({ kind: "list" });

  const load = useCallback(() => {
    let live = true;
    Promise.all([getSchedules(), getScenes(), getGroups()])
      .then(([sch, sc, gr]) => {
        if (!live) return;
        setSchedules(sch);
        setSceneNames(new Map(sc.map((s) => [s.id, s.name])));
        setRoomNames(new Map(gr.map((g) => [g.id, g.name])));
        setError(null);
      })
      .catch((e: unknown) => live && setError(errorMessage(e)));
    return () => {
      live = false;
    };
  }, []);

  // Reload whenever the list is shown (first visit and after leaving the editor).
  useEffect(() => {
    if (view.kind === "list") return load();
  }, [view.kind, load]);

  async function setEnabled(s: Schedule, enabled: boolean) {
    const replace = (next: Schedule) =>
      setSchedules((prev) => (prev ?? []).map((x) => (x.id === next.id ? next : x)));
    replace({ ...s, enabled });
    setRowErrors((m) => ({ ...m, [s.id]: "" }));
    try {
      replace(await updateSchedule(s.id, { ...scheduleInput(s), enabled }));
    } catch (e) {
      replace(s);
      setRowErrors((m) => ({ ...m, [s.id]: errorMessage(e) }));
    }
  }

  if (view.kind === "new" || view.kind === "edit") {
    return (
      <ScheduleEditor
        key={view.kind === "edit" ? view.schedule.id : view.preset}
        schedule={view.kind === "edit" ? view.schedule : undefined}
        preset={view.kind === "new" ? view.preset : undefined}
        onSaved={() => setView({ kind: "list" })}
        onDeleted={() => setView({ kind: "list" })}
        onCancel={() => setView({ kind: "list" })}
      />
    );
  }

  return (
    <main className="screen">
      <header className="screen-header">
        <h1>Schedules</h1>
      </header>

      {view.kind === "choose" ? (
        <section className="card chooser" aria-labelledby="chooser-title">
          <h2 id="chooser-title" className="section-title">
            Start from
          </h2>
          {PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              className="choice"
              onClick={() => setView({ kind: "new", preset: p.id })}
            >
              <span className="choice-title">{p.title}</span>
              <span className="muted small">{p.description}</span>
            </button>
          ))}
          <button type="button" className="btn btn-quiet" onClick={() => setView({ kind: "list" })}>
            Cancel
          </button>
        </section>
      ) : (
        <button
          type="button"
          className="btn btn-primary btn-wide"
          onClick={() => setView({ kind: "choose" })}
        >
          New schedule
        </button>
      )}

      {error && <p className="status-line status-error">{error}</p>}
      {schedules === null && !error && <p className="muted">Loading…</p>}
      {schedules !== null && schedules.length === 0 && (
        <p className="empty">No schedules yet. Tap “New schedule” to add one.</p>
      )}

      <div className="schedule-list">
        {(schedules ?? []).map((s) => (
          <div
            key={s.id}
            role="group"
            aria-label={s.name}
            className={`card schedule-card${s.enabled ? "" : " schedule-off"}`}
          >
            <div className="schedule-main">
              <button
                type="button"
                className="schedule-open"
                onClick={() => setView({ kind: "edit", schedule: s })}
              >
                <span className="schedule-name">{s.name}</span>
                <span className="schedule-summary">{describeSchedule(s, sceneNames, roomNames)}</span>
              </button>
              <div className="schedule-meta small">
                <WarningMark result={s.last_result} />
                <span className="muted">
                  {s.enabled
                    ? s.next_fire
                      ? `Next: ${formatNextFire(s.next_fire)}`
                      : "Not scheduled"
                    : "Off"}
                </span>
              </div>
              {rowErrors[s.id] && <p className="small status-error">{rowErrors[s.id]}</p>}
            </div>
            <Toggle
              checked={s.enabled}
              label={`${s.name} enabled`}
              onChange={(on) => void setEnabled(s, on)}
            />
          </div>
        ))}
      </div>
    </main>
  );
}
