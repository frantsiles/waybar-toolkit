# Changelog
## [Unreleased]

## [0.14.0] - 2026-12-19

### Changed
- The whole interface takes its colors from the GTK theme, so it follows the system accent and palette instead of fixed colors: the CPU/RAM charts, per-core lines (hues rotated from the accent), Resources chart series and legend dots, the Processes kill button and CPU warnings, Startup's running mark, Waybar's style and catalog warnings, and the Monitors drag shadow. A test keeps fixed colors out of the CSS.
- Keybinds page: cleaner layout. Each row no longer repeats the technical dispatcher name (`exec_cmd`) under a bind that has a description; it is in the row's tooltip. Flags such as *works when locked* stay. Category headings use the theme accent with a thin rule and the count beside them, rows have more room and a hover highlight, and keys look like keycaps.
- Keybinds page: readable names for more keys: Caps Lock, Num Lock, Scroll Lock, Delete, Backspace, Insert, Home, End, Page Up/Down, Menu, Pause, the back/forward mouse buttons, media Stop, and punctuation (`/`, `,`, `.`, `-`, `=`, `[`, `]`…). Unknown keys show without underscores (`KP Enter`).

## [0.13.0] - 2026-12-15

### Added
- Wallpapers: **awww** support. The page uses whichever of hyprpaper and awww is running (or was last set up), applies with `awww img` per monitor or on all of them, and leaves saving to awww, which restores the last wallpaper by itself.

### Fixed
- Wallpapers: picking an image while awww was drawing the background started hyprpaper on top of it.
- Diagnostics: hyprpaper was reported as not running, with a button to start it, when another program (awww, swww, swaybg, wpaperd, mpvpaper) draws the wallpaper.

## [0.12.1] - 2026-12-14

### Fixed
- Waybar page: a module added from the catalog had no spacing, so it sat against the edge of its group (for example the new *Pause idle* coffee cup). On **Save**, every module added from the catalog that no rule in `style.css` targets gets a `padding: 0 8px` rule, with a backup of the file. Nothing is written if `style.css` doesn't exist, because creating it would replace Waybar's built-in style, or if the style editor has unsaved edits.

## [0.12.0] - 2026-12-14

### Added
- **`waybar-toolkit-idle`**: Waybar module to pause idle actions from the bar. It shows a coffee cup (crossed out while idle actions are on, highlighted while paused). Click toggles the pause until resumed, right click pauses for an hour (`pause N` for any length), middle click opens Idle & Lock. It uses the same `systemd-inhibit --what=idle` pause as the Idle & Lock page, so both stay in sync. The tooltip shows the end time and other programs keeping the system awake. `--signal N` refreshes the module right after a click. CSS classes `active`, `paused` and `stopped`.
- Waybar page: **Pause idle** in the module catalog.

## [0.11.0] - 2026-12-14

### Added
- **Network & Bluetooth** page (`-n` / `--network`), through `nmcli` and `bluetoothctl`:
  - Wi-Fi on/off; the current network with IP, signal and speed; nearby networks merged per name and sorted (connected, saved, signal), with connect / disconnect / forget. A new secured network asks for its password inline; it reaches NetworkManager through `passwd-file /dev/stdin` (never on a command line) and a profile that fails to connect is removed. Enterprise (802.1X) networks point to nm-applet/nmtui.
  - Ethernet state and address; saved VPN and WireGuard connections with an on/off switch.
  - Bluetooth on/off (unblocks rfkill first); paired devices with icon, connection and battery; connect, disconnect, forget; an 8-second search for nearby devices and one-click pairing (pair, trust, connect).
  - Refreshes every 10 s (not while a password is being typed).

## [0.10.0] - 2026-12-14

### Added
- **Diagnostics** page (`-D` / `--diagnostics`): checks screens left in standby, Wi-Fi/Bluetooth blocked by rfkill, network and internet, the last suspend, graphics driver errors since boot (NVIDIA flip timeouts and Xid, AMD/Intel GPU hangs), failed system and user services, Waybar/hypridle/hyprpaper/portal/notification daemon, free disk space and a pending restart. Problems come first, with one-click fixes where a normal user can fix them (turn screens on one by one, unblock Wi-Fi/Bluetooth, clear or restart a failed user service, start a missing program through Hyprland); root-only fixes are shown as a command to copy. **Copy report** puts the results on the clipboard as text.
  - A failed user service whose program is running anyway (e.g. started both by Hyprland and by systemd) is reported as harmless, with a button to clear it.

