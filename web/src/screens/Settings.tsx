import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode, RefObject } from "react";
import {
  ApiError,
  addDevice,
  clearPin,
  createGroup,
  deleteDevice,
  deleteGroup,
  getDevices,
  getEvents,
  getGroups,
  getSettings,
  getStatus,
  hardwareCheck,
  renameGroup,
  saveSettings,
  setPin,
  syncDevices,
  updateDevice,
} from "../api";
import { blockingSchedules, errorMessage } from "../lib";
import type {
  Candidate,
  Device,
  DeviceKind,
  Group,
  HardwareCheckResult,
  HubEvent,
  Settings as SettingsT,
  SettingsInput,
} from "../types";

export type SettingsFocus = "add-devices";

const KIND_LABEL: Record<DeviceKind, string> = {
  color_light: "Color light",
  white_light: "White light",
  plug: "Plug",
  unsupported: "Unsupported device",
};

function deviceStatus(d: Device): string {
  if (d.kind === "unsupported") return "Unsupported";
  if (d.needs_key) return "Needs key refresh";
  return d.online ? "Online" : "Offline";
}

/** Location fields every PUT /settings must carry. */
const base = (s: SettingsT): SettingsInput => ({ lat: s.lat, lon: s.lon, tz: s.tz });

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="card settings-section" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="section-title">
        {title}
      </h2>
      {children}
    </section>
  );
}

function ConfirmRow({
  question,
  action,
  onConfirm,
  onCancel,
}: {
  question: string;
  action: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div className="form-actions">
      <span className="small">{question}</span>
      <button type="button" className="btn btn-quiet" onClick={onCancel}>
        Cancel
      </button>
      <button type="button" className="btn btn-danger" onClick={onConfirm}>
        {action}
      </button>
    </div>
  );
}

// --- devices -----------------------------------------------------------------

type RowMode =
  | { kind: "view" }
  | { kind: "rename"; draft: string }
  // `schedules`: set once the hub said deleting also deletes these schedules.
  | { kind: "confirm"; schedules?: string[] };

function DeviceRow({
  device,
  groups,
  onChanged,
  onRemoved,
}: {
  device: Device;
  groups: Group[];
  onChanged: (d: Device) => void;
  onRemoved: (id: number) => void;
}) {
  const [mode, setMode] = useState<RowMode>({ kind: "view" });
  const [error, setError] = useState<string | null>(null);

  async function run(fn: () => Promise<void>) {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const rename = (e: FormEvent, draft: string) => {
    e.preventDefault();
    const name = draft.trim();
    if (!name) return;
    void run(async () => {
      onChanged(await updateDevice(device.id, { name }));
      setMode({ kind: "view" });
    });
  };

  const setRoom = (value: string) =>
    void run(async () => {
      onChanged(await updateDevice(device.id, { group_id: value === "" ? null : Number(value) }));
    });

  const remove = () =>
    void run(async () => {
      await deleteDevice(device.id);
      onRemoved(device.id);
    });

  const status = deviceStatus(device);
  return (
    <div role="group" aria-label={device.name} className="settings-row">
      {mode.kind === "rename" ? (
        <form className="inline-form" onSubmit={(e) => rename(e, mode.draft)}>
          <label htmlFor={`device-name-${device.id}`}>New name</label>
          <input
            id={`device-name-${device.id}`}
            className="text-input"
            value={mode.draft}
            maxLength={60}
            autoFocus
            onChange={(e) => setMode({ kind: "rename", draft: e.target.value })}
          />
          <div className="form-actions">
            <button type="button" className="btn btn-quiet" onClick={() => setMode({ kind: "view" })}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={!mode.draft.trim()}>
              Save
            </button>
          </div>
        </form>
      ) : (
        <>
          <div className="row-head">
            <span className="row-title">{device.name}</span>
            <span className={`badge${status === "Online" ? " badge-ok" : ""}`}>{status}</span>
          </div>
          <span className="muted small">
            {KIND_LABEL[device.kind]}
            {device.address ? ` · ${device.address}` : ""}
          </span>
          <div className="field">
            <label htmlFor={`device-room-${device.id}`} className="field-label small">
              Room
            </label>
            <select
              id={`device-room-${device.id}`}
              className="text-input select"
              value={device.group_id === null ? "" : String(device.group_id)}
              onChange={(e) => setRoom(e.target.value)}
            >
              <option value="">No room</option>
              {groups.map((g) => (
                <option key={g.id} value={String(g.id)}>
                  {g.name}
                </option>
              ))}
            </select>
          </div>
          {mode.kind === "confirm" ? (
            <ConfirmRow
              question="Remove this device?"
              action="Remove"
              onConfirm={remove}
              onCancel={() => setMode({ kind: "view" })}
            />
          ) : (
            <div className="row-actions">
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() => setMode({ kind: "rename", draft: device.name })}
              >
                Rename
              </button>
              <button type="button" className="btn btn-quiet" onClick={() => setMode({ kind: "confirm" })}>
                Remove
              </button>
            </div>
          )}
        </>
      )}
      {error && <p className="small status-error">{error}</p>}
    </div>
  );
}

