# 🔧 Waybar Toolkit

A utility hub for Wayland compositors (Hyprland, Sway, wlroots-based) with Waybar integration.

Built with **Python + GTK4**. Manage your monitors, identify displays, swap positions, and save layout profiles — all from a clean GUI or directly from your Waybar.

## Features

### Process Manager
- **Real-time system stats** — Live CPU and RAM charts with 2-minute history (Cairo rendering)
- **Process list** — View all running processes with PID, name, user, CPU%, MEM%, and state
- **Four view modes**:
  - **Apps** (default) — One row per Hyprland app with its icon, window title and workspace, adding up the CPU/RAM of all its processes (a browser's renderers, a terminal's shell…); **Show** jumps to its window, **Close** asks it to close. Processes without a window are grouped under "Other processes"
  - **Flat** — Sortable list (click column headers to sort by any field)
  - **Tree** — Hierarchical parent→child view with expand/collapse
  - **By User** — Grouped by user with collapsible sections and per-group stats
- **Search & filter** — Instant search by process name, command, user, or PID
- **Send signals** — SIGTERM, SIGKILL, SIGSTOP, SIGCONT, SIGHUP to selected process
- **Priority and CPU affinity** — Change a process's nice value and which CPU cores it may use, from the details panel
- **Kernel threads hidden** by default (one checkbox shows them), and a **pause** button to freeze the list while you look at it
- **Light on resources** — Rows are updated in place instead of rebuilt; the page uses about 1–2 % of one CPU core while open
- **Process details** — Full command line, executable path, working directory, threads, memory, open FDs, context switches
- **Disk column** — Disk reads + writes per second for each of your processes (`/proc/PID/io`)
- **Waybar stats module** — `custom/stats` showing CPU/RAM in the bar; the tooltip adds CPU/disk temperature, GPU use/VRAM, disk and network rates, and the battery
- **No external dependencies** — reads directly from `/proc` (no `psutil` required)

### Resources
- **One page for the whole machine** — Live cards for processor (load, temperature), memory (swap), disks (read/write per disk, model, size, temperature), network (download/upload per interface), each GPU and the battery (charging state, watts, time left)
- **GPU** — Use, VRAM, temperature, power and which processes use its memory: NVIDIA through `nvidia-smi`, AMD/Intel through sysfs. A laptop's NVIDIA GPU that is asleep is reported as such, not woken up (that would cost battery)
- **Pressure (PSI)** — How much of the last 10 s programs spent waiting for CPU, memory or disk: shows when the system is really struggling, not just busy
- **All temperatures** — Every hwmon sensor in an expandable list
- Sampled in a background thread every 2 s; the page uses about 1 % of a CPU core

