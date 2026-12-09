import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import { ApiError } from "../api";
import type { Candidate, Device, Settings as SettingsT } from "../types";
import Settings from "./Settings";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ApiError: real.ApiError,
    getDevices: vi.fn(),
    getGroups: vi.fn(),
    getSettings: vi.fn(),
    getEvents: vi.fn(),
    getStatus: vi.fn(),
    syncDevices: vi.fn(),
    addDevice: vi.fn(),
    updateDevice: vi.fn(),
    deleteDevice: vi.fn(),
    createGroup: vi.fn(),
    renameGroup: vi.fn(),
    deleteGroup: vi.fn(),
    saveSettings: vi.fn(),
    hardwareCheck: vi.fn(),
    setPin: vi.fn(),
    clearPin: vi.fn(),
  };
});

const settings: SettingsT = {
  lat: 34.2143,
  lon: -80.974,
  tz: "America/New_York",
  pin_set: false,
  tuya_cloud_set: true,
};

const lamp: Candidate = {
  tuya_id: "abc123",
  name: "Desk lamp",
  kind: "color_light",
  address: "192.168.1.40",
  version: "3.3",
};
const gateway: Candidate = {
  tuya_id: "gw9",
  name: "Zigbee gateway",
  kind: "unsupported",
  address: "192.168.1.41",
  version: "3.3",
};
const away: Candidate = {
  tuya_id: "far1",
  name: "Garage bulb",
  kind: "white_light",
  address: null,
  version: null,
};

const added: Device = {
  id: 7,
  tuya_id: "abc123",
  name: "Desk lamp",
  address: "192.168.1.40",
  version: "3.3",
  kind: "color_light",
  group_id: null,
  online: true,
  needs_key: false,
  last_state: null,
};

beforeEach(() => {
  vi.mocked(api.getDevices).mockResolvedValue([]);
  vi.mocked(api.getGroups).mockResolvedValue([]);
  vi.mocked(api.getSettings).mockResolvedValue(settings);
  vi.mocked(api.getEvents).mockResolvedValue([]);
  vi.mocked(api.getStatus).mockResolvedValue({
    alerts: [],
    fading: [],
    time: "2026-12-09T20:07:00-05:00",
    clock_synced: true,
  });
  vi.mocked(api.syncDevices).mockResolvedValue([lamp, gateway, away]);
  vi.mocked(api.addDevice).mockResolvedValue(added);
});

