import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import type { Schedule } from "../types";
import ScheduleEditor from "./ScheduleEditor";

vi.mock("../api", () => ({
  getScenes: vi.fn(),
  getGroups: vi.fn(),
  createSchedule: vi.fn(),
  updateSchedule: vi.fn(),
  deleteSchedule: vi.fn(),
}));

const saved: Schedule = {
  id: 9,
  name: "Wind down",
  enabled: true,
  trigger: "sunset",
  time: null,
  offset_min: -30,
  days: [0, 1, 2, 3, 4, 5, 6],
  action: "fade",
  scene_id: 3,
  group_id: null,
  fade_minutes: 45,
  last_result: null,
  next_fire: null,
};

beforeEach(() => {
  vi.mocked(api.getScenes).mockResolvedValue([
    { id: 3, name: "Morning", states: {} },
    { id: 4, name: "Evening", states: {} },
  ]);
  vi.mocked(api.getGroups).mockResolvedValue([{ id: 2, name: "Bedroom" }]);
  vi.mocked(api.createSchedule).mockResolvedValue(saved);
});

function editor(preset: "blank" | "wake" | "wind") {
  const onSaved = vi.fn();
  render(<ScheduleEditor preset={preset} onSaved={onSaved} onDeleted={vi.fn()} onCancel={vi.fn()} />);
  return { onSaved };
}

function dayButton(name: string) {
  return within(screen.getByRole("group", { name: "Days" })).getByRole("button", { name });
}

describe("ScheduleEditor", () => {
  it("Wake-up preset prefills 06:30, weekdays, fade, 30 minutes", async () => {
    editor("wake");
    await screen.findByRole("option", { name: "Morning" });

    expect(screen.getByRole("radio", { name: "At a time" })).toBeChecked();
    expect(screen.getByLabelText("Time")).toHaveValue("06:30");
    for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
      expect(dayButton(day)).toHaveAttribute("aria-pressed", "true");
    }
    expect(dayButton("Saturday")).toHaveAttribute("aria-pressed", "false");
    expect(dayButton("Sunday")).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("radio", { name: "Fade to scene" })).toBeChecked();
    expect(screen.getByLabelText("Fade length (minutes)")).toHaveValue(30);
    // A preset only prefills: the scene still has to be chosen.
    expect(screen.getByLabelText("Scene")).toHaveValue("");
  });

  it("Save is disabled with no days selected", async () => {
    const user = userEvent.setup();
    editor("wake");
    await screen.findByRole("option", { name: "Morning" });
    await user.selectOptions(screen.getByLabelText("Scene"), "Morning");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();

    for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
      await user.click(dayButton(day));
    }

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("Choose at least one day.")).toBeInTheDocument();
  });

  it("Sunset trigger hides the time field and shows an offset", async () => {
    const user = userEvent.setup();
    editor("blank");
    expect(screen.getByLabelText("Time")).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "Sunset" }));

    expect(screen.queryByLabelText("Time")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Minutes")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Before" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "After" })).toBeInTheDocument();
  });

  it("saving a Before offset of 30 sends offset_min -30", async () => {
    const user = userEvent.setup();
    const { onSaved } = editor("wind");
    await screen.findByRole("option", { name: "Morning" });

    expect(screen.getByRole("radio", { name: "Sunset" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "After" })).toBeChecked();
    expect(screen.getByLabelText("Minutes")).toHaveValue(60);

    await user.clear(screen.getByLabelText("Minutes"));
    await user.type(screen.getByLabelText("Minutes"), "30");
    await user.click(screen.getByRole("radio", { name: "Before" }));
    await user.selectOptions(screen.getByLabelText("Scene"), "Morning");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(api.createSchedule).toHaveBeenCalledWith({
      name: "Wind down",
      enabled: true,
      trigger: "sunset",
      time: null,
      offset_min: -30,
      days: [0, 1, 2, 3, 4, 5, 6],
      action: "fade",
      scene_id: 3,
      group_id: null,
      fade_minutes: 45,
    });
    expect(onSaved).toHaveBeenCalledWith(saved);
  });

  it("shows the server's validation message inline", async () => {
    const user = userEvent.setup();
    vi.mocked(api.createSchedule).mockRejectedValue(new Error("scene not found"));
    editor("wind");
    await screen.findByRole("option", { name: "Morning" });
    await user.selectOptions(screen.getByLabelText("Scene"), "Morning");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("scene not found");
  });
});
