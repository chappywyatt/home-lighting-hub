import json
from dataclasses import asdict, dataclass
from typing import Literal


@dataclass(frozen=True)
class LightState:
    power: bool
    mode: Literal["color", "white"] = "white"
    hue: int = 0  # 0-359
    sat: int = 0  # 0-100
    brightness: int = 100  # 1-100
    temp: int = 0  # 0 = warmest, 100 = coolest

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, s: str) -> "LightState":
        return cls(**json.loads(s))


@dataclass
class Device:
    id: int
    tuya_id: str
    name: str
    address: str
    version: str
    kind: Literal["color_light", "white_light", "plug", "unsupported"]
    group_id: int | None
    online: bool
    needs_key: bool
    last_state: LightState | None


@dataclass
class Group:
    id: int
    name: str


@dataclass
class Scene:
    id: int
    name: str
    states: dict[int, LightState]  # device_id -> state


@dataclass
class Schedule:
    id: int
    name: str
    enabled: bool
    trigger: Literal["fixed", "sunrise", "sunset"]
    time: str | None  # "HH:MM", fixed only
    offset_min: int  # sunrise/sunset only, may be negative
    days: list[int]  # 0 = Monday ... 6 = Sunday
    action: Literal["scene", "on", "off", "fade"]
    scene_id: int | None  # scene and fade
    group_id: int | None  # on and off
    fade_minutes: int  # fade only
    last_result: Literal["ok", "partial", "failed"] | None


@dataclass(frozen=True)
class Location:
    lat: float
    lon: float
    tz: str


@dataclass
class ActionResult:
    ok: list[int]
    failed: list[int]  # device ids
