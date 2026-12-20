"""Process Manager page — view, search, and manage running processes.

The list keeps its row widgets: each refresh updates the rows in place
when the visible structure is unchanged (same processes in the same
order), and otherwise replaces the model content in one ``splice``.
"""

from __future__ import annotations

import logging
import os

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, GObject, Gio, Gtk, Pango  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.processes import apps  # noqa: E402
from waybar_toolkit.processes.backend import (  # noqa: E402
    SIGNALS,
    ProcessBackend,
    ProcessBackendError,
    ProcessInfo,
    ProcessSnapshotError,
    SystemStatsError,
)
from waybar_toolkit.processes.charts import CpuChart, MemChart  # noqa: E402
from waybar_toolkit.resources.backend import format_rate  # noqa: E402
from waybar_toolkit.processes.tree import (  # noqa: E402
    build_process_tree,
    flatten_tree,
    group_by_user,
)
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------

CSS = """
.process-window {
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
    padding: 6px 10px;
    border-radius: 6px;
    font-size: 12px;
}
.toolbar-button {
    background-color: @card_bg_color;
    color: @window_fg_color;
}
.toolbar-button:hover {
    background-color: lighter(@card_bg_color);
}
.danger-button {
    background-color: @destructive_bg_color;
    color: @destructive_fg_color;
}
.danger-button:hover {
    background-color: mix(@destructive_bg_color, @window_fg_color, 0.15);
}
.status-bar {
    background-color: @headerbar_bg_color;
    padding: 4px 12px;
    font-size: 11px;
    color: alpha(@window_fg_color, 0.55);
}
.chart-box {
    margin: 8px 12px 4px 12px;
}
.search-entry {
    min-width: 120px;
    font-size: 12px;
}
.process-row {
    padding: 4px 8px;
    font-size: 12px;
}
.process-row:hover {
    background-color: alpha(@accent_bg_color, 0.1);
}
.process-row-selected {
    background-color: alpha(@accent_bg_color, 0.2);
}
.col-header {
    font-size: 11px;
    font-weight: bold;
    color: alpha(@window_fg_color, 0.7);
    padding: 4px 8px;
}
.col-header:hover {
    color: @window_fg_color;
}
.details-box {
    background-color: @card_bg_color;
    border-radius: 8px;
    padding: 10px 12px;
    margin: 4px 12px 8px 12px;
}
.details-title {
    font-size: 12px;
    font-weight: bold;
    color: @window_fg_color;
}
.details-value {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.7);
    font-family: monospace;
}
.tree-indent {
    color: alpha(@window_fg_color, 0.3);
    font-family: monospace;
    font-size: 12px;
}
.group-header {
    font-size: 12px;
    font-weight: bold;
    padding: 6px 8px;
    background-color: alpha(@accent_bg_color, 0.08);
    border-radius: 4px;
}
.cpu-high {
    color: @error_color;
}
.cpu-medium {
    color: @warning_color;
}
.app-title { font-size: 12px; font-weight: bold; }
.app-sub { font-size: 11px; color: alpha(@window_fg_color, 0.55); }
.row-action { padding: 0 6px; min-height: 22px; font-size: 11px; }
.tune-check { font-size: 11px; }
"""

# View modes (also the dropdown labels, translated when shown)
VIEW_APPS = N_("Apps")
VIEW_FLAT = N_("Flat")
VIEW_TREE = N_("Tree")
VIEW_USER = N_("By User")
VIEWS = (VIEW_APPS, VIEW_FLAT, VIEW_TREE, VIEW_USER)

# Sort columns
SORT_PID = "PID"
SORT_NAME = N_("Name")
SORT_USER = N_("User")
SORT_CPU = "CPU%"
SORT_MEM = "MEM%"
SORT_STATE = N_("State")
SORT_DISK = N_("Disk")

COLUMNS = (
    (SORT_PID, 70), (SORT_NAME, 180), (SORT_USER, 90), (SORT_CPU, 70), (SORT_MEM, 70), (SORT_DISK, 80), (SORT_STATE, 60),
)

# Refresh interval (ms)
REFRESH_MS = 2000


