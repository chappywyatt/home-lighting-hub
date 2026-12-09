import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import type { Device, Group, LightState, Status } from "../types";
import Home from "./Home";
import Room from "./Room";

vi.mock("../api", () => ({
  getGroups: vi.fn(),
  getDevices: vi.fn(),
  getStatus: vi.fn(),
  getScenes: vi.fn(),
  setGroupPower: vi.fn(),
  setDeviceState: vi.fn(),
  ackEvent: vi.fn(),
  applyScene: vi.fn(),
  captureScene: vi.fn(),
  createScene: vi.fn(),
}));

const on: LightState = { power: true, mode: "white", hue: 0, sat: 0, brightness: 80, temp: 20 };
const off: LightState = { ...on, power: false };

function device(over: Partial<Device>): Device {
  return {
    id: 1,
    tuya_id: "t1",
    name: "Lamp",
    address: "192.168.1.20",
    version: "3.3",
    kind: "color_light",
    group_id: null,
    online: true,
    needs_key: false,
    last_state: off,
    ...over,
  };
}

const groups: Group[] = [
  { id: 1, name: "Living room" },
  { id: 2, name: "Bedroom" },
];

const quietStatus: Status = {
  alerts: [],
  fading: [],
  time: "2026-12-09T20:00:00-05:00",
  clock_synced: true,
};

beforeEach(() => {
  vi.mocked(api.getGroups).mockResolvedValue(groups);
  vi.mocked(api.getDevices).mockResolvedValue([
    device({ id: 1, name: "Sofa lamp", group_id: 1, last_state: on }),
    device({ id: 2, name: "Bedside", group_id: 2 }),
    device({ id: 3, name: "Fan plug", kind: "plug", group_id: 2 }),
    device({ id: 4, name: "Porch", group_id: null }),
  ]);
  vi.mocked(api.getStatus).mockResolvedValue(quietStatus);
  vi.mocked(api.getScenes).mockResolvedValue([]);
  vi.mocked(api.setGroupPower).mockResolvedValue({ ok: [2, 3], failed: [] });
  vi.mocked(api.ackEvent).mockResolvedValue(undefined);
});

describe("Home", () => {
  it("warns when the hub's clock is not synced", async () => {
    vi.mocked(api.getStatus).mockResolvedValue({ ...quietStatus, clock_synced: false });
    render(<Home onOpenRoom={() => {}} />);
    expect(
      await screen.findByText("The hub's clock isn't synced; schedules may run at the wrong time"),
    ).toBeInTheDocument();
  });

  it("shows no clock warning when sync is unknown or fine", async () => {
    vi.mocked(api.getStatus).mockResolvedValue({ ...quietStatus, clock_synced: null });
    render(<Home onOpenRoom={() => {}} />);
    await screen.findAllByRole("heading", { level: 2 });
    expect(screen.queryByText(/clock isn't synced/)).not.toBeInTheDocument();
  });

  it("lists rooms with Ungrouped last and toggling a room calls setGroupPower", async () => {
    const user = userEvent.setup();
    render(<Home onOpenRoom={() => {}} />);

    const headings = await screen.findAllByRole("heading", { level: 2 });
    expect(headings.map((h) => h.textContent)).toEqual(["Living room", "Bedroom", "Ungrouped"]);
    expect(screen.getByText("1 of 1 on")).toBeInTheDocument();

    const bedroom = screen.getByRole("switch", { name: "Bedroom power" });
    expect(bedroom).toHaveAttribute("aria-checked", "false");
    await user.click(bedroom);

    expect(api.setGroupPower).toHaveBeenCalledWith(2, true);
    expect(await screen.findByRole("switch", { name: "Bedroom power" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  it("shows unacknowledged failures and Dismiss calls ackEvent", async () => {
    vi.mocked(api.getStatus).mockResolvedValue({
      ...quietStatus,
      alerts: [
        {
          id: 7,
          ts: "2026-12-09T23:00:00+00:00",
          kind: "schedule",
          schedule_id: 3,
          device_id: 4,
          ok: false,
          detail: "Porch did not respond",
          acknowledged: false,
        },
      ],
    });
    const user = userEvent.setup();
    render(<Home onOpenRoom={() => {}} />);

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/Porch did not respond/)).toBeInTheDocument();
    await user.click(within(alert).getByRole("button", { name: "Dismiss" }));

    expect(api.ackEvent).toHaveBeenCalledWith(7);
    expect(screen.queryByText(/Porch did not respond/)).not.toBeInTheDocument();
  });
});

describe("Room", () => {
  it("renders a plug with a power toggle and no sliders", async () => {
    vi.mocked(api.getDevices).mockResolvedValue([
      device({ id: 3, name: "Fan plug", kind: "plug", group_id: 2 }),
    ]);
    render(<Room groupId={2} onBack={() => {}} onOpenSettings={() => {}} />);

    const card = await screen.findByRole("group", { name: "Fan plug" });
    expect(within(card).getByRole("switch", { name: "Fan plug power" })).toBeEnabled();
    expect(within(card).queryAllByRole("slider")).toHaveLength(0);
  });

  it("greys out an offline light and disables its controls", async () => {
    vi.mocked(api.getDevices).mockResolvedValue([
      device({ id: 2, name: "Bedside", group_id: 2, online: false }),
    ]);
    render(<Room groupId={2} onBack={() => {}} onOpenSettings={() => {}} />);

    const card = await screen.findByRole("group", { name: "Bedside" });
    expect(within(card).getByText("Offline")).toBeInTheDocument();
    expect(within(card).getByRole("switch", { name: "Bedside power" })).toBeDisabled();
    const sliders = within(card).getAllByRole("slider");
    expect(sliders.length).toBeGreaterThan(0);
    for (const s of sliders) expect(s).toBeDisabled();
  });
});
