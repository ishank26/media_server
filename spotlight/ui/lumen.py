#!/usr/bin/python3
"""Lumen GTK shell. All indexing, policy, storage and ranking live in Rust."""
import json
import os
from pathlib import Path
import sys
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, Gio, GLib, Pango, GdkPixbuf

APP_ID = os.environ.get('LUMEN_APP_ID', 'local.lumen.Search')
BINARY = os.environ.get('LUMEN_BACKEND', str(Path.home() / '.local/bin/lumen-search'))
CSS = b'''
window { background: transparent; color: #e8e9ef; font-family: Sans; }
#panel { background: #191c24; border: 1px solid #383c4c; border-radius: 20px; }
#head { padding: 18px 24px 10px; }
#brand { color: #d6cef5; font-size: 12px; font-weight: 700; letter-spacing: 2px; }
.muted { color: #9297aa; font-size: 11px; }
#searchbar { background: #242834; border: 1px solid #3d4253; border-radius: 12px; margin: 6px 24px 12px; padding: 7px 14px; }
entry { background: transparent; color: #f1f1f6; border: 0; box-shadow: none; font-size: 21px; padding: 8px 4px; caret-color: #bca8fa; }
entry:focus { border: 0; box-shadow: none; }
#hint { color: #888fa4; font-size: 20px; }
#tabs { margin: 0 24px 14px; }
button { color: #a3a8ba; background: transparent; border: 0; box-shadow: none; border-radius: 7px; padding: 6px 12px; font-size: 11px; }
button:hover { background: #2b3040; color: #f2f0fa; }
button.active { background: #3b3355; color: #d9c9ff; }
#body { border-top: 1px solid #303440; border-bottom: 1px solid #303440; }
list { background: transparent; padding: 9px; }
row { background: transparent; border-radius: 10px; margin-bottom: 3px; padding: 12px; }
row:selected { background: #302c42; }
row:hover { background: #282c38; }
.result-name { font-size: 13px; color: #eeeef5; font-weight: 600; }
.result-path { font-size: 10px; color: #9399ac; }
#preview { background: #1e222c; border-left: 1px solid #303440; padding: 25px 22px; }
#preview-title { color: #eeeef5; font-size: 17px; font-weight: 600; }
#preview-type { color: #b9a6ee; font-size: 10px; }
#preview-text { color: #a3a9bb; font-size: 11px; }
#footer { padding: 12px 20px; }
.key { color: #b8bdcb; background: #2a2f3b; border-radius: 4px; padding: 2px 5px; font-size: 10px; }
#empty { padding: 45px 22px; color: #959bad; }
#notice { color: #c3b3ef; font-size: 10px; padding: 0 24px 10px; }
scrolledwindow { border: 0; }
'''

def label(text='', css=None, x=0):
    w = Gtk.Label(label=text, xalign=x)
    if css: w.get_style_context().add_class(css)
    return w

def short_path(value):
    home = str(Path.home())
    return ('~' + value[len(home):]) if value.startswith(home + '/') else value

