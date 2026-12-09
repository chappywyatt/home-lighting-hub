# Home Lighting Hub

A small Python hub that controls Tuya smart lights locally (FastAPI, SQLite),
designed to run on a 32-bit ARM Tinker Board. You use it from a phone browser
on the home network at `http://<board-ip>:8080`. It is not reachable from outside the home.

## Install on the board

Run these on the board, in order.

1. Get the code: `git clone <repository-url> home-lighting-hub && cd home-lighting-hub`
2. Check the board can run the hub's dependencies (first time only):
   `sudo bash scripts/board_check.sh` (it should end with `BOARD OK`).
3. Install: `sudo scripts/install.sh`
   (creates the `lighthub` user, `/var/lib/lighting-hub`, the virtualenv in
   `/opt/lighting-hub`, and the systemd service and daily backup timer).
4. Check it is running: `systemctl status lighting-hub` (expect `active (running)`).
5. The installer prints `Open http://<board-ip>:8080`.

Data (database, keys, backups) lives in `/var/lib/lighting-hub`, readable only by `lighthub`.

## First-time setup

1. Open the app in a phone browser at the address the installer printed.
2. Open Settings and enter the Tuya cloud credentials.
3. Tap **Sync from Smart Life** to fetch the local keys for your devices.
4. Add devices (the app scans the home network and lists what it finds).
5. Make rooms (groups) and put devices in them.
6. Run the hardware check (below).

## Hardware check

On the board:

```
python3 scripts/hardware_check.py              # add --pin 1234 if a PIN is set
```

It flashes each device briefly, restores its previous state, and prints `PASS <name>` or
`FAIL <name>: <reason>` per device. The exit code is 1 if any device fails.
It uses only the standard library, so plain `python3` works.

## Updating

```
cd home-lighting-hub
git pull
sudo scripts/install.sh
```

## Refreshing keys after re-pairing a device

Re-pairing a device in Smart Life changes its local key. In the app, open Settings and
tap **Sync from Smart Life** again. Sync saves the new keys and clears "needs key refresh"
on every device the cloud returned a key for; the hub uses the new key from the next
command on, including for schedules and fades. If a device still shows "needs key refresh"
after a sync, the cloud has not seen the re-pairing yet: wait a minute and sync again.
Run the hardware check afterwards.

## Backups and restore

A backup of the database is written daily at 03:15 to
`/var/lib/lighting-hub/backups/hub-YYYYMMDD.db`; the newest 14 are kept.

To restore:

```
sudo systemctl stop lighting-hub
sudo cp /var/lib/lighting-hub/backups/hub-YYYYMMDD.db /var/lib/lighting-hub/hub.db
sudo rm -f /var/lib/lighting-hub/hub.db-wal /var/lib/lighting-hub/hub.db-shm
sudo chown lighthub:lighthub /var/lib/lighting-hub/hub.db
sudo systemctl start lighting-hub
```

The Tuya keys are in `secrets.json` in the same directory and are not part of the backup.

## Deploying to the board (checklist for Matt)

- [ ] `git clone` the repository and `cd` into it.
- [ ] `sudo bash scripts/board_check.sh` ends with `BOARD OK` and shows the clock as synchronized.
- [ ] `sudo scripts/install.sh` finishes with `Open http://...`.
- [ ] `systemctl status lighting-hub` shows `active (running)`.
- [ ] Complete the first-time setup above.
- [ ] `python3 scripts/hardware_check.py` prints `PASS` for both strip controllers and all four plugs.
- [ ] Record below what the white box by the strips synced as (controller, gateway or unsupported).
- [ ] `sudo reboot`, then once the board is back: `systemctl status lighting-hub` is active and
      the app's event log shows a new `hub_started` entry.

White box by the strips synced as: _(fill in after the first sync)_

## Development

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest                  # backend tests (the backup test needs the sqlite3 CLI)
cd web && npm install
npm test                          # web app tests
npm run build                     # rebuilds web/dist, which is committed
```

The board never needs Node: build `web/dist` on the development computer and commit it.
`HUB_DATA_DIR` overrides the data directory (default `/var/lib/lighting-hub`);
`HUB_STATIC_DIR` overrides where the built web app is served from.