// --- add devices -------------------------------------------------------------

function AddDevices({
  sectionRef,
  onAdded,
  onSynced,
}: {
  sectionRef: RefObject<HTMLDivElement>;
  onAdded: (d: Device) => void;
  onSynced: () => void;
}) {
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ReactNode>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function sync() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      setCandidates(await syncDevices());
      onSynced(); // keys may have been refreshed
    } catch (e) {
      if (e instanceof ApiError && e.status === 400 && /credentials/i.test(e.detail)) {
        setError(
          <>
            Tuya credentials not set. Set up the Tuya connection below first.{" "}
            <button
              type="button"
              className="link"
              onClick={() => document.getElementById("tuya")?.scrollIntoView?.({ block: "start" })}
            >
              Go to Tuya connection
            </button>
          </>,
        );
      } else {
        setError(errorMessage(e));
      }
    } finally {
      setBusy(false);
    }
  }

  async function add(c: Candidate) {
    setError(null);
    try {
      const device = await addDevice(c.tuya_id);
      setCandidates((prev) => (prev ?? []).filter((x) => x.tuya_id !== c.tuya_id));
      setMessage(`Added ${device.name}`);
      onAdded(device);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <div ref={sectionRef} className="section-body">
      <button type="button" className="btn btn-primary btn-wide" disabled={busy} onClick={() => void sync()}>
        Sync from Smart Life
      </button>
      <p className="muted small">After re-pairing a light in Smart Life, sync again to refresh its key.</p>
      {busy && <p className="muted small">Syncing…</p>}
      {error && (
        <p className="small status-error" role="alert">
          {error}
        </p>
      )}
      {message && (
        <p className="small muted" aria-live="polite">
          {message}
        </p>
      )}
      {candidates !== null && candidates.length === 0 && !busy && (
        <p className="muted small">No new devices found.</p>
      )}
      {(candidates ?? []).map((c) => {
        const supported = c.kind !== "unsupported";
        return (
          <div key={c.tuya_id} role="group" aria-label={c.name} className="settings-row candidate">
            <div className="row-text">
              <span className="row-title">{c.name}</span>
              {supported && (
                <span className="muted small">
                  {KIND_LABEL[c.kind]}
                  {c.address ? ` · ${c.address}` : ""}
                </span>
              )}
              {!supported && <span className="small status-note">Not supported</span>}
              {supported && !c.address && <span className="small status-note">Not found on network</span>}
            </div>
            {supported && (
              <button
                type="button"
                className="btn btn-quiet"
                disabled={!c.address}
                onClick={() => void add(c)}
              >
                Add
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

// --- rooms -------------------------------------------------------------------

function Rooms({
  groups,
  setGroups,
  onDevicesChanged,
}: {
  groups: Group[];
  setGroups: (fn: (g: Group[]) => Group[]) => void;
  onDevicesChanged: () => void;
}) {
  const [modes, setModes] = useState<Record<number, RowMode>>({});
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const setMode = (id: number, m: RowMode) => setModes((all) => ({ ...all, [id]: m }));

  async function run(fn: () => Promise<void>) {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const add = (e: FormEvent) => {
    e.preventDefault();
    const name = newName.trim();
    if (!name) return;
    void run(async () => {
      const g = await createGroup(name);
      setGroups((all) => [...all, g]);
      setNewName("");
    });
  };

  const rename = (e: FormEvent, g: Group, draft: string) => {
    e.preventDefault();
    const name = draft.trim();
    if (!name) return;
    void run(async () => {
      const updated = await renameGroup(g.id, name);
      setGroups((all) => all.map((x) => (x.id === g.id ? updated : x)));
      setMode(g.id, { kind: "view" });
    });
  };

  const remove = (g: Group, force: boolean) =>
    void run(async () => {
      try {
        await (force ? deleteGroup(g.id, true) : deleteGroup(g.id));
      } catch (e) {
        const schedules = force ? null : blockingSchedules(e);
        if (!schedules) throw e;
        setMode(g.id, { kind: "confirm", schedules });
        return;
      }
      setGroups((all) => all.filter((x) => x.id !== g.id));
      onDevicesChanged(); // its devices are now unassigned
    });

  return (
    <>
      {groups.length === 0 && <p className="muted small">No rooms yet.</p>}
      {groups.map((g) => {
        const mode = modes[g.id] ?? { kind: "view" };
        return (
          <div key={g.id} role="group" aria-label={g.name} className="settings-row">
            {mode.kind === "rename" ? (
              <form className="inline-form" onSubmit={(e) => rename(e, g, mode.draft)}>
                <label htmlFor={`room-name-${g.id}`}>New name</label>
                <input
                  id={`room-name-${g.id}`}
                  className="text-input"
                  value={mode.draft}
                  maxLength={60}
                  autoFocus
                  onChange={(e) => setMode(g.id, { kind: "rename", draft: e.target.value })}
                />
                <div className="form-actions">
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={() => setMode(g.id, { kind: "view" })}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={!mode.draft.trim()}>
                    Save
                  </button>
                </div>
              </form>
            ) : mode.kind === "confirm" ? (
              <>
                <span className="row-title">{g.name}</span>
                <ConfirmRow
                  question={
                    mode.schedules
                      ? `This also deletes schedules: ${mode.schedules.join(", ")}`
                      : "Delete this room? Its lights stay in the hub without a room."
                  }
                  action={mode.schedules ? "Delete room and schedules" : "Delete"}
                  onConfirm={() => remove(g, mode.schedules !== undefined)}
                  onCancel={() => setMode(g.id, { kind: "view" })}
                />
              </>
            ) : (
              <div className="row-inline">
                <span className="row-title">{g.name}</span>
                <button
                  type="button"
                  className="btn btn-quiet"
                  onClick={() => setMode(g.id, { kind: "rename", draft: g.name })}
                >
                  Rename
                </button>
                <button
                  type="button"
                  className="btn btn-quiet"
                  onClick={() => setMode(g.id, { kind: "confirm" })}
                >
                  Delete
                </button>
              </div>
            )}
          </div>
        );
      })}
      <form className="add-row" onSubmit={add}>
        <input
          className="text-input"
          aria-label="New room name"
          placeholder="New room name"
          value={newName}
          maxLength={60}
          onChange={(e) => setNewName(e.target.value)}
        />
        <button type="submit" className="btn btn-primary" disabled={!newName.trim()}>
          Add
        </button>
      </form>
      {error && <p className="small status-error">{error}</p>}
    </>
  );
}

// --- Tuya connection ----------------------------------------------------------

const REGIONS = [
  ["us", "Western America"],
  ["us-e", "Eastern America"],
  ["eu", "Central Europe"],
  ["eu-w", "Western Europe"],
  ["in", "India"],
  ["cn", "China"],
] as const;

function TuyaConnection({ settings, onSaved }: { settings: SettingsT; onSaved: (s: SettingsT) => void }) {
  const [replacing, setReplacing] = useState(false);
  const [region, setRegion] = useState("us");
  const [accessId, setAccessId] = useState("");
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function close() {
    setReplacing(false);
    setAccessId("");
    setSecret("");
    setError(null);
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const next = await saveSettings({
        ...base(settings),
        tuya_cloud: { region, access_id: accessId.trim(), access_secret: secret.trim() },
      });
      close();
      onSaved(next);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (settings.tuya_cloud_set && !replacing) {
    return (
      <div className="row-inline">
        <span className="row-title">
          <span className="saved-mark" aria-hidden="true">
            ✓
          </span>{" "}
          Saved
        </span>
        <button type="button" className="btn btn-quiet" onClick={() => setReplacing(true)}>
          Replace
        </button>
      </div>
    );
  }

  return (
    <form className="inline-form" onSubmit={(e) => void save(e)} autoComplete="off">
      <p className="muted small">
        From your Tuya IoT developer project. Only used when you tap “Sync from Smart Life”.
      </p>
      <div className="field">
        <label htmlFor="tuya-region" className="field-label">
          Region
        </label>
        <select
          id="tuya-region"
          className="text-input select"
          value={region}
          onChange={(e) => setRegion(e.target.value)}
        >
          {REGIONS.map(([v, text]) => (
            <option key={v} value={v}>
              {text}
            </option>
          ))}
        </select>
      </div>
      <label className="field">
        <span className="field-label">Access ID</span>
        <input
          className="text-input"
          value={accessId}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setAccessId(e.target.value)}
        />
      </label>
      <label className="field">
        <span className="field-label">Access Secret</span>
        <input
          className="text-input"
          type="password"
          value={secret}
          autoComplete="new-password"
          onChange={(e) => setSecret(e.target.value)}
        />
      </label>
      {error && <p className="small status-error">{error}</p>}
      <div className="form-actions">
        {replacing && (
          <button type="button" className="btn btn-quiet" onClick={close}>
            Cancel
          </button>
        )}
        <button
          type="submit"
          className="btn btn-primary"
          disabled={busy || !accessId.trim() || !secret.trim()}
        >
          Save
        </button>
      </div>
    </form>
  );
}

// --- location ----------------------------------------------------------------

function validTz(tz: string): boolean {
  if (!tz.trim()) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz.trim() });
    return true;
  } catch {
    return false;
  }
}

function numberIn(text: string, min: number, max: number): boolean {
  if (!/^-?\d+(\.\d+)?$/.test(text.trim())) return false;
  const n = Number(text);
  return n >= min && n <= max;
}

function Location({ settings, onSaved }: { settings: SettingsT; onSaved: (s: SettingsT) => void }) {
  const [lat, setLat] = useState(String(settings.lat));
  const [lon, setLon] = useState(String(settings.lon));
  const [tz, setTz] = useState(settings.tz);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const problem = !numberIn(lat, -90, 90)
    ? "Latitude must be -90 to 90."
    : !numberIn(lon, -180, 180)
      ? "Longitude must be -180 to 180."
      : !validTz(tz)
        ? "Timezone must be a name like America/New_York."
        : null;

  async function save(e: FormEvent) {
    e.preventDefault();
    if (problem) return;
    setError(null);
    setMessage(null);
    try {
      const next = await saveSettings({ lat: Number(lat), lon: Number(lon), tz: tz.trim() });
      onSaved(next);
      setMessage("Saved");
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  const edit = (fn: (v: string) => void) => (v: string) => {
    fn(v);
    setMessage(null);
  };

  return (
    <form className="inline-form" onSubmit={(e) => void save(e)}>
      <p className="muted small">Used for sunrise and sunset times.</p>
      <div className="two-col">
        <label className="field">
          <span className="field-label">Latitude</span>
          <input
            className="text-input"
            inputMode="decimal"
            value={lat}
            onChange={(e) => edit(setLat)(e.target.value)}
          />
        </label>
        <label className="field">
          <span className="field-label">Longitude</span>
          <input
            className="text-input"
            inputMode="decimal"
            value={lon}
            onChange={(e) => edit(setLon)(e.target.value)}
          />
        </label>
      </div>
      <label className="field">
        <span className="field-label">Timezone</span>
        <input
          className="text-input"
          value={tz}
          spellCheck={false}
          autoCapitalize="off"
          onChange={(e) => edit(setTz)(e.target.value)}
        />
      </label>
      {problem && <p className="small status-error">{problem}</p>}
      {error && <p className="small status-error">{error}</p>}
      <div className="form-actions">
        {message && (
          <span className="small muted" aria-live="polite">
            {message}
          </span>
        )}
        <button type="submit" className="btn btn-primary" disabled={problem !== null}>
          Save location
        </button>
      </div>
    </form>
  );
}

// --- PIN -----------------------------------------------------------------------

function Pin({ settings, onSaved }: { settings: SettingsT; onSaved: (s: SettingsT) => void }) {
  const [pin, setPinDraft] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const valid = pin.trim().length >= 4;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    setError(null);
    try {
      const value = pin.trim();
      const next = await saveSettings({ ...base(settings), pin: value });
      setPin(value); // keep this phone signed in with the new PIN
      setPinDraft("");
      setMessage(settings.pin_set ? "PIN changed" : "PIN set");
      onSaved(next);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function remove() {
    setError(null);
    try {
      const next = await saveSettings({ ...base(settings), pin: "" });
      clearPin();
      setConfirmRemove(false);
      setMessage("PIN removed");
      onSaved(next);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <form className="inline-form" onSubmit={(e) => void submit(e)}>
      <p className="small">
        {settings.pin_set ? "A PIN is set." : "No PIN. Anyone on your home network can use the app."}
      </p>
      <label className="field">
        <span className="field-label">New PIN</span>
        <input
          className="text-input"
          type="password"
          inputMode="numeric"
          autoComplete="new-password"
          maxLength={64}
          value={pin}
          onChange={(e) => {
            setPinDraft(e.target.value);
            setMessage(null);
          }}
        />
      </label>
      {pin && !valid && <p className="small muted">At least 4 characters.</p>}
      {error && <p className="small status-error">{error}</p>}
      {confirmRemove ? (
        <ConfirmRow
          question="Remove the PIN?"
          action="Remove"
          onConfirm={() => void remove()}
          onCancel={() => setConfirmRemove(false)}
        />
      ) : (
        <div className="form-actions">
          {message && (
            <span className="small muted" aria-live="polite">
              {message}
            </span>
          )}
          {settings.pin_set && (
            <button type="button" className="btn btn-quiet" onClick={() => setConfirmRemove(true)}>
              Remove PIN
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={!valid}>
            {settings.pin_set ? "Change PIN" : "Set PIN"}
          </button>
        </div>
      )}
    </form>
  );
}

// --- hardware check -----------------------------------------------------------

function HardwareCheck() {
  const [results, setResults] = useState<HardwareCheckResult[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setResults(await hardwareCheck());
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p className="muted small">Turns each device on briefly, checks it answers, then puts it back.</p>
      <button type="button" className="btn btn-quiet btn-wide" disabled={busy} onClick={() => void run()}>
        Run hardware check
      </button>
      {busy && <p className="muted small">Checking…</p>}
      {error && <p className="small status-error">{error}</p>}
      {results !== null && results.length === 0 && <p className="muted small">No devices to check.</p>}
      {results !== null && results.length > 0 && (
        <ul className="plain-list" aria-label="Hardware check results">
          {results.map((r) => (
            <li key={r.device_id} className="check-row">
              <div className="row-head">
                <span className="row-title">{r.name}</span>
                <span className={`badge ${r.ok ? "badge-ok" : "badge-fail"}`}>{r.ok ? "Pass" : "Fail"}</span>
              </div>
              {!r.ok && <span className="small muted">{r.detail}</span>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

// --- event log -----------------------------------------------------------------

function formatEventTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

const kindText = (kind: string) => {
  const t = kind.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
};

function EventLog() {
  const [events, setEvents] = useState<HubEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(null);
    getEvents()
      .then(setEvents)
      .catch((e: unknown) => setError(errorMessage(e)));
  }, []);
  useEffect(load, [load]);

  return (
    <>
      <div className="row-inline">
        <span className="muted small">Last 100, newest first.</span>
        <button type="button" className="btn btn-quiet" onClick={load}>
          Refresh
        </button>
      </div>
      {error && <p className="small status-error">{error}</p>}
      {events !== null && events.length === 0 && <p className="muted small">Nothing logged yet.</p>}
      {events !== null && events.length > 0 && (
        <ol className="plain-list event-list" aria-label="Events">
          {events.map((ev) => (
            <li key={ev.id} className={`event-row${ev.ok ? "" : " event-fail"}`}>
              <div className="row-head">
                <span className="event-kind">{kindText(ev.kind)}</span>
                <time className="small muted" dateTime={ev.ts}>
                  {formatEventTime(ev.ts)}
                </time>
              </div>
              <span className="small">
                {!ev.ok && <span className="badge badge-fail">Failed</span>} {ev.detail}
              </span>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

// --- screen ----------------------------------------------------------------------

/** The hub's clock as a wall time in the hub's timezone. */
function formatHubTime(iso: string, tz: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const opts: Intl.DateTimeFormatOptions = { weekday: "short", hour: "numeric", minute: "2-digit" };
  try {
    return d.toLocaleString([], { ...opts, timeZone: tz });
  } catch {
    return d.toLocaleString([], opts);
  }
}

export default function Settings({ focus }: { focus?: SettingsFocus | null }) {
  const [devices, setDevices] = useState<Device[] | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [settings, setSettings] = useState<SettingsT | null>(null);
  const [hubTime, setHubTime] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const addRef = useRef<HTMLDivElement>(null);

  const loadDevices = useCallback(() => {
    getDevices()
      .then(setDevices)
      .catch((e: unknown) => setError(errorMessage(e)));
  }, []);

  useEffect(() => {
    loadDevices();
    getGroups()
      .then(setGroups)
      .catch((e: unknown) => setError(errorMessage(e)));
    getSettings()
      .then(setSettings)
      .catch((e: unknown) => setError(errorMessage(e)));
    getStatus()
      .then((s) => setHubTime(s.time))
      .catch(() => setHubTime(null)); // the time line is optional
  }, [loadDevices]);

  const loaded = devices !== null;
  useEffect(() => {
    if (focus === "add-devices" && loaded) addRef.current?.scrollIntoView?.({ block: "start" });
  }, [focus, loaded]);

  const replaceDevice = (d: Device) => setDevices((all) => (all ?? []).map((x) => (x.id === d.id ? d : x)));

  return (
    <main className="screen">
      <header className="screen-header">
        <h1>Settings</h1>
      </header>
      {error && <p className="status-line status-error">{error}</p>}

      <Section id="devices" title="Devices">
        {devices === null && !error && <p className="muted small">Loading…</p>}
        {devices !== null && devices.length === 0 && (
          <p className="muted small">No devices yet. Use “Sync from Smart Life” below.</p>
        )}
        {(devices ?? []).map((d) => (
          <DeviceRow
            key={d.id}
            device={d}
            groups={groups}
            onChanged={replaceDevice}
            onRemoved={(id) => setDevices((all) => (all ?? []).filter((x) => x.id !== id))}
          />
        ))}
      </Section>

      <Section id="add-devices" title="Add devices">
        <AddDevices
          sectionRef={addRef}
          onAdded={(d) => setDevices((all) => [...(all ?? []).filter((x) => x.id !== d.id), d])}
          onSynced={loadDevices}
        />
      </Section>

      <Section id="rooms" title="Rooms">
        <Rooms groups={groups} setGroups={(fn) => setGroups((g) => fn(g))} onDevicesChanged={loadDevices} />
      </Section>

      <Section id="tuya" title="Tuya connection">
        {settings ? (
          <TuyaConnection settings={settings} onSaved={setSettings} />
        ) : (
          <p className="muted small">Loading…</p>
        )}
      </Section>

      <Section id="location" title="Location">
        {settings && hubTime && (
          <p className="muted small">Hub time: {formatHubTime(hubTime, settings.tz)}</p>
        )}
        {settings ? (
          <Location settings={settings} onSaved={setSettings} />
        ) : (
          <p className="muted small">Loading…</p>
        )}
      </Section>

      <Section id="pin" title="PIN">
        {settings ? (
          <Pin settings={settings} onSaved={setSettings} />
        ) : (
          <p className="muted small">Loading…</p>
        )}
      </Section>

      <Section id="hardware" title="Hardware check">
        <HardwareCheck />
      </Section>

      <Section id="events" title="Event log">
        <EventLog />
      </Section>
    </main>
  );
}
