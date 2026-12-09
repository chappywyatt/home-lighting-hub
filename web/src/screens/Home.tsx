import { useCallback, useRef, useState } from "react";
import { ackEvent, getDevices, getGroups, getStatus, setDeviceState, setGroupPower } from "../api";
import AlertBanner from "../components/AlertBanner";
import { DEFAULT_STATE } from "../components/ColorControl";
import Toggle from "../components/Toggle";
import { errorMessage, isControllable, isOn, isReachable, plural } from "../lib";
import type { Device, Group, HubEvent } from "../types";
import { usePoll } from "../usePoll";

interface Props {
  /** Open a room; null is the "Ungrouped" room. */
  onOpenRoom: (groupId: number | null) => void;
}

interface RoomSummary {
  id: number | null;
  name: string;
  devices: Device[];
}

function summary(devices: Device[]): string {
  const total = devices.filter(isControllable).length;
  const on = devices.filter(isOn).length;
  if (total === 0) return "No lights yet";
  if (on === 0) return "All off";
  return `${on} of ${total} on`;
}

export default function Home({ onOpenRoom }: Props) {
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [devices, setDevices] = useState<Device[]>([]);
  const [alerts, setAlerts] = useState<HubEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [clockSynced, setClockSynced] = useState<boolean | null>(null);
  // Alerts dismissed here stay hidden even if a poll started before the ack.
  const dismissed = useRef(new Set<number>());

  const load = useCallback(async () => {
    try {
      const [g, d, s] = await Promise.all([getGroups(), getDevices(), getStatus()]);
      setGroups(g);
      setDevices(d);
      setAlerts(s.alerts.filter((a) => !dismissed.current.has(a.id)));
      setClockSynced(s.clock_synced);
      setError(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, []);
  usePoll(load);

  const rooms: RoomSummary[] = (groups ?? []).map((g) => ({
    id: g.id,
    name: g.name,
    devices: devices.filter((d) => d.group_id === g.id),
  }));
  const ungrouped = devices.filter((d) => d.group_id === null);
  if (ungrouped.length > 0) rooms.push({ id: null, name: "Ungrouped", devices: ungrouped });

  async function toggleRoom(room: RoomSummary, on: boolean) {
    const targets = room.devices.filter(isReachable);
    const targetIds = new Set(targets.map((d) => d.id));
    const setPower = (ids: Set<number>, power: boolean) =>
      setDevices((prev) =>
        prev.map((d) =>
          ids.has(d.id) ? { ...d, last_state: { ...(d.last_state ?? DEFAULT_STATE), power } } : d,
        ),
      );
    setNotice(null);
    setPower(targetIds, on); // optimistic

    try {
      let failed: number[];
      if (room.id !== null) {
        failed = (await setGroupPower(room.id, on)).failed;
      } else {
        const results = await Promise.all(
          targets.map((d) => setDeviceState(d.id, { power: on }).then((r) => r.ok)),
        );
        failed = targets.filter((_, i) => !results[i]).map((d) => d.id);
      }
      if (failed.length > 0) {
        setPower(new Set(failed.filter((id) => targetIds.has(id))), !on);
        setNotice(`${plural(failed.length, "light")} in ${room.name} didn't respond`);
      }
    } catch (e) {
      setPower(targetIds, !on);
      setError(errorMessage(e));
    }
  }

  async function dismiss(id: number) {
    dismissed.current.add(id);
    setAlerts((prev) => prev.filter((a) => a.id !== id));
    try {
      await ackEvent(id);
    } catch (e) {
      dismissed.current.delete(id);
      setError(errorMessage(e));
    }
  }

  return (
    <main className="screen">
      <header className="screen-header">
        <h1>Home</h1>
      </header>

      {clockSynced === false && (
        <p className="status-line status-error" role="alert">
          The hub's clock isn't synced; schedules may run at the wrong time
        </p>
      )}
      <AlertBanner alerts={alerts} onDismiss={dismiss} />
      {error && <p className="status-line status-error">{error}</p>}
      {notice && <p className="status-line">{notice}</p>}

      {groups === null && !error && <p className="muted">Loading…</p>}
      {groups !== null && rooms.length === 0 && (
        <p className="empty">No lights yet. Add them in Settings.</p>
      )}

      <ul className="room-list">
        {rooms.map((room) => {
          const anyOn = room.devices.some(isOn);
          const reachable = room.devices.some(isReachable);
          const headingId = `room-${room.id ?? "ungrouped"}`;
          return (
            <li key={headingId} className="card room-card" aria-labelledby={headingId}>
              <div className="room-text">
                <h2 id={headingId}>
                  <button type="button" className="room-open" onClick={() => onOpenRoom(room.id)}>
                    {room.name}
                  </button>
                </h2>
                <p className="muted">{summary(room.devices)}</p>
              </div>
              <Toggle
                checked={anyOn}
                label={`${room.name} power`}
                disabled={!reachable}
                onChange={(on) => void toggleRoom(room, on)}
              />
            </li>
          );
        })}
      </ul>
    </main>
  );
}
