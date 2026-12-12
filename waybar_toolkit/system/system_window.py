"""System page — pending reboot, disks, updates and services."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from collections.abc import Callable
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.system.backend import (  # noqa: E402
    Partition,
    ServiceState,
    UpdatesResult,
    add_fstab_command,
    check_updates,
    default_mountpoint,
    fstab_entry_for,
    fstab_line,
    human_size,
    kernel_status,
    list_partitions,
    list_services,
    mount_command,
    read_fstab,
    service_command,
    unmount_command,
    validate_mountpoint,
)
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402
from waybar_toolkit.utils.privileged import (  # noqa: E402
    RunResult,
    describe,
    run_privileged,
    run_user,
)

logger = logging.getLogger(__name__)

CSS = """
.sys-section {
    font-weight: bold;
    font-size: 14px;
    padding-top: 10px;
}
.sys-card {
    border-radius: 10px;
    padding: 10px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.sys-warning {
    border-radius: 10px;
    padding: 10px 12px;
    background-color: alpha(@warning_color, 0.15);
    border: 1px solid alpha(@warning_color, 0.5);
}
.sys-ok { color: @success_color; font-weight: bold; }
.sys-bad { color: @warning_color; font-weight: bold; }
.sys-title { font-weight: bold; font-size: 13px; }
.sys-dim { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
.sys-badge {
    font-size: 10px;
    padding: 1px 6px;
    border-radius: 6px;
    background-color: alpha(@window_fg_color, 0.1);
}
.sys-mono { font-family: monospace; font-size: 11px; }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

# Status messages after a service action (formatted with service=…)
_SERVICE_DONE = {
    "start": N_("{service} started"),
    "stop": N_("{service} stopped"),
    "enable": N_("{service} will start at boot"),
    "disable": N_("{service} will no longer start at boot"),
}

_TERMINALS = ("kitty", "foot", "alacritty", "wezterm", "konsole", "gnome-terminal")


def _label(
    text: str, *classes: str, wrap: bool = False, xalign: float = 0, hexpand: bool = False
) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=xalign, hexpand=hexpand)
    for c in classes:
        lbl.add_css_class(c)
    if wrap:
        lbl.set_wrap(True)
    return lbl


class _ConfirmDialog(Gtk.Window):
    """Modal dialog that shows exactly what will run before running it."""

    def __init__(
        self,
        parent: Gtk.Window | None,
        title: str,
        message: str,
        details: str,
        ok_label: str,
        on_ok: Callable[[], Any],
        entry_text: str | None = None,
        on_entry_changed: Callable[[str], tuple[str, str | None]] | None = None,
    ) -> None:
        super().__init__(title=title, transient_for=parent, modal=True, default_width=560)
        self._on_ok = on_ok
        self._on_entry_changed = on_entry_changed

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{side}")(16)
        self.set_child(box)

        box.append(_label(message, wrap=True))

        self.entry: Gtk.Entry | None = None
        if entry_text is not None:
            self.entry = Gtk.Entry(text=entry_text)
            self.entry.connect("changed", self._entry_changed)
            box.append(self.entry)
            self._error = _label("", "sys-bad", wrap=True)
            box.append(self._error)

        box.append(_label(_("Commands that will run as root:"), "sys-dim"))
        self._details = _label(details, "sys-mono", wrap=True)
        self._details.set_selectable(True)
        frame = Gtk.Frame()
        frame.set_child(self._details)
        self._details.set_margin_start(8)
        self._details.set_margin_end(8)
        self._details.set_margin_top(6)
        self._details.set_margin_bottom(6)
        box.append(frame)

        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label=_("Cancel"))
        cancel.connect("clicked", lambda *_args: self.close())
        self._ok = Gtk.Button(label=ok_label)
        self._ok.add_css_class("suggested-action")
        self._ok.connect("clicked", self._clicked)
        buttons.append(cancel)
        buttons.append(self._ok)
        box.append(buttons)

        if self.entry is not None:
            self._entry_changed(self.entry)

    def _entry_changed(self, entry: Gtk.Entry) -> None:
        if self._on_entry_changed is None:
            return
        details, error = self._on_entry_changed(entry.get_text())
        self._details.set_text(details)
        self._error.set_text(error or "")
        self._error.set_visible(bool(error))
        self._ok.set_sensitive(error is None)

    def _clicked(self, _btn) -> None:
        self.close()
        self._on_ok()


