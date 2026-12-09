import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import Scenes from "./Scenes";

vi.mock("../api", async (importOriginal) => ({
  ApiError: (await importOriginal<typeof import("../api")>()).ApiError,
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

  it("deleting a scene used by schedules names them and deletes on confirm", async () => {
    const user = userEvent.setup();
    vi.mocked(api.deleteScene)
      .mockRejectedValueOnce(
        new api.ApiError(409, "Deleting this scene also deletes these schedules: Dusk", {
          detail: "x",
          schedules: ["Dusk"],
        }),
      )
      .mockResolvedValueOnce(undefined);
    render(<Scenes />);

    const row = await screen.findByRole("group", { name: "Evening" });
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    expect(api.deleteScene).toHaveBeenLastCalledWith(5);
    expect(await within(row).findByText("This also deletes schedules: Dusk")).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Delete scene and schedules" }));
    expect(api.deleteScene).toHaveBeenLastCalledWith(5, true);
    expect(screen.queryByRole("group", { name: "Evening" })).not.toBeInTheDocument();
  });

  it("a scene not used by schedules is deleted at once", async () => {
    const user = userEvent.setup();
    vi.mocked(api.deleteScene).mockResolvedValueOnce(undefined);
    render(<Scenes />);

    const row = await screen.findByRole("group", { name: "Night light" });
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    expect(api.deleteScene).toHaveBeenCalledWith(6);
    expect(screen.queryByRole("group", { name: "Night light" })).not.toBeInTheDocument();
  });
});
