import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import { describeSchedule, formatNextFire } from "../scheduleText";
import type { Schedule } from "../types";
import Schedules from "./Schedules";

vi.mock("../api", () => ({
  getSchedules: vi.fn(),
  getScenes: vi.fn(),
  getGroups: vi.fn(),
  createSchedule: vi.fn(),
  updateSchedule: vi.fn(),
  deleteSchedule: vi.fn(),
}));

function schedule(over: Partial<Schedule>): Schedule {
  return {
    id: 1,
    name: "Wake up",
    enabled: true,
    trigger: "fixed",
    time: "06:30",
    offset_min: 0,
    days: [0, 1, 2, 3, 4],
    action: "fade",
    scene_id: 3,
    group_id: null,
    fade_minutes: 30,
    last_result: "ok",
    next_fire: "2026-12-08T06:30:00-05:00",
    ...over,
  };
}

const scenes = [{ id: 3, name: "Morning", states: {} }];
const groups = [{ id: 2, name: "Porch" }];

beforeEach(() => {
  vi.mocked(api.getSchedules).mockResolvedValue([
    schedule({}),
    schedule({
      id: 2,
      name: "Porch light",
      trigger: "sunset",
      time: null,
      offset_min: -30,
      days: [0, 1, 2, 3, 4, 5, 6],
      action: "on",
      scene_id: null,
      group_id: 2,
      fade_minutes: 0,
      last_result: "partial",
      next_fire: null,
    }),
  ]);
  vi.mocked(api.getScenes).mockResolvedValue(scenes);
  vi.mocked(api.getGroups).mockResolvedValue(groups);
});

describe("Schedules", () => {
  it("lists schedules in plain language with a warning mark for partial", async () => {
    render(<Schedules />);

    const wake = await screen.findByRole("group", { name: "Wake up" });
    expect(within(wake).getByText("Weekdays at 6:30 AM, fade to Morning over 30 min")).toBeInTheDocument();
    expect(within(wake).getByText("Next: Tue 6:30 AM")).toBeInTheDocument();
    expect(within(wake).queryByRole("img", { name: /Last run/ })).not.toBeInTheDocument();

    const porch = screen.getByRole("group", { name: "Porch light" });
    expect(within(porch).getByText("Every day, 30 min before sunset, turn on Porch")).toBeInTheDocument();
    expect(within(porch).getByText("Not scheduled")).toBeInTheDocument();
    expect(within(porch).getByRole("img", { name: "Last run partly failed" })).toBeInTheDocument();
  });

  it("enable switch PUTs the full schedule", async () => {
    const user = userEvent.setup();
    vi.mocked(api.updateSchedule).mockResolvedValue(schedule({ enabled: false, next_fire: null }));
    render(<Schedules />);

    const wake = await screen.findByRole("group", { name: "Wake up" });
    await user.click(within(wake).getByRole("switch", { name: "Wake up enabled" }));

    expect(api.updateSchedule).toHaveBeenCalledWith(1, {
      name: "Wake up",
      enabled: false,
      trigger: "fixed",
      time: "06:30",
      offset_min: 0,
      days: [0, 1, 2, 3, 4],
      action: "fade",
      scene_id: 3,
      group_id: null,
      fade_minutes: 30,
    });
    expect(within(wake).getByRole("switch", { name: "Wake up enabled" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
  });

  it("New schedule offers three starting points that open the editor", async () => {
    const user = userEvent.setup();
    render(<Schedules />);
    await screen.findByRole("group", { name: "Wake up" });

    await user.click(screen.getByRole("button", { name: "New schedule" }));
    expect(screen.getByRole("button", { name: /Blank/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Wind-down fade/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Wake-up fade/ }));

    expect(await screen.findByLabelText("Time")).toHaveValue("06:30");
  });
});

describe("schedule text", () => {
  const sc = new Map([[3, "Morning"]]);
  const gr = new Map([[2, "Porch"]]);
  it("describes days, sun offsets and actions", () => {
    expect(
      describeSchedule(
        schedule({
          trigger: "sunset",
          time: null,
          offset_min: 60,
          days: [0, 1, 2, 3, 4, 5, 6],
          fade_minutes: 45,
        }),
        sc,
        gr,
      ),
    ).toBe("Every day, 1 hr after sunset, fade to Morning over 45 min");
    expect(
      describeSchedule(
        schedule({ trigger: "sunrise", time: null, offset_min: 0, days: [5, 6], action: "scene" }),
        sc,
        gr,
      ),
    ).toBe("Weekends at sunrise, apply Morning");
    expect(
      describeSchedule(
        schedule({ time: "21:05", days: [0, 2, 4], action: "off", scene_id: null, group_id: 2 }),
        sc,
        gr,
      ),
    ).toBe("Mon, Wed, Fri at 9:05 PM, turn off Porch");
    expect(
      describeSchedule(schedule({ trigger: "sunset", time: null, offset_min: -90, action: "scene" }), sc, gr),
    ).toBe("Weekdays, 1 hr 30 min before sunset, apply Morning");
  });

  it("formats next fire as hub wall-clock time", () => {
    expect(formatNextFire("2026-12-13T00:05:00-05:00")).toBe("Sun 12:05 AM");
    expect(formatNextFire(null)).toBe("Not scheduled");
  });
});
