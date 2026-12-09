# Home Lighting Hub: Design

Dec 7, 2026 · @Matthew Weathers

## Intent

A small always-on hub at home runs the schedule and color of the Tuya LED lights and smart plugs, and a phone web app is the remote for it. Control stays on the home network, so lights respond quickly and schedules keep running when the internet is down.

This is sized as a project: one service, one phone app, roughly 20 to 30 files, built in six to eight reviewed steps. Nothing gets built until this design is approved.

## Goals, non-goals and anti-goals

Version one does four things, all requested:

- Fixed-time schedules by day of week: on, off, color and brightness.
- Sunrise and sunset triggers, with an offset in minutes, that track daylight through the year.
- Scenes: one tap sets a group of lights to a saved look, including TV-watching presets for color and intensity.
- Gradual fades, with two built-in uses: a wake-up fade in the morning and a wind-down fade in the evening.
- Adding devices: a new light or plug paired in Smart Life can be found and added from the app's Settings screen.
- Easy editing: every schedule, scene and fade can be changed from the phone in a few taps. Smart Life's schedules are hard to use and hard to modify, which is the reason for this project.

Non-goals for version one:

- Control from outside the home network.
- Built-in voice recognition. Voice control comes in a second phase through the phone's own assistant, which calls a scene on the hub.
- Motion sensors or device types other than lights and plugs.
- Separate user accounts. Everyone in the house uses the same app.
- Pairing a device to Wi-Fi for the first time. Smart Life keeps that job.

Anti-goals, meaning it has failed even if it works:

- A schedule silently does not fire and nothing in the app says so.
- The lights depend on Tuya's cloud to run day to day.
- Keeping it running needs regular hands-on fixing.

## Constraints

Five facts about Tuya local control and the hardware set the limits.

- **Local keys.** Each Wi-Fi device has a secret local key that the Smart Life app does not show. It is fetched once through Tuya's cloud, either with the [tinytuya setup wizard](https://pypi.org/project/tinytuya) and a free Tuya developer account, or with a [QR login through Smart Life](https://privatehomelab.com/?p=5739). After that, control needs no cloud.
- **Keys change on re-pairing.** Resetting or re-pairing a device gives it a new key, so the hub needs a refresh-keys step.
- **Wi-Fi devices only.** A device that appears in Smart Life over Bluetooth alone has no local network interface and cannot be controlled this way.
- **Protocol versions.** Devices speak version 3.3, 3.4 or 3.5 of the local protocol. tinytuya lists all three; each device's version is detected at setup and stored.
- **Hub hardware.** The planned hub is the ASUS Tinker Board Rev 1.2, an older 32-bit ARM board. A small Python service is within its reach; this must be confirmed on the board in the first build step.

Two network conditions follow:

- The hub and the lights must be on the same home network, and each light should keep a fixed address through a DHCP reservation on the router.
- The hub needs correct time from the network to fire schedules on time.

### Devices today

Six devices are in scope now, none of them Bluetooth-only, and the count will grow.

| Device | Count | Notes |
| --- | --- | --- |
| LED strip controller, Tuya model WB5 (Wi-Fi and Bluetooth, 5 in 1) | 2 | Each drives one strip. Five channels: red, green, blue, warm white, cool white |
| Round smart plug, model ET01 | 4 | On and off only; rated 15 A |
| White box near the strips | 1 | Role unconfirmed: a second controller or a gateway. The setup scan settles it |

Philips Hue lights are being retired. Replacement color lights need to be Tuya Wi-Fi devices that pair in Smart Life.

## Approaches

Matt chose a custom hub with a phone web app, after choosing local network control over Tuya's cloud API.

| Approach | What it is | Trade-off | Outcome |
| --- | --- | --- | --- |
| Custom hub and phone web app | A Python service on the Tinker Board talks to the lights and serves the app | Fewest moving parts and fully owned; every feature must be built | Chosen |
| Home Assistant with its own app | Install Home Assistant and configure its Tuya integration | Least to build; it is someone else's app, and its fit on the 32-bit board is unconfirmed | Not chosen |
| Home Assistant engine, custom front end | Home Assistant runs the lights; a custom app sits on top | Proven engine with an owned interface; two systems to maintain | Not chosen |
| Tuya Cloud API on Vercel and Supabase | A hosted app calls Tuya's cloud | Works from anywhere; depends on internet and Tuya's service | Ruled out when local control was chosen |

## Architecture decisions

The phone talks to the hub over home Wi-Fi, and the hub talks to each light directly. The hub owns all schedules, so they fire whether or not a phone is nearby. Every technology choice below is the architect's call, not something Matt specified.

