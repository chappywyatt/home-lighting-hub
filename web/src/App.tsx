import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { setPinHandler } from "./api";
import TabBar from "./components/TabBar";
import type { Tab } from "./components/TabBar";
import Home from "./screens/Home";
import Room from "./screens/Room";
import Scenes from "./screens/Scenes";
import Schedules from "./screens/Schedules";
import Settings from "./screens/Settings";
import type { SettingsFocus } from "./screens/Settings";

interface PinRequest {
  wrongPin: boolean;
  resolve: (pin: string) => void;
}

function PinPrompt({ request }: { request: PinRequest }) {
  const [pin, setPin] = useState("");
  function submit(e: FormEvent) {
    e.preventDefault();
    if (pin) request.resolve(pin);
  }
  return (
    <div className="overlay">
      <form className="sheet" onSubmit={submit} aria-labelledby="pin-title">
        <h2 id="pin-title">Enter PIN</h2>
        <p className="muted">
          {request.wrongPin ? "That PIN didn't work. Try again." : "This hub is protected by a PIN."}
        </p>
        <input
          className="text-input pin-input"
          type="password"
          inputMode="numeric"
          autoComplete="current-password"
          aria-label="PIN"
          value={pin}
          autoFocus
          onChange={(e) => setPin(e.target.value)}
        />
        <button type="submit" className="btn btn-primary btn-wide" disabled={!pin}>
          Unlock
        </button>
      </form>
    </div>
  );
}

/** Selected room on the Home tab; groupId null is "Ungrouped". */
type RoomSelection = { groupId: number | null } | null;

export default function App() {
  const [tab, setTab] = useState<Tab>("home");
  const [room, setRoom] = useState<RoomSelection>(null);
  const [pinRequest, setPinRequest] = useState<PinRequest | null>(null);
  const [settingsFocus, setSettingsFocus] = useState<SettingsFocus | null>(null);

  useEffect(() => {
    setPinHandler(
      (wrongPin) =>
        new Promise<string>((resolve) => {
          setPinRequest({
            wrongPin,
            resolve: (pin) => {
              setPinRequest(null);
              resolve(pin);
            },
          });
        }),
    );
    return () => setPinHandler(null);
  }, []);

  function selectTab(next: Tab) {
    if (next === "home") setRoom(null); // tapping Home again returns to the room list
    setSettingsFocus(null);
    setTab(next);
  }

  let screen;
  if (tab === "home") {
    screen = room ? (
      <Room
        key={String(room.groupId)}
        groupId={room.groupId}
        onBack={() => setRoom(null)}
        onOpenSettings={() => {
          selectTab("settings");
          setSettingsFocus("add-devices"); // "Refresh keys" lands on the Sync button
        }}
      />
    ) : (
      <Home onOpenRoom={(groupId) => setRoom({ groupId })} />
    );
  } else if (tab === "scenes") {
    screen = <Scenes />;
  } else if (tab === "schedules") {
    screen = <Schedules />;
  } else {
    screen = <Settings focus={settingsFocus} />;
  }

  return (
    <div className="app">
      {screen}
      <TabBar active={tab} onSelect={selectTab} />
      {pinRequest && <PinPrompt request={pinRequest} />}
    </div>
  );
}