class SystemPage(Page):
    """Pending reboot, disks with mount at boot, updates and services."""

    TITLE = N_("System")
    DEFAULT_SIZE = (820, 680)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "bottom"):
            getattr(self._body, f"set_margin_{side}")(14)
        self._body.set_margin_top(6)
        scroll.set_child(self._body)
        self.append(scroll)

        self.append(Gtk.Separator())
        self._status = _label("", "status-bar")
        self._status.set_margin_start(12)
        self._status.set_margin_top(6)
        self._status.set_margin_bottom(6)
        self.append(self._status)

        # Section containers, filled by the refresh methods
        self._kernel_box = self._section(_("Kernel"))
        self._disks_box = self._section(_("Disks"), self._refresh_disks)
        self._updates_box = self._section(_("Updates"), None)
        self._services_box = self._section(_("Services"), self._refresh_services)

        self._updates: UpdatesResult | None = None
        self._refresh_kernel()
        self._refresh_disks()
        self._render_updates(None)
        self._refresh_services()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _section(self, title: str, refresh: Callable[[], Any] | None = None) -> Gtk.Box:
        header = Gtk.Box(spacing=8)
        header.append(_label(title, "sys-section"))
        if refresh is not None:
            btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
            btn.add_css_class("flat")
            btn.set_valign(Gtk.Align.END)
            btn.set_tooltip_text(_("Reload {section}").format(section=title.lower()))
            btn.connect("clicked", lambda *_args: refresh())
            header.append(btn)
        self._body.append(header)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._body.append(box)
        return box

    @staticmethod
    def _clear(box: Gtk.Box) -> None:
        while (child := box.get_first_child()) is not None:
            box.remove(child)

    def _run(self, work: Callable[[], RunResult], done_msg: str, then: Callable[[], Any]) -> None:
        self._status.set_text(_("Working…"))

        def _done(result: RunResult) -> None:
            if result.ok:
                self._status.set_text(f"✔ {done_msg}")
            else:
                self._status.set_text(
                    f"✘ {result.message.splitlines()[-1] if result.message else _('Failed')}"
                )
                logger.warning("%s", result.message)
            then()

        run_in_background(work, _done, GLib.idle_add)

    # ------------------------------------------------------------------
    # Kernel / pending reboot
    # ------------------------------------------------------------------

    def _refresh_kernel(self) -> None:
        self._clear(self._kernel_box)
        st = kernel_status()
        card = Gtk.Box(spacing=12)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        if st.reboot_required:
            card.add_css_class("sys-warning")
            text.append(_label("⚠ " + _("Reboot pending"), "sys-bad"))
            text.append(_label(
                _(
                    "The running kernel ({version}) was updated and its modules were "
                    "removed. Until you reboot, loading new modules fails (e.g. mounting "
                    "NTFS disks, Docker networking, USB devices)."
                ).format(version=st.running),
                "sys-dim", wrap=True,
            ))
            reboot = Gtk.Button(label=_("Reboot…"), valign=Gtk.Align.CENTER)
            reboot.add_css_class("destructive-action")
            reboot.connect("clicked", self._on_reboot)
            card.append(text)
            card.append(reboot)
        else:
            card.add_css_class("sys-card")
            text.append(_label("✔ " + _("No reboot needed"), "sys-ok"))
            other = [k for k in st.installed if k != st.running]
            if other:
                running = _("Running kernel {version} · also installed: {others}").format(
                    version=st.running, others=", ".join(other)
                )
            else:
                running = _("Running kernel {version}").format(version=st.running)
            text.append(_label(running, "sys-dim", wrap=True))
            card.append(text)
        self._kernel_box.append(card)

    def _on_reboot(self, _btn) -> None:
        dialog = Gtk.AlertDialog(
            message=_("Reboot now?"),
            detail=_("Save your work first. Open applications will be closed."),
            buttons=[_("Cancel"), _("Reboot")],
            cancel_button=0,
            default_button=0,
        )

        def _chosen(dlg, res) -> None:
            try:
                if dlg.choose_finish(res) == 1:
                    subprocess.Popen(["systemctl", "reboot"])
            except GLib.Error:
                pass

        dialog.choose(self.get_root(), None, _chosen)

    # ------------------------------------------------------------------
    # Disks
    # ------------------------------------------------------------------

    def _refresh_disks(self) -> None:
        self._clear(self._disks_box)
        try:
            parts = list_partitions()
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            self._disks_box.append(_label(_("Could not list disks: {error}").format(error=exc), "sys-bad", wrap=True))
            return
        entries = read_fstab()
        for part in parts:
            self._disks_box.append(self._disk_row(part, fstab_entry_for(part, entries) is not None))

    def _disk_row(self, part: Partition, in_fstab: bool) -> Gtk.Widget:
        row = Gtk.Box(spacing=12)
        row.add_css_class("sys-card")

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        title = Gtk.Box(spacing=6)
        title.append(_label(part.display_name, "sys-title"))
        badges = [part.fstype, human_size(part.size)]
        if part.is_system:
            badges.append(_("system"))
        if part.removable:
            badges.append(_("removable"))
        if in_fstab:
            badges.append(_("mounts at boot"))
        for b in badges:
            title.append(_label(b, "sys-badge"))
        info.append(title)

        where = ", ".join(part.mountpoints) if part.mounted else _("Not mounted")
        info.append(_label(f"{part.path} · {where}", "sys-dim", wrap=True))
        frac = part.usage_fraction
        if frac is not None:
            bar = Gtk.LevelBar(min_value=0, max_value=1, value=frac)
            bar.set_size_request(-1, 6)
            info.append(bar)
            info.append(_label(
                _("{used} used · {free} free").format(
                    used=human_size(part.used), free=human_size(part.avail)
                ),
                "sys-dim",
            ))
        row.append(info)

        actions = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        if not part.mounted:
            btn = Gtk.Button(label=_("Mount"))
            btn.connect("clicked", lambda *_args: self._run(
                lambda: run_user(mount_command(part)),
                _("Mounted {name}").format(name=part.display_name),
                self._refresh_disks,
            ))
            actions.append(btn)
        elif part.can_unmount:
            btn = Gtk.Button(label=_("Unmount"))
            btn.connect("clicked", lambda *_args: self._run(
                lambda: run_user(unmount_command(part)),
                _("Unmounted {name}").format(name=part.display_name),
                self._refresh_disks,
            ))
            actions.append(btn)
        if part.can_auto_mount and not in_fstab:
            btn = Gtk.Button(label=_("Mount at boot…"))
            btn.set_tooltip_text(
                _("Add it to /etc/fstab (with nofail, so boot never waits for it)")
            )
            btn.connect("clicked", lambda *_args: self._on_auto_mount(part))
            actions.append(btn)
        row.append(actions)
        return row

    def _on_auto_mount(self, part: Partition) -> None:
        entries = read_fstab()
        uid, gid = os.getuid(), os.getgid()
        current: dict[str, str] = {}

        def _preview(mountpoint: str) -> tuple[str, str | None]:
            error = validate_mountpoint(mountpoint, entries)
            line = fstab_line(part, mountpoint, uid, gid)
            current["mp"], current["line"] = mountpoint, line
            return describe(add_fstab_command(line, mountpoint)), error

        def _apply() -> None:
            cmd = add_fstab_command(current["line"], current["mp"])
            self._run(
                lambda: run_privileged(cmd),
                _("{name} will mount at {path} on every boot").format(
                    name=part.display_name, path=current["mp"]
                ),
                self._refresh_disks,
            )

        _ConfirmDialog(
            self.get_root(),
            _("Mount at boot"),
            _(
                "Mount {name} ({fstype}, {size}) automatically at startup. A backup of "
                "/etc/fstab is made first, and the entry uses nofail so the system still "
                "boots if the disk is missing.\n\nMount point:"
            ).format(name=part.display_name, fstype=part.fstype, size=human_size(part.size)),
            "",
            _("Add to fstab"),
            _apply,
            entry_text=default_mountpoint(part),
            on_entry_changed=_preview,
        ).present()

    # ------------------------------------------------------------------
    # Updates
    # ------------------------------------------------------------------

    def _render_updates(self, result: UpdatesResult | None, checking: bool = False) -> None:
        self._clear(self._updates_box)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("sys-card")
        top = Gtk.Box(spacing=8)

        if checking:
            spinner = Gtk.Spinner(spinning=True)
            top.append(spinner)
            top.append(_label(_("Checking for updates…"), hexpand=True))
        elif result is None:
            top.append(_label(_("Not checked yet."), "sys-dim", hexpand=True))
        else:
            if result.total:
                parts = []
                if result.available:
                    parts.append(_("{count} from the repositories").format(count=len(result.repo)))
                if result.aur:
                    parts.append(_("{count} from the AUR").format(count=len(result.aur)))
                summary = ", ".join(parts)
                text = _("{total} updates: {summary}").format(total=result.total, summary=summary)
                top.append(_label(f"⬆ {text}", "sys-bad", hexpand=True))
            elif result.available:
                top.append(_label("✔ " + _("System is up to date"), "sys-ok", hexpand=True))
            else:
                top.append(_label(_("Repository updates unknown"), "sys-dim", hexpand=True))

        check = Gtk.Button(label=_("Check"))
        check.set_sensitive(not checking)
        check.connect("clicked", lambda *_args: self._check_updates())
        top.append(check)
        if result is not None and result.total:
            upd = Gtk.Button(label=_("Update in terminal"))
            upd.connect("clicked", self._on_update_terminal)
            top.append(upd)
        card.append(top)

        if result is not None:
            if not result.available:
                card.append(_label(
                    _(
                        "Install pacman-contrib (it provides checkupdates) to see "
                        "pending updates from the official repositories."
                    ),
                    "sys-dim", wrap=True,
                ))
            if result.error:
                card.append(_label(result.error, "sys-bad", wrap=True))
            pkgs = [*result.repo, *result.aur]
            if pkgs:
                exp = Gtk.Expander(label=_("Show packages"))
                lines = [f"{u.name}  {u.old} → {u.new}{'  (AUR)' if u.aur else ''}" for u in pkgs]
                lbl = _label("\n".join(lines), "sys-mono")
                lbl.set_selectable(True)
                exp.set_child(lbl)
                card.append(exp)
        self._updates_box.append(card)

    def _check_updates(self) -> None:
        self._render_updates(None, checking=True)

        def _done(result: UpdatesResult) -> None:
            self._updates = result
            self._render_updates(result)

        run_in_background(check_updates, _done, GLib.idle_add)

    def _on_update_terminal(self, _btn) -> None:
        term = os.environ.get("TERMINAL") or next(
            (t for t in _TERMINALS if shutil.which(t)), None
        )
        if term is None:
            self._status.set_text("✘ " + _("No terminal emulator found"))
            return
        cmd = "paru" if shutil.which("paru") else "yay" if shutil.which("yay") else "sudo pacman -Syu"
        script = f'{cmd}; echo; read -rp "Press Enter to close… " _'
        try:
            subprocess.Popen([term, "-e", "sh", "-c", script])
        except OSError as exc:
            self._status.set_text(f"✘ {exc}")

    # ------------------------------------------------------------------
    # Services
    # ------------------------------------------------------------------

    def _refresh_services(self) -> None:
        self._clear(self._services_box)
        try:
            states = list_services()
        except (OSError, subprocess.SubprocessError) as exc:
            self._services_box.append(_label(_("Could not read services: {error}").format(error=exc), "sys-bad"))
            return
        if not states:
            self._services_box.append(_label(_("No known heavy services installed."), "sys-dim"))
            return
        for st in states:
            self._services_box.append(self._service_row(st))

    def _service_row(self, st: ServiceState) -> Gtk.Widget:
        row = Gtk.Box(spacing=12)
        row.add_css_class("sys-card")
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        info.append(_label(_(st.service.title), "sys-title"))
        state = _("running") if st.running else st.active  # systemd state as-is
        boot = _("starts at boot") if st.enabled_at_boot else _("manual start")
        info.append(_label(f"{st.service.unit} · {state} · {boot}", "sys-dim"))
        row.append(info)

        boot_check = Gtk.CheckButton(label=_("At boot"), active=st.enabled_at_boot)
        boot_check.set_valign(Gtk.Align.CENTER)
        boot_check.set_sensitive(st.enabled not in ("static", "masked", "indirect", "alias"))
        boot_check.connect("toggled", lambda b: self._service_action(
            st, "enable" if b.get_active() else "disable"
        ))
        row.append(boot_check)

        switch = Gtk.Switch(active=st.running, valign=Gtk.Align.CENTER)
        switch.set_tooltip_text(_("Start / stop now"))
        switch.connect("state-set", lambda _s, on: (
            self._service_action(st, "start" if on else "stop"), False
        )[1])
        row.append(switch)
        return row

    def _service_action(self, st: ServiceState, action: str) -> None:
        argv = service_command(st, action)
        self._run(
            lambda: run_user(argv, timeout=120),
            _(_SERVICE_DONE[action]).format(service=_(st.service.title)),
            self._refresh_services,
        )