### Monitor Manager
- **Visual layout** — See your monitors as proportional rectangles with resolution, scale, and model info
- **Identify** — Flash a big number on each display (like Windows/KDE Plasma)
- **Drag & drop reorder** — Grab a monitor and drag it to swap positions
- **Swap positions** — Move monitors left/right with toolbar buttons
- **Brightness control** — Adjust brightness per monitor in real time
  - Laptop (eDP): via `brightnessctl` (backlight)
  - External monitors: via `ddcutil` (DDC/CI) — see [Known Limitations](#known-limitations)
- **Contrast control** — Adjust contrast on DDC/CI-capable external monitors
- **Configure** — Change resolution, refresh rate, scale, and transform per monitor
- **Apply** — Instantly apply changes via `hyprctl` or `wlr-randr`
- **Profiles** — Save and load named monitor layouts (e.g. "docked", "gaming")
- **Workspaces per monitor** — Bind workspaces 1–10 to monitors (`hl.workspace_rule`, saved in `waybar_toolkit_workspaces.lua`); existing workspaces move right away
- **Automatic profiles** — Like kanshi: mark profiles as automatic and Hyprland applies the one whose monitors are exactly the connected ones whenever a display is plugged in or out (`monitor.added` / `monitor.removed` handlers in `waybar_toolkit_autoprofiles.lua`; Lua configs, Hyprland ≥ 0.55)

### Network & Bluetooth
- **Wi-Fi** — Turn it on/off, see the current network (IP, signal, speed), list nearby networks (merged per name, strongest first, saved ones marked), connect, disconnect and forget. The password of a new network is typed in the page and handed to NetworkManager through stdin, never on a command line
- **Wired and VPN** — Ethernet state and address; switch saved VPN / WireGuard connections on and off
- **Bluetooth** — Turn it on/off (unblocking rfkill), paired devices with their type, connection and battery level; connect, disconnect, forget; search for nearby devices and pair them (pair + trust + connect). Devices that need a PIN must be paired with bluetoothctl or Blueman

### Waybar Config Manager
- **Modules** — Reorder, move between left/center/right, add and remove modules of each bar
- **Catalog** — Ready-made modules (battery, network, volume, clock, CPU, workspaces…) to add with one click; modules your bar already configures keep their settings, and missing requirements are flagged
- **Style (CSS)** — Edit `style.css` with a live problem check, jump to (or create) the rule of any module, then save & apply (Waybar reloads at once); restore the previous version
- **Keeps your comments** — Changes are written in place, so the comments and layout of a hand-written `config.jsonc` survive (multi-bar configs fall back to plain JSON)
- **Backups** — Every save of the config or the style first copies it to `~/.config/waybar/backups/`

### Default Apps
- **Per-category defaults** — Web browser, email, file manager, text editor, PDF, images, video, music and archives
- **One choice, all related types** — Picking a browser sets `http`, `https` and HTML together (only the types the app supports)
- **Mixed-state warning** — Flags categories whose types currently open with different apps
- **Standard storage** — Writes `~/.config/mimeapps.list` via Gio, like `xdg-mime default`

### Keybinds
- **Searchable list** — Every Hyprland keybind from `hyprctl binds -j`, with readable keys (`Super + Shift + Q`) and instant search
- **Grouped** — Apps & commands, windows, focus & move, workspaces, media keys, mouse; filter by category or by binds without a description
- **Descriptions** — Shows each bind's `description` (`hl.bind(keys, dispatcher, { description = "…" })` in `hyprland.lua`, `bindd` in `.conf`); binds without one are flagged
- **Markdown export** — Save a cheatsheet of all keybinds

### Diagnostics
- **Finds common problems** — Screens left in standby (DPMS), Wi-Fi/Bluetooth blocked (rfkill), no network or no internet, the last suspend and whether it woke up, graphics driver errors (NVIDIA flip timeouts / Xid, AMD and Intel GPU hangs), failed system and user services (and tells a harmless "started twice" apart from a real failure), Waybar/hypridle/hyprpaper/portal/notification daemon not running, low disk space and a pending restart
- **One-click fixes** — Turn the screens on, unblock Wi-Fi or Bluetooth, clear or restart a failed user service, start a missing session program. Things that need root are shown as a command to copy
- **Copy report** — The results as plain text, to paste in a chat or an issue

### System
- **Pending reboot** — Warns when the running kernel was upgraded and its modules removed (new modules such as NTFS or Docker networking fail until you reboot), with a Reboot button
- **Disks** — Every filesystem with size, usage, mount points; mount/unmount with `udisksctl`; system partitions are protected
- **Mount at boot** — Adds an `/etc/fstab` entry (UUID, `nofail`, `x-systemd.device-timeout=10s`, owner options for NTFS/exFAT/FAT) after backing up fstab; the exact commands are shown before `pkexec` asks for the password
- **Updates** — Pending repository updates (`checkupdates`, from `pacman-contrib`) and AUR updates (`paru`/`yay`), with a button to update in a terminal
- **Services** — Start/stop and enable/disable heavy services that are installed (Docker, Ollama, databases, libvirt, SSH…) through `systemctl` and polkit

### Quick Controls
- **Sound output & microphone** — Pick the default device (playing/recording audio moves to it), volume slider up to 150 % and mute per device, through `pactl` (PipeWire or PulseAudio)
- **Power profile** — Power saver / Balanced / Performance with `powerprofilesctl`
- **Night light** — Warm screen colours with `hyprsunset` and a temperature slider (optional dependency)

### Hyprland Settings
- **Live look & feel** — Gaps, border width, corner radius, window opacity, dim, shadows, blur and animations change instantly through `hyprctl eval` (Lua config, Hyprland 0.55+)
- **Save or discard** — Save writes only the values you changed to `~/.config/hypr/waybar_toolkit_settings.lua`, loaded by one `pcall(require, …)` line added at the end of `hyprland.lua` (backed up first); Discard reloads your config; Reset saved removes the toolkit's overrides

### Wallpapers
- **Thumbnails** — Browse a folder (default `~/Pictures/Wallpapers`, remembered) as a grid of thumbnails
- **Live, per monitor** — Click to apply on all monitors or just one, with fit mode (cover, contain, tile, fill), through `hyprctl hyprpaper wallpaper` or `awww img`
- **hyprpaper or awww** — Uses whichever is running, so one never covers the other. With [awww](https://codeberg.org/LGFae/awww) changes are animated (set the transition with its `AWWW_TRANSITION*` variables), there is no *tile* mode, and nothing needs saving: `awww-daemon` restores the last wallpaper when it starts, so just keep it in Startup Apps
- **Make permanent** (hyprpaper) — Rewrites the `wallpaper { … }` blocks of `hyprpaper.conf` (backed up first), keeping its other settings

### Startup Apps
- **What starts at login** — Lists the programs in Hyprland's autostart (`hl.on("hyprland.start", …)` in `hyprland.lua`, or `exec-once =` in `hyprland.conf`) with whether each one is running now
- **On/off without losing it** — Turning one off comments its line out; add or remove commands; changes are saved to your config after a backup
- **Right now** — Start, stop or re-run a program immediately (`systemctl --user start …` entries are stopped through systemd)

### Appearance
- **GTK theme & light/dark** — Pick the GTK 3 theme and the color scheme (dark, light or app default)
- **Icons, cursor and fonts** — Icon theme, cursor theme and size, interface and monospace fonts
- **Applied live and saved** — Writes `gsettings` (running apps update through xdg-desktop-portal-gtk), `gtk-3.0`/`gtk-4.0` `settings.ini` (other keys kept), `~/.icons/default/index.theme`, and sets the Hyprland cursor now and in `hyprland.lua` (existing `hl.env` / `hyprctl setcursor` lines are updated after a backup). **Revert** goes back to how it was; a shortcut opens `nwg-look` for more options

### Idle & Lock
- **Idle timeouts** — Turn on/off and set the minutes for dimming the screen (and how dim), locking the session, turning the screens off and suspending (optionally only on battery), plus *lock before suspending*. Saved in `~/.config/hypr/hypridle.conf` after a backup; only those lines change (your own commands and comments are kept, a turned-off step stays in the file as `#~ ` lines) and hypridle is restarted
- **Pause** — Stop dimming/locking/suspending for 30 min, 1 h, 2 h or until you resume (a `systemd-inhibit --what=idle` lock that hypridle honours; the config isn't touched)
- **Lid** — Shows what systemd-logind does when the lid closes on battery, plugged in and with an external screen (read-only: changing it needs root)

### Settings & language
- **English or Spanish** — The interface is available in English and Spanish. Pick a language in **Settings** (⚙ in the hub) or leave it on *Automatic* to follow the system locale (`LANG`); it switches immediately and is saved in `~/.config/waybar-toolkit/settings.json`

### Waybar Integration
- Custom Waybar module with one-click access
- Left-click opens the utility hub, right-click opens Monitor Manager directly
- Everything opens in one window: utilities replace the hub, and **← Back** (or Esc) returns to it; clicking Waybar again while it is open switches that window instead of opening a new one
- **Pause idle** module (`waybar-toolkit-idle`): a coffee-cup button that shows whether dimming/locking/suspend is on. Click pauses it until you click again, right click pauses it for an hour, middle click opens Idle & Lock. It's the same pause as on the Idle & Lock page, and the tooltip says until when and who else keeps the screen awake. Add it from the Waybar page's module catalog (*Pause idle*) or by hand:

```jsonc
"custom/idle": {
    "exec": "waybar-toolkit-idle",
    "return-type": "json",
    "interval": 30,
    "signal": 9,
    "on-click": "waybar-toolkit-idle toggle --signal 9",
    "on-click-right": "waybar-toolkit-idle pause 60 --signal 9",
    "on-click-middle": "waybar-toolkit -i"
}
```

  CSS classes: `#custom-idle.active`, `.paused`, `.stopped` (hypridle isn't running).

## Screenshots

*Coming soon*

## Requirements

- Python 3.10+
- GTK4 with PyGObject (`python-gobject`, `gtk4`)
- One of:
  - **Hyprland** (uses `hyprctl`)
  - **wlr-randr** (for Sway or other wlroots compositors)
- Optional (for brightness/contrast):
  - `brightnessctl` — laptop backlight control
  - `ddcutil` — external monitor DDC/CI control

## Installation

### Arch Linux — package from GitHub Releases (recommended)

Every release tag publishes a ready-to-install `waybar-toolkit-<version>-1-any.pkg.tar.zst`
on the [Releases page](https://github.com/frantsiles/waybar-toolkit/releases).
From a clone of the repository:

```bash
scripts/install-release.sh           # latest release
scripts/install-release.sh v0.4.0    # a specific tag
```

Or download the package by hand and install it:

```bash
sudo pacman -U ./waybar-toolkit-*-any.pkg.tar.zst
```

Updates are installed the same way; remove it with `sudo pacman -R waybar-toolkit`.

### Arch Linux — from source

```bash
# Install dependencies
sudo pacman -S python-gobject gtk4

# Clone and install
git clone https://github.com/frantsiles/waybar-toolkit.git
cd waybar-toolkit
pip install --user --break-system-packages .
```

Or use the install script:

```bash
./scripts/install.sh
```

### Serena MCP (desarrollo)

Para iniciar Serena apuntando a este proyecto:

```bash
./scripts/start-serena.sh
```

Comando directo equivalente:

```bash
uvx --from git+https://github.com/oraios/serena serena start-mcp-server --project /home/frantsiles/waybar-toolkit
```

Luego puedes abrir el dashboard en la URL que Serena muestre al iniciar (por ejemplo `http://127.0.0.1:24283/dashboard/index.html`).

### AUR (maintainer workflow)

This repository includes AUR template files for a `-git` package at:

- `packaging/aur/waybar-toolkit-git/PKGBUILD`
- `packaging/aur/waybar-toolkit-git/.SRCINFO`

Recommended flow before pushing to AUR (stable package workflow):

1. Create a release branch/PR and update `CHANGELOG.md` + `pyproject.toml` version.
2. Merge to `main`.
3. Create and push tag:

```bash
git checkout main
git pull
git tag -a vX.Y.Z -m "vX.Y.Z"
git push origin vX.Y.Z
```

4. The **Release** workflow (`.github/workflows/release.yml`) checks that the tag matches
   `pyproject.toml`, builds the Arch package with `packaging/arch/PKGBUILD` (running the
   test suite in `check()`), and publishes a GitHub Release with the package attached and
   the tag's CHANGELOG section as notes. Validate it with `scripts/install-release.sh vX.Y.Z`.
5. Only after validation, update/publish AUR metadata.

To build the Arch package locally (same as CI), with Docker:

```bash
docker run --rm -v "$PWD:/src" -w /src archlinux:base-devel packaging/arch/build-in-container.sh
# → dist-arch/waybar-toolkit-<version>-1-any.pkg.tar.zst
```

Every push to `main` and every pull request also runs **CI** (`.github/workflows/ci.yml`):
`ruff` + `pytest` on Python 3.10 and 3.13, plus the Arch package build, whose
`.pkg.tar.zst` is kept as a downloadable workflow artifact for 14 days.

To publish/update on AUR:

```bash
# Clone your AUR package repo
git clone ssh://aur@aur.archlinux.org/waybar-toolkit-git.git
cd waybar-toolkit-git

# Copy template files from this project
cp /path/to/waybar-toolkit/packaging/aur/waybar-toolkit-git/PKGBUILD .
cp /path/to/waybar-toolkit/packaging/aur/waybar-toolkit-git/.SRCINFO .

# Regenerate .SRCINFO (recommended) and publish
makepkg --printsrcinfo > .SRCINFO
git add PKGBUILD .SRCINFO
git commit -m "update package"
git push
```

### From source (any distro)

```bash
git clone https://github.com/frantsiles/waybar-toolkit.git
cd waybar-toolkit
pip install --user .
```

### Install directly from GitHub release tag (recommended on Arch: pipx)

```bash
sudo pacman -S python-pipx
pipx ensurepath
pipx install "git+https://github.com/frantsiles/waybar-toolkit.git@v0.14.0"
```

After `pipx ensurepath`, open a new terminal or run:

```bash
source ~/.bashrc
```

Then verify:

```bash
command -v waybar-toolkit
command -v waybar-toolkit-stats
```

## Troubleshooting

### `error: externally-managed-environment` on Arch

This is expected (PEP 668) when trying to install non-pacman Python apps with plain `pip` into the system/user environment.  
Use `pipx` or a virtualenv instead.

### `command not found` after `pipx install`

Your shell may not have reloaded `PATH` yet:

```bash
source ~/.bashrc
```

or open a new terminal.

### `pipx` warns about missing/incorrect app symlinks

If old wrappers already exist in `~/.local/bin`, recreate them via `pipx`:

```bash
rm -f ~/.local/bin/waybar-toolkit ~/.local/bin/waybar-toolkit-stats
pipx reinstall waybar-toolkit
```

### `ModuleNotFoundError: No module named 'waybar_toolkit'` after a system update

The Arch package installs into the site-packages of the Python version it was
built with (for example `/usr/lib/python3.14/site-packages`). When Arch moves to
a new Python minor version (3.14 → 3.15), that directory is no longer on the
path and the toolkit stops starting. Rebuild and reinstall the package for the
new Python:

```bash
cd ~/waybar-toolkit && git pull
docker run --rm -v "$PWD:/src" -w /src archlinux:base-devel \
  packaging/arch/build-in-container.sh
sudo pacman -U dist-arch/waybar-toolkit-*.pkg.tar.zst
```

Releases published after the Python update are already built for it, so
`scripts/install-release.sh` with a newer tag works too.

## Usage

```bash
# Open the utility hub
waybar-toolkit

# Open Monitor Manager directly
waybar-toolkit -m
waybar-toolkit --monitors

# Open Process Manager directly
waybar-toolkit -p
waybar-toolkit --processes

# Open Resources (disks, network, GPU, temperatures, battery) directly
waybar-toolkit -r
waybar-toolkit --resources

# Open Network & Bluetooth (Wi-Fi, VPN, Bluetooth devices) directly
waybar-toolkit -n
waybar-toolkit --network

# Open Waybar Config Manager directly
waybar-toolkit -w
waybar-toolkit --waybar

# Open Default Apps directly
waybar-toolkit -d
waybar-toolkit --defaults

# Open Keybinds directly
waybar-toolkit -k
waybar-toolkit --keybinds

# Open Diagnostics (find and fix common problems) directly
waybar-toolkit -D
waybar-toolkit --diagnostics

# Open System (reboot status, disks, updates, services) directly
waybar-toolkit -s
waybar-toolkit --system

# Open Quick Controls (audio, power profile, night light) directly
waybar-toolkit -q
waybar-toolkit --quick

# Open Hyprland Settings (gaps, borders, blur, animations) directly
waybar-toolkit -H
waybar-toolkit --hyprsettings

# Open Wallpapers (hyprpaper or awww) directly
waybar-toolkit -B
waybar-toolkit --wallpapers

# Open Startup Apps directly
waybar-toolkit -a
waybar-toolkit --startup

# Open Appearance (GTK theme, icons, cursor, fonts) directly
waybar-toolkit -A
waybar-toolkit --appearance

# Open Idle & Lock (dim, lock, screen off, suspend times) directly
waybar-toolkit -i
waybar-toolkit --idle

# Open Settings (interface language) directly
waybar-toolkit -S
waybar-toolkit --settings

# Print system stats as JSON (for Waybar)
waybar-toolkit-stats
```

## Waybar Configuration

Add to your Waybar config (`~/.config/waybar/config.jsonc`):

1. Add `"custom/toolkit"` and/or `"custom/stats"` to your modules array (e.g. `"modules-right"`)
2. Add the module definitions:

```json
"custom/toolkit": {
    "format": "🔧",
    "tooltip": true,
    "tooltip-format": "Waybar Toolkit",
    "on-click": "waybar-toolkit",
    "on-click-right": "waybar-toolkit --monitors",
    "on-click-middle": "waybar-toolkit --processes"
},
"custom/stats": {
    "exec": "waybar-toolkit-stats",
    "return-type": "json",
    "interval": 2,
    "tooltip": true,
    "on-click": "waybar-toolkit --processes"
}
```

## Monitor Profiles

Profiles are saved in `~/.config/waybar-toolkit/profiles/` as JSON files. They store position, resolution, scale, and transform for each monitor by output name.

This is useful when you frequently switch between setups (e.g. docking/undocking a laptop, switching a monitor between PC and a game console).

## Project Structure

```
waybar_toolkit/
├── app.py                    # GTK Application + CLI entry point
├── main_window.py            # Utility hub window
├── monitors/
│   ├── backend.py            # hyprctl/wlr-randr abstraction
│   ├── brightness.py         # Brightness/contrast (brightnessctl + ddcutil)
│   ├── monitor_canvas.py     # Visual monitor layout (Cairo)
│   ├── monitor_window.py     # Monitor Manager window
│   ├── identify.py           # Identify overlay per monitor
│   └── profiles.py           # Save/load monitor profiles
├── processes/
│   ├── backend.py            # /proc reader, signals, system stats
│   ├── charts.py             # Real-time CPU/RAM charts (Cairo)
│   ├── process_window.py     # Process Manager window
│   ├── tree.py               # Process tree & user grouping
│   └── waybar_stats.py       # JSON output for Waybar module
└── utils/
    └── compositor.py         # Compositor detection
```

## Known Limitations

### NVIDIA + DDC/CI (external monitor brightness/contrast)

On systems with **NVIDIA proprietary drivers**, `ddcutil` can **read** DDC/CI values (brightness, contrast) from external monitors but **cannot write** them. This is a known NVIDIA driver limitation that also affects Waybar's built-in backlight module — it only works on the laptop's primary display (eDP), not on external monitors.

This means:
- **Laptop display (eDP)**: Brightness slider works perfectly via `brightnessctl`
- **External monitors (HDMI/DP)**: Brightness and contrast sliders are displayed and read the current values, but changes will not take effect on NVIDIA

**Workaround options:**
- Install `ddcci-driver-linux-dkms` (AUR) which creates kernel backlight devices for external monitors, bypassing the `ddcutil` write issue
- Use the monitor's physical OSD buttons to adjust brightness/contrast
- On AMD/Intel GPUs, `ddcutil` write should work without issues

## Built With AI Assistance

This project was built with the help of **Oz (Warp AI)** as a development assistant. The architecture, code, and implementation were produced collaboratively — the author provided the vision, requirements, and testing, while the AI assisted with Python/GTK4 code generation.

Transparency matters. This is open source because the goal is to help the Wayland/Hyprland community, not to take credit for work that isn't entirely manual.

## Roadmap

Planned work (keybind viewer, system & maintenance page, quick controls, live Hyprland settings, wallpapers…) is tracked in [ROADMAP.md](ROADMAP.md).

## Contributing

Contributions are welcome! Feel free to open issues or PRs.

## Development Quality Checks

Install dev tooling:

```bash
pip install --user --break-system-packages -e ".[dev]"
```

Run checks:

```bash
python -m ruff check .
python -m pytest
python -m mypy
```

## License

MIT — see [LICENSE](LICENSE)
