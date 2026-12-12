"""Monitor Manager window — view, identify, and configure monitors."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.monitors.arrange_dialog import ArrangeDialog, refresh_autoprofiles  # noqa: E402
from waybar_toolkit.monitors.backend import (  # noqa: E402
    Monitor,
    MonitorApplyError,
    MonitorBackend,
    MonitorBackendError,
    MonitorBackendUnavailableError,
    MonitorDetectionError,
)
from waybar_toolkit.monitors.brightness import BrightnessBackend  # noqa: E402
from waybar_toolkit.monitors.identify import show_identify  # noqa: E402
from waybar_toolkit.monitors.info import MonitorInfoPanel  # noqa: E402
from waybar_toolkit.monitors.monitor_canvas import MonitorCanvas  # noqa: E402
from waybar_toolkit.monitors.persist import make_permanent  # noqa: E402
from waybar_toolkit.monitors.profiles import ProfileManager  # noqa: E402
from waybar_toolkit.utils.background import (  # noqa: E402
    CoalescingWorker,
    LatestRequest,
    run_in_background,
)
from waybar_toolkit.utils.page import Page  # noqa: E402

CSS = """
.monitor-window {
    background-color: @window_bg_color;
    color: @window_fg_color;
}
.section-title {
    font-size: 13px;
    font-weight: bold;
    color: @window_fg_color;
}
.info-label {
    font-size: 12px;
    color: alpha(@window_fg_color, 0.55);
}
.info-value {
    font-size: 12px;
    color: @window_fg_color;
}
.action-button {
    padding: 6px 16px;
    border-radius: 6px;
    font-size: 12px;
}
.apply-button {
    background-color: @accent_bg_color;
    color: @accent_fg_color;
}
.apply-button:hover {
    background-color: lighter(@accent_bg_color);
}
.identify-button {
    background-color: @card_bg_color;
    color: @window_fg_color;
}
.identify-button:hover {
    background-color: lighter(@card_bg_color);
}
.swap-button {
    background-color: @card_bg_color;
    color: @window_fg_color;
    min-width: 36px;
}
.swap-button:hover {
    background-color: lighter(@card_bg_color);
}
.status-bar {
    background-color: @headerbar_bg_color;
    padding: 4px 12px;
    font-size: 11px;
    color: alpha(@window_fg_color, 0.55);
}
.brightness-section {
    margin-top: 8px;
    padding: 10px 12px;
    border-radius: 8px;
    background-color: @card_bg_color;
}
.brightness-label {
    font-size: 12px;
    color: @window_fg_color;
    min-width: 40px;
}
.brightness-value {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.7);
    min-width: 32px;
}
.brightness-slider slider {
    background-color: @accent_bg_color;
}
.brightness-slider trough {
    background-color: alpha(@window_fg_color, 0.15);
}
.brightness-unsupported {
    font-size: 11px;
    font-style: italic;
    color: alpha(@window_fg_color, 0.35);
}
"""

logger = logging.getLogger(__name__)

# Index = Hyprland transform value (0–7).
_TRANSFORMS = (
    N_("Normal"), "90°", "180°", "270°",
    N_("Flipped"), N_("Flipped 90°"), N_("Flipped 180°"), N_("Flipped 270°"),
)

class MonitorPage(Page):
    """The Monitor Manager window."""

    TITLE = N_("Monitor Manager")
    DEFAULT_SIZE = (680, 520)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self.add_css_class("monitor-window")

        self._app = app
        self._backend = MonitorBackend()
        self._brightness = BrightnessBackend()
        self._monitors: list[Monitor] = []
        self._profiles = ProfileManager()
        self._has_profiles = False
        self._debounce_ids: dict[str, int] = {}  # key -> GLib source id
        # ddcutil calls take 0.5–2 s: run them off the main thread.
        self._brightness_read = LatestRequest()
        self._brightness_writer = CoalescingWorker(
            self._write_brightness_value,
            self._on_brightness_written,
            GLib.idle_add,
        )


        # Main layout
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        main_box.set_vexpand(True)
        self.append(main_box)

        # --- Top: Canvas ---
        self._canvas = MonitorCanvas()
        self._canvas.set_content_height(220)
        self._canvas.connect_select(self._on_monitor_selected)
        self._canvas.connect_swap(self._on_drag_swap)
        main_box.append(self._canvas)

        # --- Toolbar: Identify + Swap ---
        # Two groups in a FlowBox so the toolbar wraps on narrow (tiled)
        # windows instead of forcing a minimum width wider than the window.
        toolbar = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=False,
            column_spacing=8,
            row_spacing=8,
            max_children_per_line=2,
            margin_start=12,
            margin_end=12,
            margin_top=8,
            margin_bottom=8,
        )
        main_box.append(toolbar)

        actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.append(actions_box)

        identify_btn = Gtk.Button(label=_("⬜ Identify"))
        identify_btn.add_css_class("action-button")
        identify_btn.add_css_class("identify-button")
        identify_btn.connect("clicked", self._on_identify)
        actions_box.append(identify_btn)

        swap_left_btn = Gtk.Button(label=_("◀ Move Left"))
        swap_left_btn.add_css_class("action-button")
        swap_left_btn.add_css_class("swap-button")
        swap_left_btn.connect("clicked", self._on_swap_left)
        actions_box.append(swap_left_btn)

        swap_right_btn = Gtk.Button(label=_("Move Right ▶"))
        swap_right_btn.add_css_class("action-button")
        swap_right_btn.add_css_class("swap-button")
        swap_right_btn.connect("clicked", self._on_swap_right)
        actions_box.append(swap_right_btn)

        arrange_btn = Gtk.Button(label=_("🗂 Workspaces & auto"))
        arrange_btn.set_tooltip_text(
            _("Bind workspaces to monitors and apply profiles automatically when a monitor is plugged in")
        )
        arrange_btn.add_css_class("action-button")
        arrange_btn.add_css_class("identify-button")
        arrange_btn.connect("clicked", self._on_arrange)
        actions_box.append(arrange_btn)

        refresh_btn = Gtk.Button(label=_("↻ Refresh"))
        refresh_btn.add_css_class("action-button")
        refresh_btn.add_css_class("identify-button")
        refresh_btn.connect("clicked", lambda *_args: self._load_monitors())
        actions_box.append(refresh_btn)

        # Profile dropdown
        profile_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        profile_box.set_halign(Gtk.Align.END)
        profile_label = Gtk.Label(label=_("Profile:"))
        profile_label.add_css_class("info-label")
        profile_box.append(profile_label)

        self._profile_dropdown = Gtk.DropDown.new_from_strings([_("(none)")])
        self._profile_dropdown.set_size_request(120, -1)
        profile_box.append(self._profile_dropdown)

        save_profile_btn = Gtk.Button(label=_("💾 Save"))
        save_profile_btn.add_css_class("action-button")
        save_profile_btn.add_css_class("identify-button")
        save_profile_btn.connect("clicked", self._on_save_profile)
        profile_box.append(save_profile_btn)

        load_profile_btn = Gtk.Button(label=_("📂 Load"))
        load_profile_btn.add_css_class("action-button")
        load_profile_btn.add_css_class("identify-button")
        load_profile_btn.connect("clicked", self._on_load_profile)
        profile_box.append(load_profile_btn)

        toolbar.append(profile_box)

        # --- Separator ---
        main_box.append(Gtk.Separator())

        # --- Controls panel ---
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        main_box.append(scroll)

        self._controls_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8,
            margin_start=16, margin_end=16, margin_top=12, margin_bottom=12,
        )
        scroll.set_child(self._controls_box)

        # --- Bottom: Apply bar ---
        bottom_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8,
            margin_start=12, margin_end=12, margin_top=8, margin_bottom=8,
        )
        main_box.append(Gtk.Separator())
        main_box.append(bottom_bar)

        self._status_label = Gtk.Label(label=_("Ready"))
        self._status_label.add_css_class("status-bar")
        self._status_label.set_hexpand(True)
        self._status_label.set_halign(Gtk.Align.START)
        bottom_bar.append(self._status_label)

        permanent_btn = Gtk.Button(label=_("📌 Make permanent"))
        permanent_btn.set_tooltip_text(
            _(
                "Apply and save this layout to Hyprland's config so it is used "
                "at every login"
            )
        )
        permanent_btn.add_css_class("action-button")
        permanent_btn.add_css_class("identify-button")
        permanent_btn.connect("clicked", self._on_make_permanent)
        bottom_bar.append(permanent_btn)

        apply_btn = Gtk.Button(label=_("✔ Apply"))
        apply_btn.add_css_class("action-button")
        apply_btn.add_css_class("apply-button")
        apply_btn.connect("clicked", self._on_apply)
        bottom_bar.append(apply_btn)

        # Load monitors
        self._load_monitors()

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def _load_monitors(self) -> bool:
        """Fetch monitors from backend and update UI; False on error."""
        try:
            self._monitors = self._backend.get_monitors()
            self._monitors.sort(key=lambda m: m.x)
            self._canvas.set_monitors(self._monitors)
            self._update_controls(0)
            self._update_profiles_dropdown()
            self._set_status(
                _("{count} monitor(s) detected").format(count=len(self._monitors))
            )
            return True
        except (MonitorBackendUnavailableError, MonitorDetectionError) as exc:
            self._set_status(_("Error loading monitors: {error}").format(error=exc))
        except MonitorBackendError:
            logger.exception("Monitor backend error while loading monitors")
            self._set_status(_("Error loading monitors"))
        except Exception:
            logger.exception("Unexpected error while loading monitors")
            self._set_status(_("Unexpected error loading monitors"))
        return False

    def _update_profiles_dropdown(self) -> None:
        names = self._profiles.list_profiles()
        self._has_profiles = bool(names)
        if not names:
            names = [_("(none)")]
        self._profile_dropdown.set_model(Gtk.StringList.new(names))

    # ------------------------------------------------------------------
    # Controls for selected monitor
    # ------------------------------------------------------------------

    def _update_controls(self, index: int) -> None:
        """Rebuild controls panel for the selected monitor."""
        # Drop results of brightness reads started for the previous panel.
        self._brightness_read.invalidate()
        # Clear existing
        child = self._controls_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self._controls_box.remove(child)
            child = next_child

        if not self._monitors or index >= len(self._monitors):
            return

        mon = self._monitors[index]

        # Title
        title = Gtk.Label(label=mon.display_name)
        title.add_css_class("section-title")
        title.set_halign(Gtk.Align.START)
        self._controls_box.append(title)

        # Info grid
        grid = Gtk.Grid(column_spacing=16, row_spacing=6)
        self._controls_box.append(grid)

        row = 0

        # Output name
        grid.attach(_label(_("Output:")), 0, row, 1, 1)
        grid.attach(_value(mon.name), 1, row, 1, 1)
        row += 1

        # Position
        grid.attach(_label(_("Position:")), 0, row, 1, 1)
        grid.attach(_value(f"{mon.x}, {mon.y}"), 1, row, 1, 1)
        row += 1

        # Resolution / mode dropdown
        grid.attach(_label(_("Resolution:")), 0, row, 1, 1)
        mode_strings = [m.label for m in mon.modes]
        if not mode_strings:
            mode_strings = [f"{mon.width}x{mon.height}@{mon.refresh_rate:.0f}Hz"]

        mode_dropdown = Gtk.DropDown.new_from_strings(mode_strings)

        # Select current mode
        current_label = f"{mon.width}x{mon.height}@{mon.refresh_rate:.0f}Hz"
        for i, ms in enumerate(mode_strings):
            if ms == current_label:
                mode_dropdown.set_selected(i)
                break

        mode_dropdown.connect("notify::selected", self._on_mode_changed, index)
        grid.attach(mode_dropdown, 1, row, 1, 1)
        row += 1

        # Scale
        grid.attach(_label(_("Scale:")), 0, row, 1, 1)
        scale_adj = Gtk.Adjustment(
            value=mon.scale, lower=0.5, upper=3.0, step_increment=0.25
        )
        scale_spin = Gtk.SpinButton(adjustment=scale_adj, digits=2)
        scale_spin.connect("value-changed", self._on_scale_changed, index)
        grid.attach(scale_spin, 1, row, 1, 1)
        row += 1

        # Transform
        grid.attach(_label(_("Transform:")), 0, row, 1, 1)
        transforms = [_(t) for t in _TRANSFORMS]
        transform_dropdown = Gtk.DropDown.new_from_strings(transforms)
        transform_dropdown.set_selected(mon.transform)
        transform_dropdown.connect(
            "notify::selected", self._on_transform_changed, index
        )
        grid.attach(transform_dropdown, 1, row, 1, 1)

        # --- Brightness / Contrast section ---
        self._build_brightness_controls(mon)

        # --- Monitor Info panel (EDID + DDC/CI) ---
        self._controls_box.append(MonitorInfoPanel(mon, self._brightness))

    def _build_brightness_controls(self, mon: Monitor) -> None:
        """Build brightness/contrast sliders for the given monitor."""
        has_brightness = self._brightness.supports_brightness(mon.name)
        has_contrast = self._brightness.supports_contrast(mon.name)

        if not has_brightness and not has_contrast:
            note = Gtk.Label(
                label=_("☀ Brightness control not available for this display")
            )
            note.add_css_class("brightness-unsupported")
            note.set_halign(Gtk.Align.START)
            note.set_margin_top(8)
            self._controls_box.append(note)
            return

        section = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6
        )
        section.add_css_class("brightness-section")
        self._controls_box.append(section)

        section_title = Gtk.Label(label=_("☀ Brightness & Display"))
        section_title.add_css_class("section-title")
        section_title.set_halign(Gtk.Align.START)
        section.append(section_title)

        loading = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        spinner = Gtk.Spinner()
        spinner.start()
        loading_label = Gtk.Label(label=_("Reading current values…"))
        loading_label.add_css_class("brightness-unsupported")
        loading.append(spinner)
        loading.append(loading_label)
        section.append(loading)

        token = self._brightness_read.begin()
        name = mon.name

        def _read() -> tuple[int | None, int | None]:
            brightness = (
                self._brightness.get_brightness(name) if has_brightness else None
            )
            contrast = (
                self._brightness.get_contrast(name) if has_contrast else None
            )
            return brightness, contrast

        run_in_background(
            _read,
            lambda values: self._on_brightness_read(
                token, section, loading, name, has_brightness, has_contrast, values
            ),
            GLib.idle_add,
        )

    def _on_brightness_read(
        self,
        token: int,
        section: Gtk.Box,
        loading: Gtk.Box,
        monitor_name: str,
        has_brightness: bool,
        has_contrast: bool,
        values: tuple[int | None, int | None],
    ) -> bool:
        """Populate brightness/contrast sliders once the worker returns."""
        # The user switched monitor (or controls were rebuilt) meanwhile.
        if not self._brightness_read.is_current(token):
            return GLib.SOURCE_REMOVE

        brightness, contrast = values
        section.remove(loading)

        if has_brightness:
            section.append(
                self._make_slider_row(
                    _("Brightness"),
                    brightness if brightness is not None else 50,
                    monitor_name,
                    "brightness",
                )
            )

        if has_contrast:
            section.append(
                self._make_slider_row(
                    _("Contrast"),
                    contrast if contrast is not None else 50,
                    monitor_name,
                    "contrast",
                )
            )
        return GLib.SOURCE_REMOVE

    def _make_slider_row(
        self, label_text: str, value: int, monitor_name: str, prop: str
    ) -> Gtk.Box:
        """Create a labeled slider row with percentage display."""
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        label = Gtk.Label(label=label_text)
        label.add_css_class("brightness-label")
        label.set_halign(Gtk.Align.START)
        row.append(label)

        adjustment = Gtk.Adjustment(
            value=value, lower=0, upper=100, step_increment=1, page_increment=5
        )
        scale = Gtk.Scale(
            orientation=Gtk.Orientation.HORIZONTAL, adjustment=adjustment
        )
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.add_css_class("brightness-slider")
        row.append(scale)

        pct_label = Gtk.Label(label=f"{value}%")
        pct_label.add_css_class("brightness-value")
        row.append(pct_label)

        # Debounced change handler
        is_ddc = not monitor_name.startswith("eDP")
        debounce_ms = 300 if is_ddc else 50

        scale.connect(
            "value-changed",
            self._on_brightness_slider_changed,
            pct_label,
            monitor_name,
            prop,
            debounce_ms,
        )

        return row

    def _on_brightness_slider_changed(
        self,
        scale: Gtk.Scale,
        pct_label: Gtk.Label,
        monitor_name: str,
        prop: str,
        debounce_ms: int,
    ) -> None:
        """Handle slider value change with debounce."""
        value = int(scale.get_value())
        pct_label.set_text(f"{value}%")

        # Cancel previous pending call for this monitor+prop
        key = f"{monitor_name}:{prop}"
        if key in self._debounce_ids:
            GLib.source_remove(self._debounce_ids[key])

        self._debounce_ids[key] = GLib.timeout_add(
            debounce_ms,
            self._apply_brightness_value,
            monitor_name,
            prop,
            value,
        )

    def _apply_brightness_value(
        self, monitor_name: str, prop: str, value: int
    ) -> bool:
        """Apply the brightness/contrast value (called after debounce)."""
        key = f"{monitor_name}:{prop}"
        self._debounce_ids.pop(key, None)
        self._brightness_writer.submit((monitor_name, prop), value)
        return False  # Don't repeat

    def _write_brightness_value(self, key: tuple[str, str], value: int) -> bool:
        """Worker thread: run the (slow) brightness/contrast setter."""
        monitor_name, prop = key
        if prop == "brightness":
            return self._brightness.set_brightness(monitor_name, value)
        return self._brightness.set_contrast(monitor_name, value)

    def _on_brightness_written(
        self, key: tuple[str, str], value: int, ok: bool
    ) -> bool:
        """Main thread: report the result of a background write."""
        _monitor_name, prop = key
        if prop == "brightness":
            if ok:
                self._set_status(_("Brightness → {value}%").format(value=value))
            else:
                self._set_status(_("✘ Failed to set brightness"))
        elif ok:
            self._set_status(_("Contrast → {value}%").format(value=value))
        else:
            self._set_status(_("✘ Failed to set contrast"))
        return GLib.SOURCE_REMOVE

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_monitor_selected(self, index: int) -> None:
        self._update_controls(index)

    def _on_mode_changed(self, dropdown, _pspec, mon_index: int) -> None:
        if mon_index >= len(self._monitors):
            return
        mon = self._monitors[mon_index]
        selected = dropdown.get_selected()
        if selected < len(mon.modes):
            mode = mon.modes[selected]
            old_size = (mon.scaled_width, mon.scaled_height)
            mon.width = mode.width
            mon.height = mode.height
            mon.refresh_rate = mode.refresh
            self._reflow_after_resize(mon, old_size)

    def _on_scale_changed(self, spin, mon_index: int) -> None:
        if mon_index >= len(self._monitors):
            return
        mon = self._monitors[mon_index]
        old_size = (mon.scaled_width, mon.scaled_height)
        mon.scale = spin.get_value()
        self._reflow_after_resize(mon, old_size)

    def _on_transform_changed(self, dropdown, _pspec, mon_index: int) -> None:
        if mon_index >= len(self._monitors):
            return
        mon = self._monitors[mon_index]
        old_size = (mon.scaled_width, mon.scaled_height)
        mon.transform = dropdown.get_selected()
        self._reflow_after_resize(mon, old_size)

    def _on_drag_swap(self, idx_a: int, idx_b: int) -> None:
        """Handle drag-and-drop swap from the canvas."""
        if self._swap_and_select(idx_a, idx_b, selected_idx=idx_a):
            self._set_status(_("Swapped — click Apply to confirm"))

    def _on_identify(self, *_args) -> None:
        show_identify(self._app, self._monitors)

    def _on_swap_left(self, *_args) -> None:
        idx = self._canvas.get_selected()
        sorted_mons = sorted(enumerate(self._monitors), key=lambda t: t[1].x)
        pos = next((i for i, (orig_i, _mon) in enumerate(sorted_mons) if orig_i == idx), -1)
        if pos > 0:
            other_idx = sorted_mons[pos - 1][0]
            if self._swap_and_select(idx, other_idx, selected_idx=idx):
                self._set_status(_("Swapped — click Apply to confirm"))

    def _on_swap_right(self, *_args) -> None:
        idx = self._canvas.get_selected()
        sorted_mons = sorted(enumerate(self._monitors), key=lambda t: t[1].x)
        pos = next((i for i, (orig_i, _mon) in enumerate(sorted_mons) if orig_i == idx), -1)
        if pos < len(sorted_mons) - 1:
            other_idx = sorted_mons[pos + 1][0]
            if self._swap_and_select(idx, other_idx, selected_idx=idx):
                self._set_status(_("Swapped — click Apply to confirm"))

    def _on_apply(self, *_args) -> None:
        if self._apply_now():
            self._set_status(_("✔ Configuration applied!"))

    def _apply_now(self) -> bool:
        """Apply the current layout; report errors in the status bar."""
        try:
            self._backend.apply_all(self._monitors)
        except (MonitorBackendUnavailableError, MonitorApplyError) as exc:
            self._set_status(_("✘ Error applying: {error}").format(error=exc))
            return False
        except MonitorBackendError:
            logger.exception("Monitor backend error while applying config")
            self._set_status(_("✘ Error applying monitor configuration"))
            return False
        except Exception:
            logger.exception("Unexpected error while applying monitor config")
            self._set_status(_("✘ Unexpected error applying monitor config"))
            return False
        # Refresh after a short delay to get the actual state
        GLib.timeout_add(500, self._reload_keeping_status)
        return True

    def _reload_keeping_status(self) -> bool:
        """Reload monitors without replacing the last action's status."""
        status = self._status_label.get_text()
        # Keep the action's message unless the reload itself reported an error.
        if self._load_monitors():
            self._set_status(status)
        return GLib.SOURCE_REMOVE

    def _on_make_permanent(self, *_args) -> None:
        """Apply, then save the layout to Hyprland's Lua config."""
        if not self._backend.uses_hyprland_lua():
            self._set_status(
                _("✘ Make permanent needs Hyprland with a hyprland.lua config")
            )
            return
        if not self._apply_now():
            return
        try:
            result = make_permanent(self._monitors)
        except OSError as exc:
            logger.exception("Could not save monitor layout to Hyprland config")
            self._set_status(
                _("✘ Could not save to Hyprland config: {error}").format(error=exc)
            )
            return
        if result.include_added and result.backup is not None:
            msg = _("✔ Saved to {file} — hyprland.lua updated (backup: {backup})").format(
                file=result.monitors_file.name, backup=result.backup.name
            )
        else:
            msg = _("✔ Saved to {file}").format(file=result.monitors_file.name)
        self._set_status(msg)

    def _on_arrange(self, *_args) -> None:
        dialog = ArrangeDialog(
            self.get_root(), [m.name for m in self._monitors], self._profiles, self._set_status
        )
        dialog.present()

    def _on_save_profile(self, *_args) -> None:
        dialog = _PromptDialog(self.get_root(), _("Save Profile"), _("Profile name:"))
        dialog.connect("response", self._on_save_profile_response)
        dialog.present()

    def _on_save_profile_response(self, dialog, response_id) -> None:
        if response_id == "ok":
            name = dialog.get_text()
            if name:
                self._profiles.save(name, self._monitors)
                refresh_autoprofiles(self._profiles)
                self._update_profiles_dropdown()
                self._set_status(_("Profile “{name}” saved").format(name=name))
        dialog.close()

    def _on_load_profile(self, *_args) -> None:
        selected = self._profile_dropdown.get_selected()
        model = self._profile_dropdown.get_model()
        if model and selected < model.get_n_items():
            name = model.get_string(selected)
            if name and self._has_profiles:
                loaded = self._profiles.load(name, self._monitors)
                if loaded:
                    self._monitors = loaded
                    self._canvas.set_monitors(self._monitors)
                    self._update_controls(0)
                    self._set_status(
                        _("Profile “{name}” loaded — click Apply to confirm").format(name=name)
                    )
                else:
                    self._set_status(_("Could not load profile “{name}”").format(name=name))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _reflow_after_resize(
        self, mon: Monitor, old_size: tuple[int, int]
    ) -> None:
        """Shift neighbours after ``mon`` changed size, then redraw."""
        self._backend.reflow_after_resize(self._monitors, mon, *old_size)
        self._canvas.queue_draw()

    def _swap_and_select(
        self, idx_a: int, idx_b: int, selected_idx: int
    ) -> bool:
        """Swap two monitors and preserve selection by monitor identity."""
        if (
            idx_a < 0
            or idx_b < 0
            or selected_idx < 0
            or idx_a >= len(self._monitors)
            or idx_b >= len(self._monitors)
            or selected_idx >= len(self._monitors)
        ):
            return False

        selected_mon = self._monitors[selected_idx]

        self._monitors = self._backend.swap_positions(
            self._monitors, idx_a, idx_b
        )
        self._canvas.set_monitors(self._monitors)

        try:
            new_idx = self._monitors.index(selected_mon)
        except ValueError:
            new_idx = 0

        self._canvas.set_selected(new_idx)
        self._update_controls(new_idx)
        return True

    def _set_status(self, text: str) -> None:
        self._status_label.set_text(text)