class Launcher(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None
        self.generation = 0
        self.results_generation = -1
        self.pending = {}
        self.timers = []
        self.kind = 'all'
        self.hits = []
        self.last_payload = None
        self.semantic_rendered = False
        self.refreshing = False

    def do_activate(self):
        if self.window:
            self.window.show_all()
            self.window.present_with_time(Gtk.get_current_event_time())
            self.entry.grab_focus()
            self.entry.select_region(0, -1)
            self.changed()
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        w = Gtk.ApplicationWindow(application=self, title='Lumen — Search')
        self.window = w
        w.set_decorated(False)
        w.set_default_size(880, 590)
        w.set_resizable(False)
        w.set_position(Gtk.WindowPosition.CENTER)
        w.set_keep_above(True)
        w.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        if w.get_screen().get_rgba_visual():
            w.set_visual(w.get_screen().get_rgba_visual())
        w.connect('delete-event', lambda *_: self.hide())
        w.connect('key-press-event', self.key)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.set_name('panel')
        w.add(panel)
        head = Gtk.Box(spacing=12); head.set_name('head')
        brand = label('✦  L U M E N'); brand.set_name('brand'); head.pack_start(brand, False, False, 0)
        head.pack_end(label('YOUR SYSTEM, WITHIN REACH', 'muted'), False, False, 0)
        panel.pack_start(head, False, False, 0)
        bar = Gtk.Box(spacing=10); bar.set_name('searchbar')
        bar.pack_start(Gtk.Image.new_from_icon_name('system-search-symbolic', Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
        self.entry = Gtk.Entry()
        self.entry.get_accessible().set_name('Search files and applications')
        self.entry.set_max_length(300)
        self.entry.connect('changed', lambda *_: self.changed())
        self.entry.connect('activate', lambda *_: self.open_selected())
        self.entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, 'edit-clear-symbolic')
        self.entry.connect('icon-release', lambda *_: self.entry.set_text(''))
        entry_wrap = Gtk.Overlay(); entry_wrap.add(self.entry)
        self.hint = label('Find a file, an app, or an idea…')
        self.hint.set_halign(Gtk.Align.START); self.hint.set_valign(Gtk.Align.CENTER)
        self.hint.set_margin_start(4); self.hint.set_sensitive(False)
        self.hint.set_name('hint'); entry_wrap.add_overlay(self.hint)
        entry_wrap.set_overlay_pass_through(self.hint, True)
        bar.pack_start(entry_wrap, True, True, 0)
        bar.pack_end(label('esc', 'key'), False, False, 0)
        panel.pack_start(bar, False, False, 0)
        tabs = Gtk.Box(spacing=5); tabs.set_name('tabs'); self.buttons = []
        for caption, kind in [('Everything', 'all'), ('Applications', 'application'), ('Files', 'file')]:
            b = Gtk.Button(label=caption); b.connect('clicked', lambda _, k=kind: self.filter(k)); tabs.pack_start(b, False, False, 0); self.buttons.append((b,kind))
        self.counter = label('Preparing your index', 'muted'); tabs.pack_end(self.counter, False, False, 0)
        panel.pack_start(tabs, False, False, 0)
        self.notice = label(''); self.notice.set_name('notice'); self.notice.set_ellipsize(Pango.EllipsizeMode.END)
        panel.pack_start(self.notice, False, False, 0)
        body = Gtk.Box(); body.set_name('body'); body.set_size_request(-1, 355)
        self.stack = Gtk.Stack()
        scroll = Gtk.ScrolledWindow(); scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.list = Gtk.ListBox(); self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.connect('row-selected', self.selected)
        self.list.connect('row-activated', lambda *_: self.open_selected())
        scroll.add(self.list); self.stack.add_named(scroll, 'results')
        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); empty_box.set_name('empty')
        empty_box.pack_start(label('✧', x=0.5), False, False, 0)
        self.empty_title = label('Your next discovery starts here', x=0.5); empty_box.pack_start(self.empty_title, False, False, 0)
        self.empty_detail = label('Search by name, or describe what you remember.', 'muted', x=0.5)
        self.empty_detail.set_line_wrap(True); empty_box.pack_start(self.empty_detail, False, False, 0)
        self.stack.add_named(empty_box, 'empty')
        body.pack_start(self.stack, True, True, 0)
        preview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14); preview.set_name('preview'); preview.set_size_request(270, -1)
        self.preview_icon = Gtk.Image.new_from_icon_name('system-search-symbolic', Gtk.IconSize.DIALOG); self.preview_icon.set_halign(Gtk.Align.START)
        self.preview_type = label('A LITTLE LESS LOOKING'); self.preview_type.set_name('preview-type')
        self.preview_title = label('A little more finding.'); self.preview_title.set_name('preview-title'); self.preview_title.set_line_wrap(True); self.preview_title.set_max_width_chars(23)
        self.preview_text = label('Your files and applications, connected by meaning. Everything stays on this computer.'); self.preview_text.set_name('preview-text'); self.preview_text.set_line_wrap(True); self.preview_text.set_max_width_chars(30); self.preview_text.set_selectable(True)
        self.preview_path = label('', 'muted'); self.preview_path.set_line_wrap(True); self.preview_path.set_max_width_chars(28); self.preview_path.set_selectable(True)
        self.preview_meta = label('', 'muted')
        for item in [self.preview_icon, self.preview_type, self.preview_title, self.preview_text, self.preview_path, self.preview_meta]: preview.pack_start(item, False, False, 0)
        body.pack_start(preview, False, False, 0); panel.pack_start(body, True, True, 0)
        footer = Gtk.Box(spacing=6); footer.set_name('footer')
        for key, text in [('↑ ↓', 'navigate'), ('↵', 'open'), ('ctrl ↵', 'reveal')]:
            footer.pack_start(label(key, 'key'), False, False, 0); footer.pack_start(label(text, 'muted'), False, False, 4)
        refresh = Gtk.Button(label='↻ Refresh'); refresh.set_tooltip_text('Refresh files and resume local embeddings · Ctrl+R'); refresh.connect('clicked', lambda *_: self.refresh()); footer.pack_end(refresh, False, False, 0)
        self.engine = label('LOCAL · GEMMA 2', 'muted'); footer.pack_end(self.engine, False, False, 8)
        panel.pack_start(footer, False, False, 0)
        w.show_all(); self.entry.grab_focus(); self.filter('all')
        if os.environ.get('LUMEN_SCREENSHOT'):
            GLib.timeout_add(2500, self.screenshot)

    def screenshot(self):
        window = self.window.get_window()
        pb = Gdk.pixbuf_get_from_window(window, 0, 0, self.window.get_allocated_width(), self.window.get_allocated_height())
        if pb: pb.savev(os.environ['LUMEN_SCREENSHOT'], 'png', [], [])
        self.quit()
        return False

    def hide(self):
        self.window.hide()
        for proc in self.pending.values(): proc.force_exit()
        self.pending.clear()
        for timer in self.timers:
            if GLib.MainContext.default().find_source_by_id(timer): GLib.source_remove(timer)
        self.timers.clear()
        return True

    def filter(self, kind):
        self.kind = kind
        if self.last_payload:
            snapshot = dict(self.last_payload)
            snapshot['results'] = [h for h in self.hits if kind == 'all' or h['kind'] == kind]
            self.render(snapshot)
        for b, k in self.buttons:
            ctx = b.get_style_context()
            ctx.add_class('active') if k == kind else ctx.remove_class('active')
        self.entry.grab_focus(); self.changed()

    def changed(self):
        self.generation += 1; generation = self.generation
        self.semantic_rendered = False
        self.hint.set_visible(not bool(self.entry.get_text()))
        for timer in self.timers:
            if GLib.MainContext.default().find_source_by_id(timer): GLib.source_remove(timer)
        self.timers.clear()
        for proc in self.pending.values(): proc.force_exit()
        self.pending.clear()
        self.timers.append(GLib.timeout_add(100, lambda: self.query(generation, True)))
        if len(self.entry.get_text().strip()) >= 3:
            self.timers.append(GLib.timeout_add(650, lambda: self.query(generation, False)))

    def query(self, generation, keyword):
        if generation != self.generation: return False
        args = [BINARY, 'search', '--kind', self.kind, '--limit', '18']
        if keyword: args.append('--keyword')
        args += ['--', self.entry.get_text()]
        try:
            proc = Gio.Subprocess.new(args, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error:
            self.notice.set_text('Search backend is unavailable. Run the Lumen installer again.'); return False
        lane = 'keyword' if keyword else 'semantic'; self.pending[lane] = proc
        if not keyword: self.engine.set_text('FINDING CONNECTIONS…')
        def finished(p, result):
            try:
                _, out, _ = p.communicate_utf8_finish(result)
                if generation != self.generation: return
                if self.pending.get(lane) is p: self.pending.pop(lane, None)
                if not p.get_successful():
                    self.notice.set_text('Search is temporarily unavailable. Try again in a moment.'); return
                payload = json.loads(out)
                if keyword and self.semantic_rendered: return
                if not keyword: self.semantic_rendered = True
                self.render(payload)
            except (GLib.Error, ValueError):
                if generation == self.generation: self.notice.set_text('Could not read search results. Try again.')
        proc.communicate_utf8_async(None, None, finished)
        return False

    def render(self, payload):
        self.last_payload = payload
        previous = self.current(); path = previous.get('path') if previous else None
        self.results_generation = self.generation
        self.hits = payload['results']
        for child in self.list.get_children(): self.list.remove(child)
        selected = None
        for hit in self.hits:
            row = Gtk.ListBoxRow(); row.hit = hit
            box = Gtk.Box(spacing=12)
            icon_name = hit['icon'] if hit['kind'] == 'application' else self.file_icon(hit['path'])
            image = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.DND); image.set_pixel_size(30)
            if hit['kind'] == 'application' and Path(icon_name).is_absolute():
                try: image.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_name, 30, 30, True))
                except GLib.Error: image.set_from_icon_name('application-x-executable', Gtk.IconSize.DND)
            box.pack_start(image, False, False, 0)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            name = label(hit['name'], 'result-name'); name.set_ellipsize(Pango.EllipsizeMode.END); name.set_max_width_chars(42)
            sub = 'Application' if hit['kind'] == 'application' else short_path(str(Path(hit['path']).parent))
            detail = label(sub, 'result-path'); detail.set_ellipsize(Pango.EllipsizeMode.MIDDLE); detail.set_max_width_chars(50)
            texts.pack_start(name, False, False, 0); texts.pack_start(detail, False, False, 0); box.pack_start(texts, True, True, 0)
            if hit['semantic']: box.pack_end(label('✧', 'muted'), False, False, 0)
            row.add(box); self.list.add(row)
            if hit['path'] == path: selected = row
        self.list.show_all()
        children = self.list.get_children()
        if children:
            self.stack.set_visible_child_name('results'); self.list.select_row(selected or children[0])
        else:
            self.stack.set_visible_child_name('empty')
            self.empty_title.set_text('No matches yet' if self.entry.get_text() else 'Your search is taking shape')
            self.empty_detail.set_text('Try a shorter name or another way of describing it.\nCtrl+R refreshes the index.' if self.entry.get_text() else 'The first scan may take a moment.\nApplications and files will appear here.')
            self.selected(None, None)
        status = payload['status']; total = status['files'] + status['applications']
        self.counter.set_text(f'{total:,} items · {payload["elapsed_ms"]} ms')
        pending = status['pending']; embedded = status['embedded']
        self.engine.set_text('LOCAL · GEMMA 2' if payload['mode'] == 'hybrid' else 'LOCAL · KEYWORD')
        self.notice.set_text(payload['message'] or (f'{embedded:,} of {status["chunks"]:,} passages connected · background indexing continues' if pending else 'Private by design · searches stay on this computer'))

    @staticmethod
    def file_icon(path):
        ext = Path(path).suffix.lower()
        if ext in {'.png','.jpg','.jpeg','.webp','.svg'}: return 'image-x-generic'
        if ext in {'.mp4','.mkv','.mov','.webm'}: return 'video-x-generic'
        if ext in {'.mp3','.flac','.wav','.ogg'}: return 'audio-x-generic'
        if ext == '.pdf': return 'application-pdf'
        if ext in {'.rs','.py','.js','.ts','.tsx','.html','.css','.go'}: return 'text-x-script'
        if ext in {'.zip','.tar','.gz','.7z'}: return 'package-x-generic'
        return 'text-x-generic'

    def current(self):
        if self.results_generation != self.generation: return None
        row = self.list.get_selected_row()
        return getattr(row, 'hit', None)

    def selected(self, _, row):
        hit = getattr(row, 'hit', None)
        if not hit:
            self.preview_icon.set_from_icon_name('system-search-symbolic', Gtk.IconSize.DIALOG)
            self.preview_type.set_text('A LITTLE LESS LOOKING'); self.preview_title.set_text('A little more finding.')
            self.preview_text.set_text('Search by a name you know, or an idea you remember.'); self.preview_path.set_text(''); self.preview_meta.set_text(''); return
        self.preview_icon.set_from_icon_name(hit['icon'] if hit['kind']=='application' and not Path(hit['icon']).is_absolute() else self.file_icon(hit['path']), Gtk.IconSize.DIALOG)
        self.preview_type.set_text('APPLICATION' if hit['kind']=='application' else ('SEMANTIC MATCH' if hit['semantic'] else 'FILE'))
        self.preview_title.set_text(hit['name'])
        self.preview_text.set_text(hit['excerpt'][:360] or ('Press Enter to launch this application.' if hit['kind']=='application' else 'Press Enter to open. Ctrl+Enter reveals its folder.'))
        self.preview_path.set_text(short_path(hit['path']))
        size=hit['size']; self.preview_meta.set_text(f'{size/1024:.1f} KB' if size<1048576 else f'{size/1048576:.1f} MB')

    def open_selected(self, reveal=False):
        hit = self.current()
        if not hit: return
        path = Path(hit['path'])
        try:
            if not path.is_file() or path.is_symlink(): raise ValueError('File no longer exists')
            context = Gdk.Display.get_default().get_app_launch_context()
            context.set_timestamp(Gtk.get_current_event_time())
            if reveal: Gio.AppInfo.launch_default_for_uri(path.parent.as_uri(), context)
            elif hit['kind'] == 'application':
                app = Gio.DesktopAppInfo.new_from_filename(str(path))
                if not app or not app.launch([], context): raise ValueError('Application unavailable')
            else: Gio.AppInfo.launch_default_for_uri(path.as_uri(), context)
            self.hide()
        except (GLib.Error, ValueError): self.notice.set_text('Could not open this item. It may have moved or have no default application.')

    def refresh(self):
        if self.refreshing: return
        self.refreshing = True
        self.notice.set_text('Refreshing files and applications in the background…')
        try:
            proc = Gio.Subprocess.new(['/usr/bin/systemctl','--user','start','--no-block','lumen-index.service'], Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE)
            def done(p,r):
                p.wait_finish(r); self.refreshing=False
                if not p.get_successful(): self.notice.set_text('Refresh could not start. Check the Lumen index service.')
                else: GLib.timeout_add_seconds(3, lambda: (self.changed(),False)[1])
            proc.wait_async(None, done)
        except GLib.Error:
            self.refreshing=False; self.notice.set_text('Refresh service unavailable. Run lumen-search index from a terminal.')

    def key(self, _, event):
        key = event.keyval; ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if key == Gdk.KEY_Escape: self.hide(); return True
        if ctrl and key in (Gdk.KEY_1,Gdk.KEY_2,Gdk.KEY_3): self.filter(['all','application','file'][key-Gdk.KEY_1]); return True
        if ctrl and key in (Gdk.KEY_r,Gdk.KEY_R): self.refresh(); return True
        if ctrl and key in (Gdk.KEY_Return,Gdk.KEY_KP_Enter): self.open_selected(True); return True
        if ctrl and bool(event.state&Gdk.ModifierType.SHIFT_MASK) and key in (Gdk.KEY_c,Gdk.KEY_C):
            hit=self.current()
            if hit: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(hit['path'],-1); self.notice.set_text('Path copied')
            return True
        if key in (Gdk.KEY_Down,Gdk.KEY_Up):
            children=self.list.get_children()
            if children:
                row=self.list.get_selected_row(); i=row.get_index() if row else 0
                row=children[(i+(1 if key==Gdk.KEY_Down else -1))%len(children)]
                self.list.select_row(row)
                adj=self.list.get_parent().get_parent().get_vadjustment(); y=row.get_allocation().y; height=row.get_allocated_height()
                if y<adj.get_value(): adj.set_value(y)
                elif y+height>adj.get_value()+adj.get_page_size(): adj.set_value(y+height-adj.get_page_size())
            return True
        return False

if __name__ == '__main__':
    sys.exit(Launcher().run(sys.argv))