describe("Settings", () => {
  it("sync lists candidates and Add calls addDevice with the tuya id", async () => {
    const user = userEvent.setup();
    render(<Settings />);

    await user.click(await screen.findByRole("button", { name: "Sync from Smart Life" }));
    const row = await screen.findByRole("group", { name: "Desk lamp" });
    await user.click(within(row).getByRole("button", { name: "Add" }));

    expect(api.addDevice).toHaveBeenCalledWith("abc123");
    const devices = screen.getByRole("region", { name: "Devices" });
    expect(await within(devices).findByText("Desk lamp")).toBeInTheDocument();
  });

  it("an unsupported candidate is labelled and has no Add button", async () => {
    const user = userEvent.setup();
    render(<Settings />);

    await user.click(await screen.findByRole("button", { name: "Sync from Smart Life" }));
    const row = await screen.findByRole("group", { name: "Zigbee gateway" });
    expect(within(row).getByText("Not supported")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Add" })).not.toBeInTheDocument();

    const far = screen.getByRole("group", { name: "Garage bulb" });
    expect(within(far).getByText("Not found on network")).toBeInTheDocument();
    expect(within(far).getByRole("button", { name: "Add" })).toBeDisabled();
  });

  it("points to the Tuya connection when credentials are missing", async () => {
    const user = userEvent.setup();
    vi.mocked(api.syncDevices).mockRejectedValue(new ApiError(400, "Tuya credentials not set"));
    render(<Settings />);

    await user.click(await screen.findByRole("button", { name: "Sync from Smart Life" }));
    expect(await screen.findByText(/Set up the Tuya connection below first/)).toBeInTheDocument();
  });

  it("saved Tuya credentials render as Saved and never as values", async () => {
    const user = userEvent.setup();
    render(<Settings />);

    const tuya = await screen.findByRole("region", { name: "Tuya connection" });
    expect(await within(tuya).findByText("Saved")).toBeInTheDocument();
    expect(within(tuya).queryByLabelText("Access ID")).not.toBeInTheDocument();
    expect(within(tuya).queryByLabelText("Access Secret")).not.toBeInTheDocument();

    await user.click(within(tuya).getByRole("button", { name: "Replace" }));
    expect(within(tuya).getByLabelText("Access ID")).toHaveValue("");
    expect(within(tuya).getByLabelText("Access Secret")).toHaveValue("");
    expect(within(tuya).getByLabelText("Access Secret")).toHaveAttribute("type", "password");
  });

  it("setting a PIN saves it and stores it for later requests", async () => {
    const user = userEvent.setup();
    vi.mocked(api.saveSettings).mockResolvedValue({ ...settings, pin_set: true });
    render(<Settings />);

    const pin = await screen.findByRole("region", { name: "PIN" });
    await user.type(within(pin).getByLabelText("New PIN"), "2468");
    await user.click(within(pin).getByRole("button", { name: "Set PIN" }));

    expect(api.saveSettings).toHaveBeenCalledWith({
      lat: 34.2143,
      lon: -80.974,
      tz: "America/New_York",
      pin: "2468",
    });
    expect(api.setPin).toHaveBeenCalledWith("2468");
    expect(await within(pin).findByText("A PIN is set.")).toBeInTheDocument();
  });

  it("hardware check lists pass or fail per device", async () => {
    const user = userEvent.setup();
    vi.mocked(api.hardwareCheck).mockResolvedValue([
      { device_id: 1, name: "Desk lamp", ok: true, detail: "ok" },
      { device_id: 2, name: "Porch", ok: false, detail: "could not send command (offline or key rejected)" },
    ]);
    render(<Settings />);

    await user.click(await screen.findByRole("button", { name: "Run hardware check" }));
    const results = await screen.findByRole("list", { name: "Hardware check results" });
    expect(within(results).getByText("Desk lamp")).toBeInTheDocument();
    expect(within(results).getByText("Pass")).toBeInTheDocument();
    expect(within(results).getByText("Fail")).toBeInTheDocument();
    expect(within(results).getByText(/could not send command/)).toBeInTheDocument();
  });

  it("deleting a room used by schedules names them and deletes on confirm", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getGroups).mockResolvedValue([{ id: 3, name: "Bedroom" }]);
    vi.mocked(api.deleteGroup)
      .mockRejectedValueOnce(
        new ApiError(409, "Deleting this room also deletes these schedules: Lights out, Night", {
          detail: "x",
          schedules: ["Lights out", "Night"],
        }),
      )
      .mockResolvedValueOnce(undefined);
    render(<Settings />);

    const row = await screen.findByRole("group", { name: "Bedroom" });
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    expect(within(row).getByText(/lights stay in the hub without a room/)).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Delete" }));
    expect(api.deleteGroup).toHaveBeenLastCalledWith(3);
    expect(
      await within(row).findByText("This also deletes schedules: Lights out, Night"),
    ).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Delete room and schedules" }));
    expect(api.deleteGroup).toHaveBeenLastCalledWith(3, true);
    expect(screen.queryByRole("group", { name: "Bedroom" })).not.toBeInTheDocument();
  });

  it("shows the hub's current time", async () => {
    render(<Settings />);
    const location = await screen.findByRole("region", { name: "Location" });
    expect(await within(location).findByText(/Hub time: .*8:07/)).toBeInTheDocument();
  });
});
