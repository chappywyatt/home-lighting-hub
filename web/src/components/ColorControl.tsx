import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { CSSProperties } from "react";
import type { DeviceKind, LightMode, LightState } from "../types";
import Toggle from "./Toggle";

export const DEBOUNCE_MS = 300;
// After a local change, ignore polled state for a moment so a slow poll that
// started before the change cannot snap the slider back.
const HOLD_MS = 1500;

export const DEFAULT_STATE: LightState = {
  power: false,
  mode: "white",
  hue: 0,
  sat: 0,
  brightness: 100,
  temp: 0,
};

const WARM = [255, 172, 92];
const COOL = [222, 233, 255];

function whiteRgb(temp: number): string {
  const t = Math.min(100, Math.max(0, temp)) / 100;
  const [r, g, b] = WARM.map((w, i) => Math.round(w + (COOL[i] - w) * t));
  return `rgb(${r}, ${g}, ${b})`;
}

/** CSS color for a light's swatch, or null when it is off or unknown. */
export function swatchColor(state: LightState | null): string | null {
  if (!state || !state.power) return null;
  if (state.mode === "color") return `hsl(${state.hue}, ${Math.max(state.sat, 8)}%, 58%)`;
  return whiteRgb(state.temp);
}

export function Swatch({ state }: { state: LightState | null }) {
  const color = swatchColor(state);
  const style: CSSProperties | undefined = color
    ? { background: color, opacity: 0.45 + (0.55 * (state?.brightness ?? 100)) / 100 }
    : undefined;
  return (
    <span className={color ? "swatch" : "swatch swatch-off"} style={style} aria-hidden="true" />
  );
}

/** Paints a slider's track (see .slider in styles.css). */
const trackStyle = (gradient: string) => ({ "--track-bg": gradient }) as CSSProperties;

type SliderKey = "brightness" | "hue" | "sat" | "temp";

interface Props {
  name: string;
  kind: DeviceKind;
  state: LightState | null;
  disabled?: boolean;
  /** Receives only the fields that changed. Slider moves arrive 300 ms after the last movement. */
  onChange: (patch: Partial<LightState>) => void;
}

export default function ColorControl({ name, kind, state, disabled, onChange }: Props) {
  const radioName = useId();
  const [local, setLocal] = useState<LightState>(state ?? DEFAULT_STATE);
  const pending = useRef<Partial<LightState>>({});
  const timer = useRef<number | null>(null);
  const lastLocalChange = useRef(0);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  // Follow the hub's state unless the user is mid-change.
  useEffect(() => {
    if (!state || timer.current !== null) return;
    if (Date.now() - lastLocalChange.current < HOLD_MS) return;
    setLocal(state);
  }, [state]);

  const flush = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
    const patch = pending.current;
    pending.current = {};
    if (Object.keys(patch).length > 0) onChangeRef.current(patch);
  }, []);

  // Never drop a pending change when the screen closes.
  useEffect(() => flush, [flush]);

  function update(patch: Partial<LightState>) {
    lastLocalChange.current = Date.now();
    setLocal((s) => ({ ...s, ...patch }));
    pending.current = { ...pending.current, ...patch };
  }

  function sendNow(patch: Partial<LightState>) {
    update(patch);
    flush();
  }

  function slide(key: SliderKey, value: number) {
    // Moving a slider on a light that is off turns it on.
    update(local.power ? { [key]: value } : { power: true, [key]: value });
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, DEBOUNCE_MS);
  }

  const isColorLight = kind === "color_light";
  const mode: LightMode = isColorLight ? local.mode : "white";

  const slider = (
    key: SliderKey,
    label: string,
    min: number,
    max: number,
    display: string,
    className: string,
    style?: CSSProperties,
  ) => (
    <div className="slider-row">
      <div className="slider-label">
        <span>{label}</span>
        <span className="slider-value">{display}</span>
      </div>
      <input
        type="range"
        className={`slider ${className}`}
        style={style}
        min={min}
        max={max}
        step={1}
        value={local[key]}
        aria-label={label}
        disabled={disabled}
        onChange={(e) => slide(key, Number(e.target.value))}
      />
    </div>
  );

  return (
    <div className="color-control">
      <div className="power-row">
        <Swatch state={local} />
        <span className="power-text">{local.power ? `On, ${local.brightness}%` : "Off"}</span>
        <Toggle
          checked={local.power}
          label={`${name} power`}
          disabled={disabled}
          onChange={(power) => sendNow({ power })}
        />
      </div>

      {slider("brightness", "Brightness", 1, 100, `${local.brightness}%`, "slider-brightness")}

      {isColorLight && (
        <div className="segmented" role="radiogroup" aria-label={`${name} mode`}>
          {(["color", "white"] as const).map((m) => (
            <label key={m} className="segment">
              <input
                type="radio"
                name={radioName}
                value={m}
                checked={mode === m}
                disabled={disabled}
                onChange={() => sendNow({ mode: m })}
              />
              <span>{m === "color" ? "Color" : "White"}</span>
            </label>
          ))}
        </div>
      )}

      {mode === "color" ? (
        <>
          {slider("hue", "Hue", 0, 359, `${local.hue}°`, "slider-hue")}
          {slider(
            "sat",
            "Saturation",
            0,
            100,
            `${local.sat}%`,
            "slider-sat",
            trackStyle(
              `linear-gradient(to right, hsl(${local.hue}, 0%, 80%), hsl(${local.hue}, 100%, 50%))`,
            ),
          )}
        </>
      ) : (
        slider(
          "temp",
          "Warm to cool",
          0,
          100,
          local.temp < 34 ? "Warm" : local.temp > 66 ? "Cool" : "Neutral",
          "slider-temp",
          trackStyle(
            `linear-gradient(to right, ${whiteRgb(0)}, ${whiteRgb(50)}, ${whiteRgb(100)})`,
          ),
        )
      )}
    </div>
  );
}