# ------------------------------------------------------------------
# Helper widgets
# ------------------------------------------------------------------


def _label(text: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.add_css_class("info-label")
    lbl.set_halign(Gtk.Align.END)
    return lbl


def _value(text: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.add_css_class("info-value")
    lbl.set_halign(Gtk.Align.START)
    return lbl


class _PromptDialog(Gtk.Window):
    """Simple text input dialog."""

    def __init__(self, parent: Gtk.Window, title: str, label: str) -> None:
        super().__init__(
            title=title,
            transient_for=parent,
            modal=True,
            default_width=300,
            default_height=120,
        )

        self._response_callback = None
        self._response_id = "cancel"

        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=12,
            margin_start=16, margin_end=16, margin_top=16, margin_bottom=16,
        )
        self.set_child(box)

        lbl = Gtk.Label(label=label)
        lbl.set_halign(Gtk.Align.START)
        box.append(lbl)

        self._entry = Gtk.Entry()
        self._entry.set_placeholder_text(_("e.g. docked, gaming, default"))
        self._entry.connect("activate", self._on_ok)
        box.append(self._entry)

        btn_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END
        )
        box.append(btn_box)

        cancel_btn = Gtk.Button(label=_("Cancel"))
        cancel_btn.connect("clicked", self._on_cancel)
        btn_box.append(cancel_btn)

        ok_btn = Gtk.Button(label=_("Save"))
        ok_btn.add_css_class("apply-button")
        ok_btn.connect("clicked", self._on_ok)
        btn_box.append(ok_btn)

    def connect(self, signal: str, callback):
        if signal == "response":
            self._response_callback = callback
        return self

    def _on_ok(self, *_args):
        self._response_id = "ok"
        if self._response_callback:
            self._response_callback(self, "ok")

    def _on_cancel(self, *_args):
        self._response_id = "cancel"
        if self._response_callback:
            self._response_callback(self, "cancel")

    def get_text(self) -> str:
        return self._entry.get_text().strip()
