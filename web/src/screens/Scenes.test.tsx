import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import Scenes from "./Scenes";

vi.mock("../api", () => ({
  getScenes: vi.fn(),
  applyScene: vi.fn(),
  updateScene: vi.fn(),
  deleteScene: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(api.getScenes).mockResolvedValue([
    {
      id: 5,
      name: "Evening",
      states: {
        "1": { power: true, mode: "white", hue: 0, sat: 0, brightness: 40, temp: 10 },
      },
    },
    { id: 6, name: "Night light", states: {} },
  ]);
  vi.mocked(api.applyScene).mockResolvedValue({ ok: [1], failed: [] });
});

describe("Scenes", () => {
  it("Apply calls applyScene with the scene id", async () => {
    const user = userEvent.setup();
    render(<Scenes />);

    const row = await screen.findByRole("group", { name: "Evening" });
    expect(within(row).getByRole("button", { name: "Rename" })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Delete" })).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Apply" }));

    expect(api.applyScene).toHaveBeenCalledWith(5);
    expect(await within(row).findByText("Applied")).toBeInTheDocument();
  });
});