| Decision | Choice | Why |
| --- | --- | --- |
| System boundary | The hub controls already-paired Tuya Wi-Fi lights and plugs on the home network | Pairing and firmware stay with Smart Life; keeping the scope narrow keeps it reliable |
| Components | One Python service with four parts: device layer, scheduler, fade engine, web API. One phone web app | A single process on one board has the fewest failure points |
| Device layer | The tinytuya library, behind a thin interface of our own | tinytuya handles protocols 3.3 to 3.5; our interface lets tests run against fake devices |
| Data store | SQLite file on the hub | No database server to run; one file to back up |
| Web API | FastAPI serving JSON plus the app's files | One service to install and start; small footprint on the board |
| Phone app | React web app, installable to the home screen | Matches Matt's existing React work; no app store involved |
| Sun times | Calculated on the hub from the home's location | No internet lookup needed at run time |
| Access control | Home network only, with an optional PIN on the app | A single household does not need accounts; no ports are opened to the internet |
| Secrets | Local keys live in a file on the hub readable only by the service, never in the code repository | A leaked key lets anyone on the network control that device |
| Deployment | Code in a private GitHub repository; an install script sets it up as a service that starts on boot | Updates are a pull and restart; a reboot recovers by itself |

### Data model

- **Device:** name, Tuya ID, address, protocol version, type (color light, white light, plug), online status.
- **Group:** a named set of devices, usually a room.
- **Scene:** a saved look, holding power, color and brightness for each device in it.
- **Schedule:** a trigger (fixed time and days, or sunrise or sunset with an offset), a target (group or scene), an action (on, off, apply scene, fade to scene over N minutes), and an enabled flag.
- **Event log:** every schedule firing and every failed command, with time and reason.

### Fades

The hub runs a fade by sending small color and brightness steps every few seconds until the target is reached. A manual change from the app during a fade cancels that fade for the affected lights. Smart plugs take on and off only and are skipped by fades.

### When things fail

- **A light does not answer.** The hub retries with increasing delays, marks the light offline in the app and logs it.
- **A key stops working.** The light is flagged as needing a key refresh, with the steps shown in the app.
- **The hub restarts.** The service starts on boot and applies the most recent state each schedule should have produced, so an outage does not leave lights in yesterday's state.
- **A light's address changes.** The hub rescans the network and matches the light by its Tuya ID.

### Testing

- Automated tests for schedule timing, covering days of week, daylight saving changes and sun offsets.
- Automated tests for fade steps and cancellation.
- Automated tests of the web API against fake devices.
- A hardware check script that turns each real device on, changes its color and reads back its state. This runs at setup and after any key refresh.

Each build step ships with its own tests, and a step is not finished until they pass on the Tinker Board.

## The phone app

The app has four screens, reached from a bar at the bottom. The layout is a proposal; mockups can follow before the app is built.

| Screen | What it shows | What you can do |
| --- | --- | --- |
| Home | Each room with its on or off state and current scene | Toggle a room; open it to set color and brightness per light or pick a scene |
| Schedules | Every schedule with its next run time and last result | Add, edit, pause or delete a schedule |
| Scenes | Saved looks | Create a scene from the current state of a room, rename it, apply it |
| Settings | Devices and their status, home location, event log | Add new devices, rename them, assign rooms, refresh keys, run the hardware check |

A failed schedule shows a visible warning on the Home screen until it is acknowledged.

## Calls to check and open questions

Six calls were made on Matt's behalf. Any of them can be reversed before the build starts.

1. The Tinker Board is the hub, sharing duty with its planned kitchen display role.
2. Version one works on home Wi-Fi only. Access from elsewhere can be added later with a private tunnel such as Tailscale.
3. There are no user accounts, only an optional PIN.
4. Smart Life stays installed as the fallback and for pairing, with its own schedules switched off so the two do not fight.
5. After a restart, the hub catches lights up to where the schedule says they should be.
6. Smart plugs are on and off only.

Three questions are still open:

- [ ] Which voice assistant does the household use: Siri, Alexa or Google?
- [ ] Are the phones iPhone, Android or both?
- [ ] Is the white box by the strips a gateway that the strips depend on, or a controller in its own right? The setup scan answers this if unknown.

## Next step

Matt approved this design on 7 December 2026. The build plan for Claude Code has ten tasks, each with its tests. Two decisions were added in the plan: device keys are pulled through a free Tuya developer account from the app's Settings screen, and the phone app is built on the development computer so the Tinker Board never needs Node.

## Sources

- [tinytuya on PyPI](https://pypi.org/project/tinytuya): setup wizard, local keys, device classes.
- [Getting a Tuya local key without a developer account](https://privatehomelab.com/?p=5739)
- [Tuya protocol versions 3.3, 3.4 and 3.5](https://privatehomelab.com/tuya-local-protocol-version-3-3-3-4-3-5-explained/)
- [Tuya Local for Homey](https://community.homey.app/t/app-pro-tuya-local/154077.md): Bluetooth-only devices have no local control.
