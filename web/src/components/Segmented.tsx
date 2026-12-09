import { useId } from "react";

interface Props<T extends string> {
  label: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
  /** Extra class, e.g. "segmented-3" for three columns. */
  className?: string;
}

/** A row of radio buttons styled as a segmented control (see .segmented). */
export default function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
  className,
}: Props<T>) {
  const name = useId();
  return (
    <div className={`segmented ${className ?? ""}`} role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <label key={v} className="segment">
          <input type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} />
          <span>{text}</span>
        </label>
      ))}
    </div>
  );
}
