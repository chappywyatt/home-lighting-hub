import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  applyScene,
  captureScene,
  createScene,
  getDevices,
  getGroups,
  getScenes,
  setDeviceState,
} from "../api";
import ColorControl, { DEFAULT_STATE } from "../components/ColorControl";
import Toggle from "../components/Toggle";
import { errorMessage, isControllable, plural } from "../lib";
import type { Device, Group, LightState, Scene } from "../types";
import { usePoll } from "../usePoll";

interface Props {
  /** null is the "Ungrouped" room. */
  groupId: number | null;
  onBack: () => void;
  onOpenSettings: () => void;
}

function statusText(d: Device): string | null {
  if (d.kind === "unsupported") return "Not supported";
  if (d.needs_key) return "Needs key refresh";
  if (!d.online) return "Offline";
  return null;
}

export default function Room({ groupId, onBack, onOpenSettings }: Props) {
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [devices, setDevices] = useState<Device[] | null>(null);
  const [scenes, setScenes] = useState<Scene[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [sceneName, setSceneName] = useState("");

  const load = useCallback(async () => {
    try {
      const [g, d] = await Promise.all([getGroups(), getDevices()]);
      setGroups(g);
      setDevices(d);
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);
  usePoll(load);

  useEffect(() => {
    let live = true;
    getScenes()
      .then((s) => live && setScenes(s))
      .catch((e: unknown) => live && setError(errorMessage(e)));
    return () => {
      live = false;
    };
  }, []);

  const title =
    groupId === null ? "Ungrouped" : (groups?.find((g) => g.id === groupId)?.name ?? "Room");
  const roomDevices = (devices ?? []).filter((d) => d.group_id === groupId);
  const roomIds = new Set(roomDevices.map((d) => d.id));
  const roomScenes = scenes.filter((s) => Object.keys(s.states).some((k) => roomIds.has(Number(k))));

  async function change(device: Device, patch: Partial<LightState>) {
    setDevices((prev) =>
      (prev ?? []).map((d) =>
        d.id === device.id
          ? { ...d, last_state: { ...(d.last_state ?? DEFAULT_STATE), ...patch } }
          : d,
      ),
    );
    try {
      const res = await setDeviceState(device.id, patch);
      if (!res.ok) setNotice(`${device.name} didn't respond`);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function apply(scene: Scene) {
    setNotice(`Applying ${scene.name}…`);
    try {
      const res = await applyScene(scene.id);
      setNotice(
        res.failed.length > 0
          ? `${scene.name} applied, but ${plural(res.failed.length, "light")} didn't respond`
          : `${scene.name} applied`,
      );
      void load();
    } catch (e) {
      setNotice(null);
      setError(errorMessage(e));
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    const name = sceneName.trim();
    if (!name) return;
    try {
      let scene: Scene;
      if (groupId !== null) {
        scene = await captureScene(name, groupId);
      } else {
        const states: Record<string, LightState> = {};
        for (const d of roomDevices) {
          if (isControllable(d) && d.last_state) states[String(d.id)] = d.last_state;
        }
        scene = await createScene({ name, states });
      }
      setScenes((prev) => [...prev, scene]);
      setSaving(false);
      setSceneName("");
      setNotice(`Saved “${scene.name}”`);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <main className="screen">
      <header className="screen-header">
        <button type="button" className="back" onClick={onBack}>
          <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
            <path
              d="M15 5l-7 7 7 7"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          Rooms
        </button>
        <h1>{title}</h1>
      </header>

      {error && <p className="status-line status-error">{error}</p>}
      {notice && <p className="status-line">{notice}</p>}

      <section className="scene-strip" aria-label="Scenes for this room">
        {roomScenes.map((s) => (
          <button key={s.id} type="button" className="chip" onClick={() => void apply(s)}>
            {s.name}
          </button>
        ))}
        {!saving && (
          <button type="button" className="chip chip-add" onClick={() => setSaving(true)}>
            Save as scene
          </button>
        )}
      </section>

      {saving && (
        <form className="card inline-form" onSubmit={save}>
          <label htmlFor="scene-name">Scene name</label>
          <input
            id="scene-name"
            className="text-input"
            value={sceneName}
            maxLength={60}
            autoFocus
            onChange={(e) => setSceneName(e.target.value)}
          />
          <p className="muted small">Saves how every light in {title} looks right now.</p>
          <div className="form-actions">
            <button type="button" className="btn btn-quiet" onClick={() => setSaving(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={!sceneName.trim()}>
              Save
            </button>
          </div>
        </form>
      )}

      {devices === null && !error && <p className="muted">Loading…</p>}
      {devices !== null && roomDevices.length === 0 && (
        <p className="empty">No lights in this room yet.</p>
      )}

      <div className="device-list">
        {roomDevices.map((d) => {
          const status = statusText(d);
          const usable = isControllable(d) && d.online && !d.needs_key;
          return (
            <div
              key={d.id}
              role="group"
              aria-label={d.name}
              className={usable ? "card device-card" : "card device-card device-unavailable"}
            >
              <div className="device-head">
                <h2>{d.name}</h2>
                {status && <span className="badge">{status}</span>}
              </div>

              {d.needs_key && (
                <p className="small">
                  This light's key changed.{" "}
                  <button type="button" className="link" onClick={onOpenSettings}>
                    Refresh keys in Settings
                  </button>
                </p>
              )}

              {d.kind === "plug" && (
                <div className="power-row">
                  <span className="power-text">{d.last_state?.power ? "On" : "Off"}</span>
                  <Toggle
                    checked={!!d.last_state?.power}
                    label={`${d.name} power`}
                    disabled={!usable}
                    onChange={(power) => void change(d, { power })}
                  />
                </div>
              )}

              {(d.kind === "color_light" || d.kind === "white_light") && (
                <ColorControl
                  name={d.name}
                  kind={d.kind}
                  state={d.last_state}
                  disabled={!usable}
                  onChange={(patch) => void change(d, patch)}
                />
              )}
            </div>
          );
        })}
      </div>
    </main>
  );
}