class ProcessListItem(GObject.Object):
    """One row of the list: a process, or a user / app group header."""

    def __init__(
        self,
        kind: str,
        process: ProcessInfo | None = None,
        group=None,
        depth: int = 0,
        has_children: bool = False,
        expanded: bool = True,
    ) -> None:
        super().__init__()
        self.kind = kind  # "process" | "group" (user) | "app"
        self.process = process
        self.group = group
        self.depth = depth
        self.has_children = has_children
        self.expanded = expanded
        self.row: _Row | None = None  # widget currently showing this item

    @property
    def key(self) -> tuple:
        if self.kind == "process" and self.process is not None:
            ident = self.process.pid
        elif self.kind == "app":
            ident = self.group.pid
        else:
            ident = self.group.user
        return (self.kind, ident, self.depth, self.has_children, self.expanded)

    @property
    def pid(self) -> int:
        if self.kind == "process" and self.process is not None:
            return self.process.pid
        if self.kind == "app":
            return self.group.pid
        return -1


# ---------------------------------------------------------------------------
# Row widget (created once per visible slot, then re-bound)
# ---------------------------------------------------------------------------


def _label(width: int = -1, xalign: float = 0.0, css: str = "info-value", expand: bool = False) -> Gtk.Label:
    label = Gtk.Label(xalign=xalign)
    label.set_size_request(width, -1)
    label.set_hexpand(expand)
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.add_css_class(css)
    return label


