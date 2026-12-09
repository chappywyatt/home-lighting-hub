import { DAY_NAMES, EVERY_DAY, WEEKDAYS, WEEKENDS, sameDays } from "../scheduleText";

interface Props {
  value: number[]; // 0 = Monday ... 6 = Sunday
  onChange: (days: number[]) => void;
}

const SHORTCUTS: [string, number[]][] = [
  ["Every day", EVERY_DAY],
  ["Weekdays", WEEKDAYS],
  ["Weekends", WEEKENDS],
];

/** Seven day toggles plus Every day / Weekdays / Weekends shortcuts. */
export default function DayPicker({ value, onChange }: Props) {
  function toggle(day: number) {
    const next = value.includes(day) ? value.filter((d) => d !== day) : [...value, day];
    onChange(next.sort((a, b) => a - b));
  }

  return (
    <div className="day-picker">
      <div className="day-shortcuts">
        {SHORTCUTS.map(([label, days]) => (
          <button
            key={label}
            type="button"
            className="chip day-shortcut"
            aria-pressed={sameDays(value, days)}
            onClick={() => onChange([...days])}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="day-row" role="group" aria-label="Days">
        {DAY_NAMES.map((name, day) => (
          <button
            key={name}
            type="button"
            className="day"
            aria-label={name}
            aria-pressed={value.includes(day)}
            onClick={() => toggle(day)}
          >
            {name.slice(0, 2)}
          </button>
        ))}
      </div>
    </div>
  );
}
