import type { HubEvent } from "../types";

interface Props {
  alerts: HubEvent[];
  onDismiss: (id: number) => void;
}

function when(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
}

function title(e: HubEvent): string {
  if (e.schedule_id !== null) return "A schedule didn't finish";
  if (e.device_id !== null) return "A light didn't respond";
  return "Something went wrong";
}

/** Unacknowledged failures, shown at the top of Home until dismissed. */
export default function AlertBanner({ alerts, onDismiss }: Props) {
  if (alerts.length === 0) return null;
  return (
    <div className="alerts" role="alert">
      {alerts.map((e) => (
        <div className="alert" key={e.id}>
          <div className="alert-text">
            <strong>{title(e)}</strong>
            <span>{e.detail || e.kind}</span>
            <time dateTime={e.ts}>{when(e.ts)}</time>
          </div>
          <button type="button" className="btn btn-quiet" onClick={() => onDismiss(e.id)}>
            Dismiss
          </button>
        </div>
      ))}
    </div>
  );
}