### Fixed
- The hub window could not be narrower than ~700 px: the utility grid asked for two columns even while hidden, so every page was clipped on a narrow tiled window. It now goes down to one column.

## [0.9.0] - 2026-12-14

### Added
- **Idle & Lock** page (`-i` / `--idle`): turn on/off and set the minutes for dimming the screen (with its brightness), locking, turning the screens off and suspending (optionally only on battery), and whether to lock before suspending. Edits `~/.config/hypr/hypridle.conf` in place after a backup — only the timeout, brightness and battery-condition lines change, a turned-off step is kept commented out as `#~ ` so it can come back — then restarts hypridle. Warns about an odd order (locking before dimming, suspending without locking).
  - **Pause** idle actions for 30 min, 1 h, 2 h or until resumed, through a `systemd-inhibit --what=idle` lock (the config isn't changed and the pause ends by itself).
  - Shows what closing the lid does (systemd-logind: on battery, plugged in, with an external screen), read-only.

## [0.8.0] - 2026-12-12

### Added
- **Resources** page (`-r` / `--resources`): live cards for processor (load, temperature, pressure), memory (swap, pressure), disks (read/write per physical disk with model and size, NVMe temperature, I/O pressure), network (download/upload per physical interface), each GPU (use, VRAM, temperature, power and the processes using its memory) and the battery (state, watts, time left), plus every hwmon temperature. Sampled in a background thread every 2 s.
  - NVIDIA through `nvidia-smi` (`pmon` for per-process VRAM); AMD/Intel through sysfs. A runtime-suspended NVIDIA GPU is shown as asleep instead of being woken up.
  - Pressure (PSI) values come with a tooltip explaining what they mean.
- Processes: **Disk** column with each process's storage reads + writes per second (`/proc/PID/io`; your own processes only, unless running as root).
- `waybar-toolkit-stats`: the tooltip adds CPU/disk temperature, GPU use/temperature/VRAM, disk and network rates and the battery. The bar text is unchanged.

### Changed
- Processes: the CPU-affinity checkboxes wrap onto several lines and the kernel-threads checkbox is labelled "Kernel", so the page fits narrower windows.

## [0.7.0] - 2026-12-12

### Added
- Processes → **Apps** view (now the default): one row per Hyprland app (from `hyprctl clients -j`) with its desktop name, icon, window title and workspace, adding up the CPU/RAM of every process under it. **Show** focuses its window and **Close** asks it to close (Lua dispatchers, with a fallback to the classic `focuswindow`/`closewindow`). Processes without a window are listed under "Other processes". Apps start folded.
- Processes: **priority (nice)** and **CPU affinity** controls in the details panel.
- Processes: kernel threads are hidden unless "Kernel threads" is ticked; a **pause** button freezes the list.

### Fixed
- The Processes page used a lot of CPU, and more the longer it stayed open: every 2 s it emptied the list and created new widgets for every row. Rows are now created once and updated in place (items are reused, so a re-sort only moves them), and `/proc` is read with plain string paths. Refresh work went from ~160 ms to ~25 ms; the open page now uses about 1.5 % of a CPU core.
- The empty details box is no longer shown when nothing is selected.

## [0.6.0] - 2026-12-12

### Added
- **Appearance** page (`-A` / `--appearance`): GTK 3 theme, dark/light preference, icon theme, cursor theme and size, interface and monospace fonts. Applied live through `gsettings` and saved to `gtk-3.0`/`gtk-4.0` `settings.ini` (other keys kept), `~/.icons/default/index.theme` and the Hyprland cursor (`hyprctl setcursor` now; `hl.env` cursor variables and `hyprctl setcursor` autostart lines in `hyprland.lua` updated after a backup, or a `waybar_toolkit_appearance.lua` include when the config has none). Revert restores the values from when the page was opened; a shortcut opens nwg-look.
- Waybar page tabs:
  - **Catalog**: about 20 ready-made modules (workspaces, window title, tray, battery, network, volume, clock, CPU, memory, disk, temperature, Bluetooth, media…) to add to any column. A module the bar already configures keeps its settings; adding it again creates `name#2`. Modules whose requirement is missing (no battery, no `pactl`…) are flagged.
  - **Style (CSS)**: edit `style.css` with a live check for CSS problems (GTK 3-only properties are not reported), jump to or create the rule for any module, save & apply (backup first, Waybar reloads), discard, or restore the previous version.
- Monitors → **Workspaces & auto** dialog:
  - **Workspaces per monitor**: bind workspaces 1–10 to monitors (with a "1–5 / 6–10" shortcut). Saved as `hl.workspace_rule` calls in `waybar_toolkit_workspaces.lua` (included from `hyprland.lua` after a backup); existing workspaces are moved at once.
  - **Automatic profiles** (kanshi-style): saved profiles can be marked automatic; when a monitor is plugged in or out, Hyprland applies the profile whose monitors are exactly the connected ones. Runs inside Hyprland (`monitor.added` / `monitor.removed` handlers), no extra daemon; switching profiles on/off needs no reload.
- **Startup Apps** page (`-a` / `--startup`): lists what Hyprland starts at login (`hl.on("hyprland.start", …)` in Lua configs, `exec-once` in `.conf`) with each program's running state. Turn entries off (the line is commented out) or on, add and remove commands, and save to the config with a backup; start, stop or re-run a program right now.
- Spanish interface translation. Every page, dialog, status message and the `--help` text are available in English and Spanish.
- **Settings** page (⚙ in the hub, `-S` / `--settings`) with an interface-language picker: Automatic (follows `LANG`), English or Español. The change applies immediately and is saved in `~/.config/waybar-toolkit/settings.json`.
- Keybinds search matches both the English and the translated text; the Markdown export uses the selected language.

### Changed
- Saving the Waybar config keeps the comments and formatting of `config.jsonc`: only the changed values are rewritten and new modules are appended. Before, every save rewrote the file as plain JSON and dropped all comments. Multi-bar configs still fall back to plain JSON.
- All utility pages now derive from `waybar_toolkit.utils.page.Page`, which installs each page's stylesheet once per display. Before, every visit to a page added another `Gtk.CssProvider` to the display.

### Fixed
- "Reload Waybar" (and "Save & Reload") sent SIGUSR2 to every process whose name contains "waybar" — including `waybar-toolkit` itself, which then exited. It now matches only the process named exactly `waybar`.

### Documentation
- README troubleshooting: rebuilding the Arch package after a Python minor-version upgrade.

## [0.5.0] - 2026-12-11

### Fixed
- With many utilities, a narrow tiled window (e.g. on a scaled monitor) clipped every page on the right: the hub's wrapped grid forced GTK to pick a width larger than the compositor gave. The hub now scrolls instead.

### Added
- **Keybinds** utility (`--keybinds` / `-k`): searchable list of the running Hyprland's keybinds from `hyprctl binds -j`, grouped by category, with readable key combos, flags (works when locked, repeats…), a filter for binds without a description and Markdown cheatsheet export. With a Lua config Hyprland does not report what an `exec_cmd` bind runs, so the page explains how to add `description = "…"` to each `hl.bind`.
- **System** utility (`--system` / `-s`): pending-reboot warning when the running kernel's modules are gone, disk list with mount/unmount (`udisksctl`) and "Mount at boot" (backs up `/etc/fstab` and appends a UUID entry with `nofail`; the commands are shown before `pkexec` asks for the password), pending repo/AUR updates, and start/stop/enable/disable for installed heavy services (Docker, Ollama, databases…).
- **Quick Controls** utility (`--quick` / `-q`): default sound output and microphone (moving playing streams to the new device), per-device volume and mute via `pactl`, power profile via `powerprofilesctl`, and night light via `hyprsunset` when installed.
- **Hyprland Settings** utility (`--hyprsettings` / `-H`): gaps, border width, rounding, opacity, dim, shadows, blur and animations applied live with `hyprctl eval`; **Save** writes only the changed values to `waybar_toolkit_settings.lua` (included at the end of `hyprland.lua`, which is backed up the first time), **Discard** reloads the config and **Reset saved** removes the toolkit's overrides.
- **Wallpapers** utility (`--wallpapers` / `-B`): thumbnail grid of a wallpapers folder (remembered), applied live on all monitors or one with a fit mode through `hyprctl hyprpaper wallpaper`, and **Make permanent** to rewrite the `wallpaper` blocks of `hyprpaper.conf` (backed up; other settings kept).
- `waybar_toolkit.utils.privileged`: runs root scripts through `pkexec` with values passed as arguments, never interpolated into shell code.

## [0.4.1] - 2026-12-11

### Changed
- Utilities now open inside the hub window instead of separate windows. A **← Back** button (or Esc / Alt+Left / the mouse back button) returns to the hub. `--monitors`, `--processes`, `--waybar` and `--defaults` open the hub window on that utility; if the app is already running (e.g. a second click in Waybar), the existing window switches to it instead of opening another window. The process list stops refreshing as soon as you leave it.

## [0.4.0] - 2026-12-11

### Added
- CI/CD with GitHub Actions: `ci.yml` runs `ruff` and `pytest` (Python 3.10 and 3.13) and builds the Arch package on every push to `main` and pull request; `release.yml` publishes a GitHub Release with the `.pkg.tar.zst` attached when a `vX.Y.Z` tag is pushed.
- Stable Arch `PKGBUILD` (`packaging/arch/`), a container build script, and `scripts/install-release.sh` to download and install a release package with pacman.
- Monitor Manager: **Make permanent** button (Hyprland with `hyprland.lua`). It applies the layout and writes it to `~/.config/hypr/waybar_toolkit_monitors.lua`; the first time it backs up `hyprland.lua` (`hyprland.lua.bak-<timestamp>`) and adds `pcall(require, "waybar_toolkit_monitors")` after the existing `hl.monitor` calls, so the layout is used at every login and survives `hyprctl reload`.
- Default Apps manager (`waybar-toolkit --defaults`, or the 🧩 tile in the hub): pick the app that opens links, folders, text, PDFs, images, video, audio, archives and `mailto:` links. Each category sets every MIME type the chosen app supports through Gio (same `~/.config/mimeapps.list` as `xdg-mime`), flags categories whose types open with different apps, lists `NoDisplay` handlers such as imv, and warns when a desktop-specific `<desktop>-mimeapps.list` would override the choice.

### Fixed
- The status message after Apply is no longer replaced by "N monitor(s) detected" when the layout refreshes.
- Applying monitor changes on Hyprland with a Lua config (0.57+, `hyprland.lua`) now works: requests are sent as `hyprctl eval hl.monitor({...})` instead of `keyword monitor`, which those versions reject with "unknown request". Any hyprctl reply other than `ok` is now reported as an error instead of being ignored (hyprctl exits 0 even on failure).
- Monitor Manager fits narrow (tiled) windows: the toolbar wraps onto two rows instead of forcing a minimum width wider than the window, which clipped the layout canvas, the profile controls and the Apply button. The canvas always scales the whole layout to fit (no forced minimum rectangle size) and handles negative monitor positions.
- Changing a monitor's scale no longer lays every monitor out in a single row; neighbours to the right and below shift by the size change, so stacks and gaps are preserved. Resolution and rotation changes reflow the layout the same way instead of leaving overlaps.
- Monitor swap now exchanges the two monitors along the axis that separates them, so vertical stacks stay vertical and horizontal rows keep their spans, without overlaps or gaps.
- Monitor layout sizes now account for 90°/270° rotation (width and height swap).
- Brightness/contrast reads and writes (`ddcutil`) run in a background thread, so the Monitor Manager no longer freezes; results for a previously selected monitor are discarded.
- Saving or restoring a Waybar config that is a symlink (e.g. stow-managed dotfiles) now writes to the link target instead of replacing the link, and keeps the original file mode.
- Trailing-comma removal in JSONC configs no longer alters string values such as `"a, ]"`.
- Brightness/contrast sliders for DDC/CI monitors now send VCP codes in hex (`10`/`12`); they previously sent `16`/`18`, which ddcutil reads as red/blue video gain.
- GPU Waybar module now reads metrics from `details` and no longer always shows "Datos no disponibles".
- Nvidia metrics use `nvidia-smi --query-gpu ... --format=csv` instead of parsing the human-readable table, which never contained the expected fields.
- GPU vendor detection reads PCI vendor IDs from `/sys/class/drm` (preferring the `boot_vga` card) instead of matching "Intel"/"AMD" anywhere in `lspci -v`; failing commands are no longer treated as success.

### Added
- AMD GPU usage, VRAM and temperature via amdgpu sysfs; temperature via hwmon for Intel when available.
- Unit tests for the brightness and GPU backends.

### Changed
- Startup no longer creates unused GPU backend instances.

## [0.3.2] - 2026-04-05

### Added
- Baseline quality tooling configuration for `pytest`, `ruff`, and `mypy` in project metadata.
- Initial unit tests for process tree/grouping logic and backend helper behavior.

### Changed
- Contributor workflow now includes explicit lint, format, test, and typecheck commands.
- Process refresh now reduces per-cycle `/proc` overhead by caching static per-PID metadata and using lighter dynamic reads.

### Fixed
- Replaced broad UI `except Exception` handling in critical monitor/process paths with domain-specific backend errors plus structured logging for unexpected failures.
## [0.3.1] - 2026-04-05

### Fixed
- Monitor swap selection logic now preserves the selected monitor by identity after drag-and-drop and left/right swaps, avoiding incorrect selection due to list reordering.

### Changed
- Added project contribution guidelines for human and AI contributors, including mandatory safety and quality rules for AI-generated code changes.

## [0.3.0] - 2026-04-05

### Added
- **Process Manager** — Full-featured process viewer and manager
  - Real-time CPU and RAM charts with ~2min history (Cairo rendering)
  - Three view modes: Flat (sortable), Tree (hierarchical), By User (grouped)
  - Clickable column headers for sorting by PID, Name, User, CPU%, MEM%, State
  - Search/filter by process name, command, user, or PID
  - Send signals to processes: SIGTERM, SIGKILL, SIGSTOP, SIGCONT, SIGHUP
  - Detailed process info panel: cmdline, exe, cwd, threads, memory, FDs, context switches
  - Auto-refresh every 2 seconds
- **Waybar stats module** (`custom/stats`)
  - Shows live CPU/RAM usage in Waybar bar text
  - Rich tooltip with CPU%, RAM usage, process count, load average, uptime
  - CSS classes for conditional styling: `normal`, `warning`, `critical`
  - Entry point: `waybar-toolkit-stats`
- New CLI flag `-p` / `--processes` to open Process Manager directly
- Middle-click on toolkit Waybar module opens Process Manager
- Process backend reads directly from `/proc` — no `psutil` dependency

## [0.2.0] - 2026-04-05

### Added
- Brightness control per monitor
  - Laptop displays (eDP): via `brightnessctl` backlight
  - External monitors: via `ddcutil` DDC/CI
  - Real-time slider with debounced apply (50ms backlight, 300ms DDC)
- Contrast control for DDC/CI-capable external monitors
- New `brightness.py` backend with auto-detection of backlight and DDC devices
- Visual section "☀ Brightness & Display" in monitor controls panel
- Graceful fallback: shows "not available" for unsupported displays

### Known Issues
- DDC/CI write operations do not work on NVIDIA proprietary drivers (brightness/contrast read-only on external monitors). This is an upstream NVIDIA driver limitation that also affects Waybar's backlight module. Workaround: install `ddcci-driver-linux-dkms` from AUR or use the monitor's physical OSD buttons.

## [0.1.1] - 2026-04-05

### Added
- Drag-and-drop monitor reordering in visual layout
  - Grab any monitor and drag it to swap with its neighbor
  - Visual feedback: drag shadow, drop indicator line, grab cursor
  - 6px drag threshold to distinguish clicks from drags

## [0.1.0] - 2026-04-05

### Added
- Initial release
- Monitor Manager utility
  - Visual monitor layout with Cairo rendering
  - Identify monitors (fullscreen overlay, auto-dismiss)
  - Swap monitor positions (left/right)
  - Change resolution, refresh rate, scale, transform
  - Apply changes via hyprctl (Hyprland) or wlr-randr (generic)
  - Save/load named monitor profiles
- Utility hub window with extensible grid layout
- Waybar custom module integration
- CLI support (`waybar-toolkit`, `waybar-toolkit -m`)
- Hyprland and generic wlroots compositor support
