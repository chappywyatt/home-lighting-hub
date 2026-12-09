import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { LightState } from "../types";
import ColorControl from "./ColorControl";

const colorState: LightState = {
  power: true,
  mode: "color",
  hue: 30,
  sat: 80,
  brightness: 70,
  temp: 0,
};

afterEach(() => {
  vi.useRealTimers();
});

describe("ColorControl", () => {
  it("shows hue and saturation in Color mode and hides them in White mode", () => {
    const onChange = vi.fn();
    render(<ColorControl name="Sofa lamp" kind="color_light" state={colorState} onChange={onChange} />);

    expect(screen.getByRole("slider", { name: "Hue" })).toBeInTheDocument();
    expect(screen.getByRole("slider", { name: "Saturation" })).toBeInTheDocument();
    expect(screen.queryByRole("slider", { name: "Warm to cool" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: "White" }));

    expect(onChange).toHaveBeenCalledWith({ mode: "white" });
    expect(screen.queryByRole("slider", { name: "Hue" })).not.toBeInTheDocument();
    expect(screen.queryByRole("slider", { name: "Saturation" })).not.toBeInTheDocument();
    expect(screen.getByRole("slider", { name: "Warm to cool" })).toBeInTheDocument();
  });

  it("sends one onChange 300 ms after the last slider movement", () => {
    vi.useFakeTimers();
    const onChange = vi.fn();
    render(<ColorControl name="Sofa lamp" kind="color_light" state={colorState} onChange={onChange} />);
    const brightness = screen.getByRole("slider", { name: "Brightness" });

    fireEvent.change(brightness, { target: { value: "40" } });
    act(() => vi.advanceTimersByTime(100));
    fireEvent.change(brightness, { target: { value: "50" } });
    act(() => vi.advanceTimersByTime(100));
    fireEvent.change(brightness, { target: { value: "60" } });
    act(() => vi.advanceTimersByTime(299));
    expect(onChange).not.toHaveBeenCalled();

    act(() => vi.advanceTimersByTime(1));
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith({ brightness: 60 });
    expect(brightness).toHaveValue("60");
  });
});