class _Row(Gtk.Stack):
    """A process row and a group-header row; bind shows one of them."""

    def __init__(self, page: ProcessPage) -> None:
        super().__init__(vhomogeneous=False, hhomogeneous=False, interpolate_size=False)
        self._page = page
        self.item: ProcessListItem | None = None

        # --- process row ---
        proc = Gtk.Box()
        proc.add_css_class("process-row")
        self.pid = _label(70)
        proc.append(self.pid)
        name_box = Gtk.Box(spacing=2, hexpand=True)
        name_box.set_size_request(180, -1)
        self.indent = Gtk.Label()
        self.indent.add_css_class("tree-indent")
        name_box.append(self.indent)
        self.toggle = Gtk.Button(has_frame=False)
        self.toggle.add_css_class("info-value")
        self.toggle.connect("clicked", self._on_toggle)
        name_box.append(self.toggle)
        self.name = _label(expand=True)
        name_box.append(self.name)
        proc.append(name_box)
        self.user = _label(90, css="info-label")
        proc.append(self.user)
        self.cpu = _label(70, 1.0)
        proc.append(self.cpu)
        self.mem = _label(70, 1.0)
        proc.append(self.mem)
        self.disk = _label(80, 1.0)
        proc.append(self.disk)
        self.state = _label(60, 0.5, "info-label")
        proc.append(self.state)
        self.add_named(proc, "process")

        # --- group header (user or app) ---
        head = Gtk.Box(spacing=8)
        head.add_css_class("group-header")
        self.head_toggle = Gtk.Button(has_frame=False)
        self.head_toggle.add_css_class("section-title")
        self.head_toggle.connect("clicked", self._on_toggle)
        head.append(self.head_toggle)
        self.icon = Gtk.Image(pixel_size=20)
        head.append(self.icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.head_title = _label(css="app-title")
        self.head_sub = _label(css="app-sub")
        text.append(self.head_title)
        text.append(self.head_sub)
        head.append(text)
        self.head_stats = Gtk.Label()
        self.head_stats.add_css_class("info-label")
        head.append(self.head_stats)
        self.focus_btn = Gtk.Button(label=_("Show"))
        self.focus_btn.set_tooltip_text(_("Switch to this app's window"))
        self.focus_btn.add_css_class("row-action")
        self.focus_btn.connect("clicked", lambda *_a: self._page.focus_app(self.item))
        head.append(self.focus_btn)
        self.close_btn = Gtk.Button(label=_("Close"))
        self.close_btn.set_tooltip_text(
            _("Ask the app to close its windows (it may ask to save). To force it, send SIGKILL"))
        self.close_btn.add_css_class("row-action")
        self.close_btn.connect("clicked", lambda *_a: self._page.close_app(self.item))
        head.append(self.close_btn)
        self.add_named(head, "group")

    def _on_toggle(self, *_args) -> None:
        if self.item is not None:
            self._page.toggle_item(self.item)

    def update(self) -> None:
        item = self.item
        if item is None:
            return
        if item.kind == "process" and item.process is not None:
            self._update_process(item)
            self.set_visible_child_name("process")
        else:
            self._update_group(item)
            self.set_visible_child_name("group")

    def _update_process(self, item: ProcessListItem) -> None:
        p = item.process
        tree = self._page.view_mode == VIEW_TREE
        self.pid.set_text(str(p.pid))
        if item.depth > 0:
            mark = ("▾ " if item.expanded else "▸ ") if tree and item.has_children else ("  " if tree else "")
            self.indent.set_text("  " * item.depth + mark)
            self.indent.set_visible(True)
        else:
            self.indent.set_visible(False)
        clickable = tree and item.has_children and item.depth > 0
        self.toggle.set_visible(clickable)
        self.name.set_visible(not clickable)
        self.toggle.set_label(p.name)
        self.name.set_text(p.name)
        self.name.set_tooltip_text(p.cmdline or None)
        self.user.set_text(p.user)
        self.cpu.set_text(f"{p.cpu_percent:.1f}%")
        for css, on in (("cpu-high", p.cpu_percent >= 50), ("cpu-medium", 10 <= p.cpu_percent < 50)):
            (self.cpu.add_css_class if on else self.cpu.remove_css_class)(css)
        self.mem.set_text(f"{p.mem_percent:.1f}%")
        self.disk.set_text(format_rate(p.io_bps) if p.io_bps else "")
        self.state.set_text(p.state)

    def _update_group(self, item: ProcessListItem) -> None:
        g = item.group
        arrow = "▾" if item.expanded else "▸"
        stats = _("{count} proc | CPU {cpu}% | MEM {mem}%").format(
            count=len(g.processes), cpu=f"{g.total_cpu:.1f}", mem=f"{g.total_mem:.1f}")
        self.head_stats.set_text(stats)
        is_app = item.kind == "app"
        has_windows = is_app and bool(g.windows)
        self.icon.set_visible(is_app)
        self.head_sub.set_visible(is_app)
        self.focus_btn.set_visible(has_windows)
        self.close_btn.set_visible(has_windows)
        if is_app and not has_windows:  # the "other processes" group
            self.head_toggle.set_label(arrow)
            self.icon.set_from_icon_name("system-run-symbolic")
            self.head_title.set_text(_("Other processes"))
            self.head_title.set_visible(True)
            self.head_sub.set_text(_("Services and background programs without a window"))
            self.head_sub.set_tooltip_text(None)
        elif is_app:
            name, gicon = self._page.app_identity(g.app_class)
            self.head_toggle.set_label(arrow)
            if gicon is not None:
                self.icon.set_from_gicon(gicon)
            else:
                self.icon.set_from_icon_name("application-x-executable")
            self.head_title.set_text(name)
            self.head_title.set_visible(True)
            first = g.windows[0].title if g.windows else ""
            more = len(g.windows) - 1
            sub = first + (" " + _("(+{n} more windows)").format(n=more) if more > 0 else "")
            ws = ", ".join(g.workspaces)
            self.head_sub.set_text(_("Workspace {ws}").format(ws=ws) + (f" · {sub}" if sub else ""))
            self.head_sub.set_tooltip_text("\n".join(w.title for w in g.windows) or None)
        else:
            self.head_toggle.set_label(f"{arrow} {g.user}")
            self.head_title.set_visible(False)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------


class ProcessPage(Page):
    """The Process Manager page."""

    TITLE = N_("Process Manager")
    DEFAULT_SIZE = (820, 680)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self.add_css_class("process-window")

        self._backend = ProcessBackend()
        self._processes: list[ProcessInfo] = []
        self._clients: list[dict] = []
        self._selected_pid: int = -1
        self.view_mode: str = VIEW_APPS
        self._sort_col: str = SORT_CPU
        self._sort_asc: bool = False
        self._search_text: str = ""
        self._show_kernel = False
        self._paused = False
        self._collapsed: set[tuple] = set()  # ("pid"|"user", id)
        self._expanded_apps: set[int] = set()  # apps start folded
        self._is_rebuilding_list: bool = False
        self._refresh_id: int = 0
        self._identity_cache: dict[str, tuple[str, Gio.Icon | None]] = {}
        self._wmclass_index: dict[str, Gio.DesktopAppInfo] | None = None

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, vexpand=True)
        self.append(main_box)

        # --- Charts ---
        charts_box = Gtk.Box(spacing=8)
        charts_box.add_css_class("chart-box")
        main_box.append(charts_box)
        self._cpu_chart = CpuChart()
        self._mem_chart = MemChart()
        charts_box.append(self._cpu_chart)
        charts_box.append(self._mem_chart)

        # --- Toolbar ---
        toolbar = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
        main_box.append(toolbar)

        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text(_("Search processes…"))
        self._search_entry.add_css_class("search-entry")
        self._search_entry.set_hexpand(True)
        self._search_entry.connect("search-changed", self._on_search_changed)
        toolbar.append(self._search_entry)

        self._view_dropdown = Gtk.DropDown.new_from_strings([_(v) for v in VIEWS])
        self._view_dropdown.set_tooltip_text(_("How to group the list"))
        self._view_dropdown.connect("notify::selected", self._on_view_changed)
        toolbar.append(self._view_dropdown)

        self._kernel_check = Gtk.CheckButton(label=_("Kernel"))
        self._kernel_check.set_tooltip_text(_("Also list the kernel's own threads (kworker, ksoftirqd…)"))
        self._kernel_check.connect("toggled", self._on_kernel_toggled)
        toolbar.append(self._kernel_check)

        self._signal_dropdown = Gtk.DropDown.new_from_strings(list(SIGNALS.keys()))
        self._signal_dropdown.set_tooltip_text(_("Signal to send to the selected process"))
        toolbar.append(self._signal_dropdown)

        kill_btn = Gtk.Button(label=_("Send Signal"))
        kill_btn.add_css_class("action-button")
        kill_btn.add_css_class("danger-button")
        kill_btn.connect("clicked", self._on_send_signal)
        toolbar.append(kill_btn)

        self._pause_btn = Gtk.ToggleButton(label="⏸")
        self._pause_btn.add_css_class("action-button")
        self._pause_btn.add_css_class("toolbar-button")
        self._pause_btn.set_tooltip_text(_("Pause updates"))
        self._pause_btn.connect("toggled", self._on_pause_toggled)
        toolbar.append(self._pause_btn)

        refresh_btn = Gtk.Button(label="↻")
        refresh_btn.add_css_class("action-button")
        refresh_btn.add_css_class("toolbar-button")
        refresh_btn.set_tooltip_text(_("Refresh now"))
        refresh_btn.connect("clicked", lambda *_args: self._refresh())
        toolbar.append(refresh_btn)

        main_box.append(Gtk.Separator())

        # --- Column headers ---
        self._headers_box = Gtk.Box(margin_start=12, margin_end=12)
        main_box.append(self._headers_box)
        self._build_headers()

        # --- Process list ---
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main_box.append(scroll)

        self._list_store = Gio.ListStore.new(ProcessListItem)
        self._selection_model = Gtk.SingleSelection(model=self._list_store)
        self._selection_model.set_autoselect(False)
        self._selection_model.set_can_unselect(True)
        self._selection_model.connect("notify::selected-item", self._on_selected_item_changed)

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_setup_row)
        factory.connect("bind", self._on_bind_row)
        factory.connect("unbind", self._on_unbind_row)
        self._list_view = Gtk.ListView(model=self._selection_model, factory=factory, vexpand=True)
        scroll.set_child(self._list_view)

        main_box.append(Gtk.Separator())

        # --- Details panel (hidden until something is selected) ---
        self._details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, visible=False)
        self._details_box.add_css_class("details-box")
        main_box.append(self._details_box)

        # --- Status bar ---
        self._status_label = Gtk.Label(label=_("Loading…"), halign=Gtk.Align.START, hexpand=True)
        self._status_label.add_css_class("status-bar")
        main_box.append(self._status_label)
        self._message = ""  # last action result, shown before the stats

        self._refresh()
        self._refresh_id = GLib.timeout_add(REFRESH_MS, self._on_tick)
        # Stop the timer when the page leaves the screen
        self.connect("unrealize", self._on_close)

    # ------------------------------------------------------------------
    # Column headers
    # ------------------------------------------------------------------

    def _build_headers(self) -> None:
        child = self._headers_box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self._headers_box.remove(child)
            child = nxt
        for col_name, width in COLUMNS:
            arrow = (" ▲" if self._sort_asc else " ▼") if col_name == self._sort_col else ""
            btn = Gtk.Button(label=f"{_(col_name)}{arrow}")
            btn.add_css_class("col-header")
            btn.set_size_request(width, -1)
            btn.set_hexpand(col_name == SORT_NAME)
            if col_name == SORT_DISK:
                btn.set_tooltip_text(_("Disk reads + writes per second. Only shown for your own processes"))
            btn.connect("clicked", self._on_header_clicked, col_name)
            self._headers_box.append(btn)

    # ------------------------------------------------------------------
    # Refresh cycle
    # ------------------------------------------------------------------

    def _on_tick(self) -> bool:
        if not self._paused:
            self._refresh()
        return True

    def _refresh(self) -> None:
        try:
            self._processes = self._backend.get_processes()
            if self.view_mode == VIEW_APPS:
                self._clients = apps.read_clients()
            stats = self._backend.get_system_stats()
            self._cpu_chart.push(stats.cpu_percent_total, stats.cpu_percent_per_core)
            self._mem_chart.push(stats.mem_used_kb, stats.mem_cached_kb, stats.mem_total_kb)
            self._rebuild_list()
            uptime = self._backend.format_uptime(stats.uptime_seconds)
            load = ", ".join(f"{avg:.2f}" for avg in stats.load_avg)
            self._stats_text = _(
                "{count} processes | CPU {cpu}% | RAM {used}MB / {total}MB | Load: {load} | Up: {uptime}"
            ).format(
                count=stats.process_count,
                cpu=f"{stats.cpu_percent_total:.1f}",
                used=stats.mem_used_kb // 1024,
                total=stats.mem_total_kb // 1024,
                load=load,
                uptime=uptime,
            )
            self._show_status()
        except (ProcessSnapshotError, SystemStatsError) as exc:
            self._set_status(_("Error refreshing process data: {error}").format(error=exc))
        except ProcessBackendError:
            logger.exception("Process backend error while refreshing data")
            self._set_status(_("Error refreshing process data"))
        except Exception:
            logger.exception("Unexpected error while refreshing process data")
            self._set_status(_("Unexpected error refreshing process data"))

    # ------------------------------------------------------------------
    # List building
    # ------------------------------------------------------------------

    def _visible_processes(self) -> list[ProcessInfo]:
        if self._show_kernel:
            return self._processes
        return [p for p in self._processes if not apps.is_kernel_thread(p)]

    def _matches(self, p: ProcessInfo) -> bool:
        q = self._search_text.lower()
        return not q or q in p.name.lower() or q in p.cmdline.lower() or q in p.user.lower() or q in str(p.pid)

    def _items(self) -> list[ProcessListItem]:
        procs = self._visible_processes()
        if self.view_mode == VIEW_APPS:
            return self._app_items(procs)
        procs = [p for p in procs if self._matches(p)]
        items: list[ProcessListItem] = []
        if self.view_mode == VIEW_TREE:
            collapsed = {ident for kind, ident in self._collapsed if kind == "pid"}
            for r in flatten_tree(build_process_tree(procs), collapsed):
                items.append(ProcessListItem("process", r.process, depth=r.depth,
                                             has_children=r.has_children, expanded=r.expanded))
        elif self.view_mode == VIEW_USER:
            for g in group_by_user(procs):
                open_ = ("user", g.user) not in self._collapsed
                items.append(ProcessListItem("group", group=g, expanded=open_))
                if open_:
                    items += [ProcessListItem("process", p, depth=1) for p in self._sort_processes(g.processes)]
        else:
            items = [ProcessListItem("process", p) for p in self._sort_processes(procs)]
        return items

    def _app_items(self, procs: list[ProcessInfo]) -> list[ProcessListItem]:
        q = self._search_text.lower()
        groups = apps.group_by_app(procs, self._clients)
        key = {
            SORT_MEM: lambda g: g.total_mem,
            SORT_NAME: lambda g: self.app_identity(g.app_class)[0].lower(),
            SORT_PID: lambda g: g.pid,
            SORT_DISK: lambda g: sum(p.io_bps or 0.0 for p in g.processes),
        }.get(self._sort_col, lambda g: g.total_cpu)
        numeric = self._sort_col not in (SORT_NAME,)
        groups.sort(key=key, reverse=numeric != self._sort_asc if numeric else self._sort_asc)
        items: list[ProcessListItem] = []
        for g in groups:
            if q:
                text = " ".join([g.app_class, self.app_identity(g.app_class)[0], *(w.title for w in g.windows)])
                if q not in text.lower():
                    g.processes = [p for p in g.processes if self._matches(p)]
                    if not g.processes:
                        continue
            items += self._app_rows(g)
        owned = {p.pid for g in groups for p in g.processes}
        rest = [p for p in procs if p.pid not in owned and self._matches(p)]
        if rest:
            items += self._app_rows(apps.AppGroup(0, "", processes=self._sort_processes(rest)))
        return items

    def _app_rows(self, g: apps.AppGroup) -> list[ProcessListItem]:
        open_ = g.pid in self._expanded_apps
        rows = [ProcessListItem("app", group=g, expanded=open_)]
        if open_:
            rows += [ProcessListItem("process", p, depth=1) for p in g.processes]
        return rows

    def _sort_processes(self, procs: list[ProcessInfo]) -> list[ProcessInfo]:
        key_map = {
            SORT_PID: lambda p: p.pid,
            SORT_NAME: lambda p: p.name.lower(),
            SORT_USER: lambda p: p.user.lower(),
            SORT_CPU: lambda p: p.cpu_percent,
            SORT_MEM: lambda p: p.mem_percent,
            SORT_STATE: lambda p: p.state,
            SORT_DISK: lambda p: p.io_bps or 0.0,
        }
        return sorted(procs, key=key_map.get(self._sort_col, key_map[SORT_CPU]), reverse=not self._sort_asc)

    def _rebuild_list(self) -> None:
        """Show the current data, keeping row widgets alive.

        Items whose key (kind, pid, depth…) already exists are reused and
        only get new data; GTK keeps the widgets of items that are removed
        and re-inserted in the same splice, so a re-sort moves rows instead
        of recreating them.
        """
        n_old = self._list_store.get_n_items()
        old = [self._list_store.get_item(i) for i in range(n_old)]
        by_key = {item.key: item for item in old}
        items = []
        for fresh in self._items():
            item = by_key.pop(fresh.key, None)
            if item is None:
                item = fresh
            else:
                item.process, item.group = fresh.process, fresh.group
            items.append(item)
        if len(items) != n_old or any(a is not b for a, b in zip(old, items)):
            selected = self._selected_pid
            self._is_rebuilding_list = True
            self._list_store.splice(0, n_old, items)
            position = next((i for i, it in enumerate(items) if selected > 0 and it.pid == selected), None)
            self._selection_model.set_selected(Gtk.INVALID_LIST_POSITION if position is None else position)
            self._is_rebuilding_list = False
        for item in items:
            if item.row is not None:
                item.row.update()

    def _on_setup_row(self, _factory, list_item: Gtk.ListItem) -> None:
        list_item.set_child(_Row(self))

    def _on_bind_row(self, _factory, list_item: Gtk.ListItem) -> None:
        row: _Row = list_item.get_child()
        item = list_item.get_item()
        row.item = item
        item.row = row
        row.update()

    def _on_unbind_row(self, _factory, list_item: Gtk.ListItem) -> None:
        row: _Row = list_item.get_child()
        if row.item is not None and row.item.row is row:
            row.item.row = None
        row.item = None

    def toggle_item(self, item: ProcessListItem) -> None:
        if item.kind == "app":
            self._expanded_apps.symmetric_difference_update({item.group.pid})
        elif item.kind == "process":
            self._collapsed.symmetric_difference_update({("pid", item.process.pid)})
        else:
            self._collapsed.symmetric_difference_update({("user", item.group.user)})
        self._rebuild_list()

    # ------------------------------------------------------------------
    # Apps: names, icons and window actions
    # ------------------------------------------------------------------

    def app_identity(self, app_class: str) -> tuple[str, Gio.Icon | None]:
        """Desktop-entry name and icon for a window class (cached)."""
        cached = self._identity_cache.get(app_class)
        if cached is not None:
            return cached
        info = None
        for candidate in (app_class, app_class.lower()):
            try:
                info = Gio.DesktopAppInfo.new(f"{candidate}.desktop")
            except TypeError:
                info = None
            if info is not None:
                break
        if info is None:
            if self._wmclass_index is None:
                self._wmclass_index = {}
                for a in Gio.AppInfo.get_all():
                    if isinstance(a, Gio.DesktopAppInfo):
                        wm = a.get_startup_wm_class()
                        if wm:
                            self._wmclass_index.setdefault(wm.lower(), a)
                        self._wmclass_index.setdefault(a.get_id().removesuffix(".desktop").lower(), a)
            info = self._wmclass_index.get(app_class.lower())
        result = (info.get_name(), info.get_icon()) if info is not None else (app_class, None)
        self._identity_cache[app_class] = result
        return result

    def focus_app(self, item: ProcessListItem | None) -> None:
        if item is None or item.kind != "app" or not item.group.windows:
            return
        error = apps.focus_window(item.group.windows[0].address)
        if error:
            self._set_message("✘ " + error)

    def close_app(self, item: ProcessListItem | None) -> None:
        if item is None or item.kind != "app":
            return
        name = self.app_identity(item.group.app_class)[0]
        errors = [e for w in item.group.windows if (e := apps.close_window(w.address))]
        if errors:
            self._set_message("✘ " + errors[0])
        else:
            self._set_message(_("Asked {app} to close").format(app=name))
        GLib.timeout_add(700, lambda: (self._refresh(), False)[1])

    # ------------------------------------------------------------------
    # Details panel
    # ------------------------------------------------------------------

    def _update_details(self, pid: int) -> None:
        child = self._details_box.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self._details_box.remove(child)
            child = nxt
        self._details_box.set_visible(pid > 0)
        if pid <= 0:
            return

        details = self._backend.get_process_details(pid)
        if not details:
            lbl = Gtk.Label(label=_("Process {pid} no longer exists").format(pid=pid))
            lbl.add_css_class("info-label")
            self._details_box.append(lbl)
            return

        title = Gtk.Label(label=_("Details — PID {pid}").format(pid=pid), halign=Gtk.Align.START)
        title.add_css_class("details-title")
        self._details_box.append(title)

        grid = Gtk.Grid(column_spacing=16, row_spacing=2)
        self._details_box.append(grid)
        na = _("N/A")
        fields = [
            (_("Command"), details.get("cmdline", "")),
            (_("Executable"), details.get("exe", na)),
            (_("Working Dir"), details.get("cwd", na)),
            (_("Threads"), details.get("Threads", na)),
            (_("VM Size"), details.get("VmSize", na)),
            (_("VM RSS"), details.get("VmRSS", na)),
            (_("VM Swap"), details.get("VmSwap", na)),
            (_("Open FDs"), str(details.get("open_fds", na))),
            (_("Vol. Ctx Switches"), details.get("voluntary_ctxt_switches", na)),
            (_("Invol. Ctx Switches"), details.get("nonvoluntary_ctxt_switches", na)),
        ]
        for row, (label_text, value_text) in enumerate(fields):
            lbl = Gtk.Label(label=f"{label_text}:", halign=Gtk.Align.END)
            lbl.add_css_class("info-label")
            grid.attach(lbl, 0, row, 1, 1)
            val = Gtk.Label(label=str(value_text), halign=Gtk.Align.START, xalign=0, selectable=True)
            val.add_css_class("details-value")
            val.set_ellipsize(Pango.EllipsizeMode.END)
            val.set_max_width_chars(80)
            grid.attach(val, 1, row, 1, 1)
        row = len(fields)

        # Priority (nice)
        nice = apps.get_nice(pid)
        if nice is not None:
            lbl = Gtk.Label(label=_("Priority (nice):"), halign=Gtk.Align.END)
            lbl.add_css_class("info-label")
            lbl.set_tooltip_text(_("From -20 (highest priority) to 19 (lowest). Only root can raise it"))
            grid.attach(lbl, 0, row, 1, 1)
            box = Gtk.Box(spacing=6)
            spin = Gtk.SpinButton.new_with_range(apps.NICE_MIN, apps.NICE_MAX, 1)
            spin.set_value(nice)
            box.append(spin)
            btn = Gtk.Button(label=_("Set"))
            btn.add_css_class("row-action")
            btn.connect("clicked", lambda *_a: self._on_set_nice(pid, int(spin.get_value())))
            box.append(btn)
            grid.attach(box, 1, row, 1, 1)
            row += 1

        # CPU affinity
        affinity = apps.get_affinity(pid)
        if affinity is not None:
            lbl = Gtk.Label(label=_("CPUs:"), halign=Gtk.Align.END, valign=Gtk.Align.START)
            lbl.add_css_class("info-label")
            lbl.set_tooltip_text(_("Which CPU cores this process may run on"))
            grid.attach(lbl, 0, row, 1, 1)
            box = Gtk.Box(spacing=6)
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                               min_children_per_line=4, max_children_per_line=16, hexpand=True)
            checks = []
            for cpu in range(os.cpu_count() or 1):
                check = Gtk.CheckButton(label=str(cpu), active=cpu in affinity)
                check.add_css_class("tune-check")
                checks.append((cpu, check))
                flow.append(check)
            box.append(flow)
            btn = Gtk.Button(label=_("Set"), valign=Gtk.Align.START)
            btn.add_css_class("row-action")
            btn.connect("clicked", lambda *_a: self._on_set_affinity(
                pid, {cpu for cpu, c in checks if c.get_active()}))
            box.append(btn)
            grid.attach(box, 1, row, 1, 1)

    def _on_set_nice(self, pid: int, value: int) -> None:
        error = apps.set_nice(pid, value)
        if error == "permission":
            self._set_message(_("✘ Only root can raise a process's priority (lower nice) or change another user's"))
        elif error:
            self._set_message("✘ " + error)
        else:
            self._set_message(_("Priority of PID {pid} set to {nice}").format(pid=pid, nice=value))

    def _on_set_affinity(self, pid: int, cpus: set[int]) -> None:
        error = apps.set_affinity(pid, cpus)
        if error == "empty":
            self._set_message(_("✘ Choose at least one CPU"))
        elif error == "permission":
            self._set_message(_("✘ Not allowed to change another user's process"))
        elif error:
            self._set_message("✘ " + error)
        else:
            self._set_message(_("PID {pid} now runs on CPUs {cpus}").format(
                pid=pid, cpus=", ".join(map(str, sorted(cpus)))))

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._search_text = entry.get_text().strip()
        self._rebuild_list()

    def _on_view_changed(self, dropdown, _pspec) -> None:
        idx = dropdown.get_selected()
        if idx < len(VIEWS):
            self.view_mode = VIEWS[idx]
            if self.view_mode == VIEW_APPS:
                self._clients = apps.read_clients()
            self._rebuild_list()

    def _on_kernel_toggled(self, check: Gtk.CheckButton) -> None:
        self._show_kernel = check.get_active()
        self._rebuild_list()

    def _on_pause_toggled(self, button: Gtk.ToggleButton) -> None:
        self._paused = button.get_active()
        button.set_label("▶" if self._paused else "⏸")
        button.set_tooltip_text(_("Resume updates") if self._paused else _("Pause updates"))
        self._show_status()

    def _on_header_clicked(self, _btn, col_name: str) -> None:
        if self._sort_col == col_name:
            self._sort_asc = not self._sort_asc
        else:
            self._sort_col = col_name
            self._sort_asc = col_name in (SORT_NAME, SORT_USER, SORT_STATE)
        self._build_headers()
        self._rebuild_list()

    def _on_selected_item_changed(self, model, _pspec) -> None:
        if self._is_rebuilding_list:
            return
        item = model.get_selected_item()
        if isinstance(item, ProcessListItem) and item.pid > 0:
            self._selected_pid = item.pid
            self._update_details(self._selected_pid)

    def _on_send_signal(self, *_args) -> None:
        if self._selected_pid <= 0:
            self._set_message(_("No process selected"))
            return
        sig_names = list(SIGNALS.keys())
        idx = self._signal_dropdown.get_selected()
        if idx >= len(sig_names):
            return
        sig_name = sig_names[idx]
        if self._backend.send_signal(self._selected_pid, SIGNALS[sig_name]):
            self._set_message(_("Sent {signal} to PID {pid}").format(signal=sig_name, pid=self._selected_pid))
        else:
            self._set_message(_("Failed to send {signal} to PID {pid} (permission denied?)").format(
                signal=sig_name, pid=self._selected_pid))

    def _on_close(self, *_args) -> bool:
        if self._refresh_id:
            GLib.source_remove(self._refresh_id)
            self._refresh_id = 0
        return False

    # ------------------------------------------------------------------
    # Status bar
    # ------------------------------------------------------------------

    _stats_text = ""

    def _show_status(self) -> None:
        parts = []
        if self._paused:
            parts.append(_("⏸ Paused"))
        if self._message:
            parts.append(self._message)
        parts.append(self._stats_text)
        self._status_label.set_text("  —  ".join(p for p in parts if p))

    def _set_message(self, text: str) -> None:
        """Show an action result; it stays until the next action."""
        self._message = text
        self._show_status()

    def _set_status(self, text: str) -> None:
        self._status_label.set_text(text)
