import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { applyScene, deleteScene, getScenes, updateScene } from "../api";
import { blockingSchedules, errorMessage, plural } from "../lib";
import type { Scene } from "../types";

type RowMode =
  | { kind: "view" }
  | { kind: "rename"; draft: string }
  // `schedules`: set once the hub said deleting also deletes these schedules.
  | { kind: "confirm-delete"; schedules?: string[] };

export default function Scenes() {
  const [scenes, setScenes] = useState<Scene[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [messages, setMessages] = useState<Record<number, string>>({});
  const [modes, setModes] = useState<Record<number, RowMode>>({});

  useEffect(() => {
    let live = true;
    getScenes()
      .then((s) => live && setScenes(s))
      .catch((e: unknown) => live && setError(errorMessage(e)));
    return () => {
      live = false;
    };
  }, []);

  const say = (id: number, text: string) => setMessages((m) => ({ ...m, [id]: text }));
  const setMode = (id: number, mode: RowMode) => setModes((m) => ({ ...m, [id]: mode }));

  async function apply(scene: Scene) {
    say(scene.id, "Applying…");
    try {
      const res = await applyScene(scene.id);
      say(
        scene.id,
        res.failed.length > 0
          ? `Applied, but ${plural(res.failed.length, "light")} didn't respond`
          : "Applied",
      );
    } catch (e) {
      say(scene.id, errorMessage(e));
    }
  }

  async function rename(e: FormEvent, scene: Scene, draft: string) {
    e.preventDefault();
    const name = draft.trim();
    if (!name) return;
    try {
      const updated = await updateScene(scene.id, { name, states: scene.states });
      setScenes((prev) => (prev ?? []).map((s) => (s.id === scene.id ? updated : s)));
      setMode(scene.id, { kind: "view" });
      say(scene.id, "");
    } catch (err) {
      say(scene.id, errorMessage(err));
    }
  }

  async function remove(scene: Scene, force: boolean) {
    try {
      await (force ? deleteScene(scene.id, true) : deleteScene(scene.id));
      setScenes((prev) => (prev ?? []).filter((s) => s.id !== scene.id));
    } catch (e) {
      const schedules = force ? null : blockingSchedules(e);
      if (schedules) {
        setMode(scene.id, { kind: "confirm-delete", schedules });
        return;
      }
      setMode(scene.id, { kind: "view" });
      say(scene.id, errorMessage(e));
    }
  }

  return (
    <main className="screen">
      <header className="screen-header">
        <h1>Scenes</h1>
      </header>

      {error && <p className="status-line status-error">{error}</p>}
      {scenes === null && !error && <p className="muted">Loading…</p>}
      {scenes !== null && scenes.length === 0 && (
        <p className="empty">No scenes yet. Open a room and tap “Save as scene”.</p>
      )}

      <div className="scene-list">
        {(scenes ?? []).map((scene) => {
          const mode = modes[scene.id] ?? { kind: "view" };
          const count = Object.keys(scene.states).length;
          const message = messages[scene.id];
          return (
            <div key={scene.id} role="group" aria-label={scene.name} className="card scene-card">
              {mode.kind === "rename" ? (
                <form className="inline-form" onSubmit={(e) => void rename(e, scene, mode.draft)}>
                  <label htmlFor={`rename-${scene.id}`}>New name</label>
                  <input
                    id={`rename-${scene.id}`}
                    className="text-input"
                    value={mode.draft}
                    maxLength={60}
                    autoFocus
                    onChange={(e) => setMode(scene.id, { kind: "rename", draft: e.target.value })}
                  />
                  <div className="form-actions">
                    <button
                      type="button"
                      className="btn btn-quiet"
                      onClick={() => setMode(scene.id, { kind: "view" })}
                    >
                      Cancel
                    </button>
                    <button type="submit" className="btn btn-primary" disabled={!mode.draft.trim()}>
                      Save
                    </button>
                  </div>
                </form>
              ) : (
                <>
                  <div className="scene-head">
                    <h2>{scene.name}</h2>
                    <span className="muted small">{plural(count, "light")}</span>
                  </div>
                  {mode.kind === "confirm-delete" ? (
                    <div className="form-actions">
                      <span className="small">
                        {mode.schedules
                          ? `This also deletes schedules: ${mode.schedules.join(", ")}`
                          : "Delete this scene?"}
                      </span>
                      <button
                        type="button"
                        className="btn btn-quiet"
                        onClick={() => setMode(scene.id, { kind: "view" })}
                      >
                        Keep
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        onClick={() => void remove(scene, mode.schedules !== undefined)}
                      >
                        {mode.schedules ? "Delete scene and schedules" : "Delete"}
                      </button>
                    </div>
                  ) : (
                    <div className="scene-actions">
                      <button type="button" className="btn btn-primary" onClick={() => void apply(scene)}>
                        Apply
                      </button>
                      <button
                        type="button"
                        className="btn btn-quiet"
                        onClick={() => setMode(scene.id, { kind: "rename", draft: scene.name })}
                      >
                        Rename
                      </button>
                      <button
                        type="button"
                        className="btn btn-quiet"
                        onClick={() => setMode(scene.id, { kind: "confirm-delete" })}
                      >
                        Delete
                      </button>
                    </div>
                  )}
                </>
              )}
              {message && (
                <p className="small scene-message" aria-live="polite">
                  {message}
                </p>
              )}
            </div>
          );
        })}
      </div>
    </main>
  );
}
