import os
import re
import time
import threading
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, font as tkfont
from PIL import Image, ImageTk
import rawpy
import io
import shutil

THUMB_SIZE   = (110, 110)
PREVIEW_SIZE = (780, 520)
MAX_THUMBS   = 8

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jpe",
    ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff",
    ".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf",
    ".rw2", ".orf", ".pef", ".srw", ".x3f",
    ".heic", ".heif", ".avif",
}

BG        = "#1a1a1f"
BG_PANEL  = "#22222a"
BG_CARD   = "#2a2a34"
ACCENT    = "#f0a500"
ACCENT2   = "#e06c2f"
TEXT      = "#f0ede8"
TEXT_DIM  = "#8a8790"
SUCCESS   = "#4caf82"
ERROR     = "#e05252"
THUMB_BOR = "#3a3a46"
SEL_BOR   = "#f0a500"
BLUE      = "#4a9eff"


# ── Safety helpers ────────────────────────────────────────────────────────────

def _is_valid_session_name(name: str) -> bool:
    if not name or name.strip() in (".", ".."):
        return False
    return bool(re.match(r'^[\w\- ]+$', name.strip()))

def _is_safe_destination(src: str, dest: str) -> bool:
    src_real  = os.path.realpath(src)
    dest_real = os.path.realpath(dest)
    if src_real == dest_real:
        return False
    return not dest_real.startswith(src_real + os.sep)

def _is_safe_source(path: str) -> bool:
    real = os.path.realpath(path)
    dangerous = [
        os.path.realpath(os.path.expanduser("~")),
        os.path.realpath("/"),
        os.path.realpath("C:\\"),
        os.path.realpath("C:/"),
    ]
    sys_root = os.environ.get("SYSTEMROOT")
    if sys_root:
        dangerous.append(os.path.realpath(sys_root))
    return real not in dangerous


# ── Image loader (runs in background thread) ──────────────────────────────────

def _load_image_worker(path: str, size: tuple):
    """Pure function — no tkinter calls, safe to run in any thread."""
    try:
        ext = path.lower()
        if ext.endswith(('.cr2', '.cr3', '.nef', '.arw', '.dng', '.raf',
                          '.rw2', '.orf', '.pef', '.srw', '.x3f')):
            try:
                with rawpy.imread(path) as raw:
                    thumb = raw.extract_thumb()
                    img = Image.open(io.BytesIO(thumb.data)).copy()
            except Exception:
                with rawpy.imread(path) as raw:
                    rgb = raw.postprocess()
                    img = Image.fromarray(rgb)
        else:
            img = Image.open(path)
        img.thumbnail(size, Image.LANCZOS)
        return img
    except Exception:
        return None


class ImageCache:
    """Thread-safe image cache."""
    def __init__(self, maxsize=60):
        self._lock    = threading.Lock()
        self._cache   = {}
        self._maxsize = maxsize

    def get(self, path: str, size: tuple):
        with self._lock:
            return self._cache.get((path, size))

    def put(self, path: str, size: tuple, img):
        with self._lock:
            if len(self._cache) >= self._maxsize:
                oldest = next(iter(self._cache))
                del self._cache[oldest]
            self._cache[(path, size)] = img

    def clear(self):
        with self._lock:
            self._cache.clear()


class PhotoApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Untitled Folder 47")
        self.root.geometry("1300x800")
        self.root.configure(bg=BG)
        self.root.resizable(True, True)

        try:
            icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lumina.ico")
            self.root.iconbitmap(icon_path)
        except Exception:
            pass

        self._build_fonts()

        self.page1 = tk.Frame(self.root, bg=BG)
        self.page2 = tk.Frame(self.root, bg=BG)
        self.page1.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.page2.place(relx=0, rely=0, relwidth=1, relheight=1)

        self._build_page1()
        self._build_page2()
        self.page1.lift()
        self._bind_keys()

        # Data
        self.path                = ""
        self.files               = []
        self.groups              = {}
        self.dates               = []
        self.date_index          = 0
        self.current_files       = []
        self.current_image_index = 0
        self.tk_preview          = None
        self.tk_thumbs           = []
        self.history             = []
        self.renamed_folders     = []
        self.dest_path           = ""

        # Threading
        self._cache            = ImageCache()
        self._load_queue       = queue.Queue()
        self._pending_preview  = None
        self._pending_thumbs   = {}
        self._worker_thread    = threading.Thread(target=self._image_worker_loop, daemon=True)
        self._worker_thread.start()
        self._poll_results()

    # ── Background worker ─────────────────────────────────────────────────────

    def _image_worker_loop(self):
        while True:
            try:
                path, size = self._load_queue.get(timeout=1)
            except queue.Empty:
                continue
            if self._cache.get(path, size) is None:
                img = _load_image_worker(path, size)
                if img:
                    self._cache.put(path, size, img)
            self._load_queue.task_done()

    def _poll_results(self):
        """Called every 50 ms on the main thread. Refreshes UI when images are ready."""
        if self._pending_preview:
            img = self._cache.get(self._pending_preview, PREVIEW_SIZE)
            if img:
                self._apply_preview(img)
                self._pending_preview = None

        done_idxs = []
        for idx, path in list(self._pending_thumbs.items()):
            img = self._cache.get(path, THUMB_SIZE)
            if img:
                self._apply_thumb(idx, path, img)
                done_idxs.append(idx)
        for idx in done_idxs:
            del self._pending_thumbs[idx]

        self.root.after(50, self._poll_results)

    # ── Fonts ─────────────────────────────────────────────────────────────────
    def _build_fonts(self):
        self.f_title = tkfont.Font(family="Helvetica Neue", size=13, weight="bold")
        self.f_body  = tkfont.Font(family="Helvetica Neue", size=11)
        self.f_small = tkfont.Font(family="Helvetica Neue", size=10)
        self.f_label = tkfont.Font(family="Helvetica Neue", size=9)
        self.f_mono  = tkfont.Font(family="Courier", size=11)
        self.f_icon  = tkfont.Font(family="Helvetica Neue", size=16)
        self.f_big   = tkfont.Font(family="Helvetica Neue", size=22, weight="bold")

    # =========================================================================
    # PAGE 1 — Rename
    # =========================================================================
    def _build_page1(self):
        p = self.page1

        self.left = tk.Frame(p, bg=BG_PANEL, width=400)
        self.left.pack(side="left", fill="y")
        self.left.pack_propagate(False)

        hdr = tk.Frame(self.left, bg=BG_CARD)
        hdr.pack(fill="x")
        tk.Frame(hdr, bg=ACCENT, height=3).pack(fill="x")
        hdr_inner = tk.Frame(hdr, bg=BG_CARD, padx=18, pady=14)
        hdr_inner.pack(fill="x")
        logo_row = tk.Frame(hdr_inner, bg=BG_CARD)
        logo_row.pack(anchor="w")
        tk.Label(logo_row, text="▣", bg=BG_CARD, fg=ACCENT,
                 font=tkfont.Font(family="Helvetica Neue", size=20)).pack(side="left", padx=(0, 8))
        word_col = tk.Frame(logo_row, bg=BG_CARD)
        word_col.pack(side="left")
        tk.Label(word_col, text="Untitled Folder 47", bg=BG_CARD, fg=TEXT,
                 font=tkfont.Font(family="Helvetica Neue", size=17, weight="bold"),
                 anchor="w").pack(anchor="w")
        tk.Label(word_col, text="Photo organizer or what 📸", bg=BG_CARD, fg=TEXT_DIM,
                 font=tkfont.Font(family="Helvetica Neue", size=9),
                 anchor="w").pack(anchor="w")

        step_fr = tk.Frame(self.left, bg=BG_PANEL, padx=20, pady=12)
        step_fr.pack(fill="x")
        self._step_badge(step_fr, "1", "Rename Sessions", active=True).pack(side="left")
        tk.Label(step_fr, text="  →  ", bg=BG_PANEL, fg=TEXT_DIM,
                 font=self.f_body).pack(side="left")
        self._step_badge(step_fr, "2", "Move", active=False).pack(side="left")

        sep = tk.Frame(self.left, bg=BG_CARD, padx=18, pady=14)
        sep.pack(fill="x")
        tk.Label(sep, text="SOURCE FOLDER", font=self.f_label,
                 bg=BG_CARD, fg=TEXT_DIM).pack(anchor="w")
        self.folder_lbl = tk.Label(sep, text="No folder selected",
                                   font=self.f_small, bg=BG_CARD, fg=TEXT_DIM,
                                   wraplength=240, justify="left")
        self.folder_lbl.pack(anchor="w", pady=(4, 8))
        b = self._btn(sep, "📂  Select Folder", self.select_directory,
                      bg=ACCENT, fg="#1a1a1f", active_bg="#d49200")
        b.config(font=self.f_title)
        b.pack(fill="x")

        pb_fr = tk.Frame(self.left, bg=BG_PANEL, padx=18, pady=10)
        pb_fr.pack(fill="x")
        self.progress_lbl = tk.Label(pb_fr, text="", font=self.f_small,
                                     bg=BG_PANEL, fg=TEXT_DIM)
        self.progress_lbl.pack(anchor="w")
        pb_bg = tk.Frame(pb_fr, bg=THUMB_BOR, height=6)
        pb_bg.pack(fill="x", pady=(4, 0))
        self.pb_fill = tk.Frame(pb_bg, bg=ACCENT, height=6, width=0)
        self.pb_fill.place(x=0, y=0, relheight=1.0, width=0)

        name_fr = tk.Frame(self.left, bg=BG_PANEL, padx=18, pady=6)
        name_fr.pack(fill="x")
        tk.Label(name_fr, text="SESSION NAME", font=self.f_label,
                 bg=BG_PANEL, fg=TEXT_DIM).pack(anchor="w")
        entry_fr = tk.Frame(name_fr, bg=ACCENT, padx=2, pady=2)
        entry_fr.pack(fill="x", pady=(6, 0))
        self.entry = tk.Entry(entry_fr, font=self.f_body,
                              bg=BG_CARD, fg=TEXT, insertbackground=ACCENT,
                              relief="flat", bd=6)
        self.entry.pack(fill="x")
        self.entry.focus()
        self.entry.bind("<KeyRelease>", lambda e: self._update_preview_name())

        prev_fr = tk.Frame(self.left, bg=BG_CARD, padx=18, pady=14)
        prev_fr.pack(fill="x", pady=(10, 0))
        tk.Label(prev_fr, text="RENAMING PREVIEW", font=self.f_label,
                 bg=BG_CARD, fg=TEXT_DIM).pack(anchor="w")
        self.preview_name_lbl = tk.Label(prev_fr, text="—", font=self.f_mono,
                                         bg=BG_CARD, fg=ACCENT,
                                         wraplength=240, justify="left")
        self.preview_name_lbl.pack(anchor="w", pady=(6, 2))
        self.preview_count_lbl = tk.Label(prev_fr, text="", font=self.f_small,
                                          bg=BG_CARD, fg=TEXT_DIM)
        self.preview_count_lbl.pack(anchor="w")
        self.example_fr = tk.Frame(prev_fr, bg=BG_CARD)
        self.example_fr.pack(fill="x", pady=(8, 0))

        act_fr = tk.Frame(self.left, bg=BG_PANEL, padx=18, pady=14)
        act_fr.pack(fill="x")
        vbtn = self._btn(act_fr, "✓  Validate & Rename", self.validate_session,
                         bg=ACCENT, fg="#1a1a1f", active_bg="#d49200")
        vbtn.config(font=self.f_title)
        vbtn.pack(fill="x", ipady=6)
        tk.Frame(act_fr, bg=BG_PANEL, height=6).pack()
        self._btn(act_fr, "↩  CTRL Z, PLZ", self.undo,
                  bg=BG_CARD, fg=TEXT_DIM).pack(fill="x")

        self.status_fr = tk.Frame(self.left, bg=BG_PANEL, padx=18, pady=8)
        self.status_fr.pack(fill="x")
        self.status_lbl = tk.Label(self.status_fr, text="", font=self.f_small,
                                   bg=BG_PANEL, fg=TEXT_DIM,
                                   wraplength=240, justify="left")
        self.status_lbl.pack(anchor="w")

        self.right = tk.Frame(p, bg=BG)
        self.right.pack(side="right", fill="both", expand=True)

        self.top_bar = tk.Frame(self.right, bg=BG_PANEL, height=48)
        self.top_bar.pack(fill="x")
        self.top_bar.pack_propagate(False)
        self.date_badge = tk.Label(self.top_bar, text="", font=self.f_title,
                                   bg=BG_PANEL, fg=TEXT, padx=20)
        self.date_badge.pack(side="left", fill="y")

        nav_fr = tk.Frame(self.top_bar, bg=BG_PANEL)
        nav_fr.pack(side="right", padx=10)
        self._nav_btn(nav_fr, "◀", self._prev_image).pack(side="left")
        self.img_counter = tk.Label(nav_fr, text="", font=self.f_small,
                                    bg=BG_PANEL, fg=TEXT_DIM, width=8)
        self.img_counter.pack(side="left")
        self._nav_btn(nav_fr, "▶", self._next_image).pack(side="left")

        preview_wrap = tk.Frame(self.right, bg=BG)
        preview_wrap.pack(fill="both", expand=True, padx=10, pady=10)
        self.image_label = tk.Label(preview_wrap, bg=BG, cursor="hand2")
        self.image_label.pack(expand=True)
        self.image_label.bind("<Button-1>", lambda e: self._next_image())

        # Spinner shown while image loads
        self.loading_lbl = tk.Label(preview_wrap, text="⏳  Loading…",
                                    font=self.f_body, bg=BG, fg=TEXT_DIM)

        self.thumb_canvas = tk.Canvas(self.right, bg=BG, height=THUMB_SIZE[1] + 22,
                                      highlightthickness=0)
        self.thumb_canvas.pack(fill="x")
        self.thumb_frame = tk.Frame(self.thumb_canvas, bg=BG)
        self.thumb_canvas.create_window(0, 0, anchor="nw", window=self.thumb_frame)

    # =========================================================================
    # PAGE 2 — Move
    # =========================================================================
    def _build_page2(self):
        p = self.page2

        self.left2 = tk.Frame(p, bg=BG_PANEL, width=400)
        self.left2.pack(side="left", fill="y")
        self.left2.pack_propagate(False)

        hdr2 = tk.Frame(self.left2, bg=BG_CARD)
        hdr2.pack(fill="x")
        tk.Frame(hdr2, bg=SUCCESS, height=3).pack(fill="x")
        hdr2_inner = tk.Frame(hdr2, bg=BG_CARD, padx=18, pady=14)
        hdr2_inner.pack(fill="x")
        logo_row2 = tk.Frame(hdr2_inner, bg=BG_CARD)
        logo_row2.pack(anchor="w")
        tk.Label(logo_row2, text="▣", bg=BG_CARD, fg=SUCCESS,
                 font=tkfont.Font(family="Helvetica Neue", size=20)).pack(side="left", padx=(0, 8))
        word_col2 = tk.Frame(logo_row2, bg=BG_CARD)
        word_col2.pack(side="left")
        tk.Label(word_col2, text="Untitled Folder 47", bg=BG_CARD, fg=TEXT,
                 font=tkfont.Font(family="Helvetica Neue", size=17, weight="bold"),
                 anchor="w").pack(anchor="w")
        tk.Label(word_col2, text="photo organizer", bg=BG_CARD, fg=TEXT_DIM,
                 font=tkfont.Font(family="Helvetica Neue", size=9),
                 anchor="w").pack(anchor="w")

        step_fr = tk.Frame(self.left2, bg=BG_PANEL, padx=20, pady=12)
        step_fr.pack(fill="x")
        self._step_badge(step_fr, "1", "Rename", active=False).pack(side="left")
        tk.Label(step_fr, text="  →  ", bg=BG_PANEL, fg=TEXT_DIM,
                 font=self.f_body).pack(side="left")
        self._step_badge(step_fr, "2", "Move Sessions", active=True).pack(side="left")

        sum_fr = tk.Frame(self.left2, bg=BG_CARD, padx=18, pady=14)
        sum_fr.pack(fill="x")
        tk.Label(sum_fr, text="SESSIONS TO MOVE", font=self.f_label,
                 bg=BG_CARD, fg=TEXT_DIM).pack(anchor="w", pady=(0, 6))
        self.summary_inner = tk.Frame(sum_fr, bg=BG_CARD)
        self.summary_inner.pack(fill="x")

        dest_fr = tk.Frame(self.left2, bg=BG_PANEL, padx=18, pady=14)
        dest_fr.pack(fill="x")
        tk.Label(dest_fr, text="DESTINATION FOLDER", font=self.f_label,
                 bg=BG_PANEL, fg=TEXT_DIM).pack(anchor="w")
        self.dest_lbl = tk.Label(dest_fr, text="No destination selected",
                                 font=self.f_small, bg=BG_PANEL, fg=TEXT_DIM,
                                 wraplength=240, justify="left")
        self.dest_lbl.pack(anchor="w", pady=(4, 8))
        d = self._btn(dest_fr, "📂  Select Destination", self.select_destination,
                      bg=ACCENT, fg="#1a1a1f", active_bg="#d49200")
        d.config(font=self.f_title)
        d.pack(fill="x")

        # Status page2
        self.status2_fr = tk.Frame(self.left2, bg=BG_PANEL, padx=18, pady=8)
        self.status2_fr.pack(fill="x")
        self.status2_lbl = tk.Label(self.status2_fr, text="", font=self.f_small,
                                    bg=BG_PANEL, fg=TEXT_DIM,
                                    wraplength=240, justify="left")
        self.status2_lbl.pack(anchor="w")

        # Move action — pinned to the bottom
        act2 = tk.Frame(self.left2, bg=BG_PANEL, padx=18, pady=14)
        act2.pack(side="bottom", fill="x")
        self._btn(act2, "← Back to renaming", self._go_back,
                  bg=BG_CARD, fg=TEXT_DIM).pack(fill="x")
        tk.Frame(act2, bg=BG_PANEL, height=8).pack()
        self.move_btn = self._btn(act2, "→  Move All Sessions", self._confirm_move,
                                  bg=SUCCESS, fg="#111", active_bg="#3da06a")
        self.move_btn.config(font=self.f_title, state="disabled")
        self.move_btn.pack(fill="x", ipady=6)

        self.right2 = tk.Frame(p, bg=BG)
        self.right2.pack(side="right", fill="both", expand=True)

        top2 = tk.Frame(self.right2, bg=BG_PANEL, height=48)
        top2.pack(fill="x")
        top2.pack_propagate(False)
        tk.Label(top2, text="  Move sessions to destination", font=self.f_title,
                 bg=BG_PANEL, fg=TEXT, padx=20).pack(side="left", fill="y")

        schema_fr = tk.Frame(self.right2, bg=BG)
        schema_fr.pack(fill="both", expand=True, padx=30, pady=20)

        self.col_src = tk.Frame(schema_fr, bg=BG_CARD, relief="flat")
        self.col_src.pack(side="left", fill="both", expand=True)

        arrow_col = tk.Frame(schema_fr, bg=BG, width=60)
        arrow_col.pack(side="left", fill="y")
        arrow_col.pack_propagate(False)
        tk.Label(arrow_col, text="→", font=self.f_big, bg=BG, fg=ACCENT).place(
            relx=0.5, rely=0.4, anchor="center")

        self.col_dest = tk.Frame(schema_fr, bg=BG_CARD, relief="flat")
        self.col_dest.pack(side="left", fill="both", expand=True)

        tk.Label(self.col_src, text="Source", font=self.f_label,
                 bg=BG_CARD, fg=TEXT_DIM, anchor="w", padx=12, pady=6).pack(fill="x")
        tk.Frame(self.col_src, bg=THUMB_BOR, height=1).pack(fill="x")
        self.tree_inner = tk.Frame(self.col_src, bg=BG_CARD)
        self.tree_inner.pack(fill="both", expand=True, padx=4, pady=4)

        tk.Label(self.col_dest, text="Destination", font=self.f_label,
                 bg=BG_CARD, fg=TEXT_DIM, anchor="w", padx=12, pady=6).pack(fill="x")
        tk.Frame(self.col_dest, bg=THUMB_BOR, height=1).pack(fill="x")
        self.dest_tree_inner = tk.Frame(self.col_dest, bg=BG_CARD)
        self.dest_tree_inner.pack(fill="both", expand=True, padx=4, pady=4)

    # =========================================================================
    # Helpers
    # =========================================================================
    def _step_badge(self, parent, num, label, active=False):
        fr = tk.Frame(parent, bg=BG_PANEL)
        circle_bg = ACCENT if active else BG_CARD
        circle_fg = "#111" if active else TEXT_DIM
        tk.Label(fr, text=num, font=self.f_label, bg=circle_bg, fg=circle_fg,
                 width=2, relief="flat", padx=4, pady=2).pack(side="left")
        tk.Label(fr, text=f" {label}", font=self.f_small,
                 bg=BG_PANEL, fg=TEXT if active else TEXT_DIM).pack(side="left")
        return fr

    def _btn(self, parent, text, cmd, bg=BG_CARD, fg=TEXT, active_bg=None):
        if active_bg is None:
            active_bg = BG_PANEL
        return tk.Button(parent, text=text, command=cmd,
                         font=self.f_body, bg=bg, fg=fg,
                         activebackground=active_bg, activeforeground=fg,
                         relief="flat", bd=0, padx=12, pady=8, cursor="hand2")

    def _nav_btn(self, parent, text, cmd):
        return tk.Button(parent, text=text, command=cmd,
                         font=self.f_icon, bg=BG_PANEL, fg=TEXT_DIM,
                         activebackground=BG_CARD, activeforeground=ACCENT,
                         relief="flat", bd=0, padx=10, pady=4, cursor="hand2")

    def _bind_keys(self):
        self.root.bind("<Return>",    lambda e: self.validate_session())
        self.root.bind("<Left>",      lambda e: self._prev_image())
        self.root.bind("<Right>",     lambda e: self._next_image())
        self.root.bind("<Control-z>", lambda e: self.undo())

    # =========================================================================
    # Page navigation
    # =========================================================================
    def _go_to_page2(self):
        self._build_summary()
        self._build_tree()
        self.page2.lift()

    def _go_back(self):
        self.page1.lift()
        self.entry.focus()

    # =========================================================================
    # Async image display helpers (main thread only)
    # =========================================================================
    def _request_preview(self, path: str):
        self.image_label.config(image="")
        self.loading_lbl.place(relx=0.5, rely=0.5, anchor="center")
        self._pending_preview = path
        cached = self._cache.get(path, PREVIEW_SIZE)
        if cached:
            self._apply_preview(cached)
        else:
            self._load_queue.put((path, PREVIEW_SIZE))

    def _apply_preview(self, img: Image.Image):
        self.loading_lbl.place_forget()
        self.tk_preview = ImageTk.PhotoImage(img)
        self.image_label.config(image=self.tk_preview)

    def _request_thumb(self, idx: int, path: str):
        cached = self._cache.get(path, THUMB_SIZE)
        if cached:
            self._apply_thumb(idx, path, cached)
        else:
            self._pending_thumbs[idx] = path
            self._load_queue.put((path, THUMB_SIZE))

    def _apply_thumb(self, idx: int, path: str, img: Image.Image):
        children = self.thumb_frame.winfo_children()
        if idx < len(children):
            fr = children[idx]
            tk_img = ImageTk.PhotoImage(img)
            for w in fr.winfo_children():
                w.destroy()
            lbl = tk.Label(fr, image=tk_img, bg=BG, cursor="hand2")
            lbl.pack()
            lbl.bind("<Button-1>", lambda e, i=idx: self.select_image(i))
            fr._tk_img = tk_img  # prevent garbage collection

    # =========================================================================
    # Page 1 — Rename logic
    # =========================================================================
    def select_directory(self):
        path = filedialog.askdirectory()
        if not path:
            return
        if not _is_safe_source(path):
            messagebox.showerror("Unsafe folder",
                "You selected a system or home root folder.\n"
                "Please choose a specific photo subfolder instead.")
            return
        self.path = path
        self.folder_lbl.config(text=self.path, fg=TEXT)
        self._cache.clear()
        self.files = [
            f for f in os.listdir(self.path)
            if os.path.isfile(os.path.join(self.path, f))
            and os.path.splitext(f)[1].lower() in IMAGE_EXTS
        ]
        self.files.sort(key=lambda f: os.path.getmtime(os.path.join(self.path, f)))
        self.group_by_date()
        self.renamed_folders = []
        self.load_date()

    def group_by_date(self):
        self.groups = {}
        for f in self.files:
            fp   = os.path.join(self.path, f)
            date = time.strftime("%Y-%m-%d", time.gmtime(os.path.getmtime(fp)))
            self.groups.setdefault(date, []).append(f)
        self.dates      = sorted(self.groups.keys())
        self.date_index = 0

    def load_date(self):
        if not self.dates:
            return
        date = self.dates[self.date_index]
        self.current_files       = self.groups[date]
        self.current_image_index = 0
        self._update_progress()
        self.show_preview()
        self.show_thumbnails()
        self._update_preview_name()
        self._prefetch_current_group()

    def _prefetch_current_group(self):
        """Queue all thumbs + first preview so they're ready before user clicks."""
        for file in self.current_files[:MAX_THUMBS]:
            path = os.path.join(self.path, file)
            if self._cache.get(path, THUMB_SIZE) is None:
                self._load_queue.put((path, THUMB_SIZE))
        if self.current_files:
            path = os.path.join(self.path, self.current_files[0])
            if self._cache.get(path, PREVIEW_SIZE) is None:
                self._load_queue.put((path, PREVIEW_SIZE))

    def show_preview(self):
        if not self.current_files:
            return
        file = self.current_files[self.current_image_index]
        path = os.path.join(self.path, file)
        date = self.dates[self.date_index]
        self.date_badge.config(text=f"  {date}  —  {len(self.current_files)} photos")
        self.img_counter.config(text=f"{self.current_image_index+1}/{len(self.current_files)}")
        self._request_preview(path)

    def show_thumbnails(self):
        for w in self.thumb_frame.winfo_children():
            w.destroy()
        self._pending_thumbs.clear()
        for i, file in enumerate(self.current_files[:MAX_THUMBS]):
            path         = os.path.join(self.path, file)
            border_color = SEL_BOR if i == self.current_image_index else THUMB_BOR
            fr = tk.Frame(self.thumb_frame, bg=border_color, padx=2, pady=2)
            fr.pack(side="left", padx=5, pady=5)
            tk.Label(fr, text="…", bg=BG_CARD, fg=TEXT_DIM,
                     width=THUMB_SIZE[0]//8, height=THUMB_SIZE[1]//16).pack()
            self._request_thumb(i, path)

    def select_image(self, index):
        self.current_image_index = index
        self.show_preview()
        self._highlight_thumb(index)

    def _highlight_thumb(self, selected_idx):
        for i, fr in enumerate(self.thumb_frame.winfo_children()):
            fr.config(bg=SEL_BOR if i == selected_idx else THUMB_BOR)

    def _prev_image(self):
        if self.current_files:
            self.current_image_index = (self.current_image_index - 1) % len(self.current_files)
            self.show_preview()
            self._highlight_thumb(self.current_image_index)

    def _next_image(self):
        if self.current_files:
            self.current_image_index = (self.current_image_index + 1) % len(self.current_files)
            self.show_preview()
            self._highlight_thumb(self.current_image_index)

    def _update_preview_name(self):
        if not self.dates:
            return
        session = self.entry.get().strip()
        date    = self.dates[self.date_index]
        n       = len(self.current_files)
        if not session:
            self.preview_name_lbl.config(text="⚠  Enter a session name", fg=ERROR)
            self.preview_count_lbl.config(text="")
            self._clear_examples()
            return
        if not _is_valid_session_name(session):
            self.preview_name_lbl.config(
                text="⚠  Invalid name — use letters, digits, hyphens, spaces", fg=ERROR)
            self.preview_count_lbl.config(text="")
            self._clear_examples()
            return
        self.preview_name_lbl.config(text=f"{date}-{session}", fg=ACCENT)
        self.preview_count_lbl.config(
            text=f"{n} file{'s' if n > 1 else ''} will be renamed", fg=TEXT_DIM)
        self._show_examples(date, session)

    def _clear_examples(self):
        for w in self.example_fr.winfo_children():
            w.destroy()

    def _show_examples(self, date, session):
        self._clear_examples()
        tk.Label(self.example_fr, text="Examples:", font=self.f_label,
                 bg=BG_CARD, fg=TEXT_DIM).pack(anchor="w")
        for i, file in enumerate(self.current_files[:4]):
            _, ext   = os.path.splitext(file)
            new_name = f"{date}-{session}{ext}" if i == 0 else f"{date}-{session}-({i}){ext}"
            row = tk.Frame(self.example_fr, bg=BG_CARD)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=file, font=self.f_label, bg=BG_CARD,
                     fg=TEXT_DIM, width=20, anchor="w").pack(side="left")
            tk.Label(row, text=" → ", font=self.f_label, bg=BG_CARD,
                     fg=ACCENT2).pack(side="left")
            tk.Label(row, text=new_name, font=self.f_label, bg=BG_CARD,
                     fg=ACCENT, anchor="w").pack(side="left")
        if len(self.current_files) > 4:
            tk.Label(self.example_fr, text=f"  + {len(self.current_files)-4} more…",
                     font=self.f_label, bg=BG_CARD, fg=TEXT_DIM).pack(anchor="w")

    def _update_progress(self):
        if not self.dates:
            return
        total  = len(self.dates)
        done   = self.date_index
        pct    = done / total if total else 0
        self.progress_lbl.config(text=f"Group {done+1} / {total}  ({int(pct*100)}% done)")
        bar_w  = self.left.winfo_width() - 36
        fill_w = max(4, int(bar_w * pct)) if bar_w > 0 else int(230 * pct)
        self.pb_fill.config(width=fill_w)

    def _set_status(self, msg, color=TEXT_DIM):
        self.status_lbl.config(text=msg, fg=color)

    def validate_session(self):
        if not self.dates:
            return
        session = self.entry.get().strip()
        if not session:
            self._set_status("⚠  Please enter a session name", ERROR)
            self.entry.focus()
            return
        if not _is_valid_session_name(session):
            self._set_status("⚠  Invalid name.\nUse letters, digits, hyphens, spaces only.", ERROR)
            self.entry.focus()
            return

        date   = self.dates[self.date_index]
        files  = self.current_files
        folder = os.path.join(self.path, f"{date}-{session}")

        if os.path.isdir(folder) and os.listdir(folder):
            ok = messagebox.askyesno(
                "Folder already exists",
                f'"{os.path.basename(folder)}" already exists and is not empty.\n'
                "Files will be merged into it. Continue?")
            if not ok:
                return

        os.makedirs(folder, exist_ok=True)

        actions, errors = [], []
        for i, file in enumerate(files):
            old_path = os.path.join(self.path, file)
            if not os.path.isfile(old_path):
                errors.append(f"Missing: {file}")
                continue
            _, ext   = os.path.splitext(file)
            new_name = f"{date}-{session}{ext}" if i == 0 else f"{date}-{session}-({i}){ext}"
            new_path = os.path.join(folder, new_name)
            counter  = 1
            while os.path.exists(new_path):
                new_name = f"{date}-{session}-({i}-{counter}){ext}"
                new_path = os.path.join(folder, new_name)
                counter += 1
            shutil.move(old_path, new_path)
            actions.append((new_path, old_path))

        self.history.append(actions)
        self.renamed_folders.append(folder)
        self._cache.clear()

        n          = len(actions)
        status_msg = f"✓ {n} file{'s' if n>1 else ''} renamed\n→ {os.path.basename(folder)}"
        if errors:
            status_msg += f"\n⚠ {len(errors)} file(s) skipped (missing)"
        self._set_status(status_msg, SUCCESS if not errors else ACCENT2)

        self.date_index += 1
        self.entry.delete(0, tk.END)
        self._clear_examples()

        if self.date_index < len(self.dates):
            self.load_date()
        else:
            self._all_done()

    def _all_done(self):
        self._set_status(f"🎉 All {len(self.dates)} groups renamed!", SUCCESS)
        self.date_badge.config(text="  All sessions renamed ✓")
        self.image_label.config(image="")
        self.loading_lbl.place_forget()
        self.progress_lbl.config(text=f"Done — {len(self.dates)} sessions")
        self.pb_fill.config(width=self.left.winfo_width() - 36)
        for w in self.thumb_frame.winfo_children():
            w.destroy()

        self._done_overlay = tk.Frame(self.right, bg=BG)
        overlay = self._done_overlay
        overlay.place(relx=0.5, rely=0.40, anchor="center")
        tk.Label(overlay, text="✓",
                 font=tkfont.Font(family="Helvetica Neue", size=72),
                 bg=BG, fg=SUCCESS).pack()
        tk.Label(overlay,
                 text=f"{len(self.renamed_folders)} session{'s' if len(self.renamed_folders)>1 else ''} renamed",
                 font=self.f_big, bg=BG, fg=TEXT).pack(pady=(0, 4))
        tk.Label(overlay, text="Do you want to move them to a destination folder?",
                 font=self.f_body, bg=BG, fg=TEXT_DIM).pack(pady=(0, 24))
        tk.Button(overlay, text="→  Continue: choose destination",
                  command=self._go_to_page2, font=self.f_title,
                  bg=SUCCESS, fg="#111", activebackground="#3da06a",
                  relief="flat", bd=0, padx=28, pady=14, cursor="hand2").pack()
        tk.Label(overlay,
                 text="or close the app — the renamed folders are in the source directory",
                 font=self.f_label, bg=BG, fg=TEXT_DIM).pack(pady=(14, 0))

    def undo(self):
        if not self.history:
            self._set_status("Nothing to undo", TEXT_DIM)
            return
        actions = self.history.pop()
        if self.renamed_folders:
            self.renamed_folders.pop()
        for new_path, old_path in reversed(actions):
            if os.path.exists(new_path):
                shutil.move(new_path, old_path)
        self.date_index = max(0, self.date_index - 1)
        self._cache.clear()
        if hasattr(self, "_done_overlay") and self._done_overlay:
            self._done_overlay.destroy()
            self._done_overlay = None
        self.page1.lift()
        self.load_date()
        self._set_status("↩ Undo successful", TEXT_DIM)

    # =========================================================================
    # Page 2 — Move logic
    # =========================================================================
    def _build_summary(self):
        for w in self.summary_inner.winfo_children():
            w.destroy()
        for folder in self.renamed_folders:
            name = os.path.basename(folder)
            n    = (len([f for f in os.listdir(folder)
                         if os.path.isfile(os.path.join(folder, f))])
                    if os.path.isdir(folder) else 0)
            row = tk.Frame(self.summary_inner, bg=BG_CARD)
            row.pack(fill="x", pady=2)
            tk.Label(row, text="📁", bg=BG_CARD, fg=ACCENT,
                     font=self.f_small).pack(side="left", padx=(0, 4))
            tk.Label(row, text=name, bg=BG_CARD, fg=TEXT,
                     font=self.f_label, anchor="w", wraplength=170).pack(side="left")
            tk.Label(row, text=f"{n}f", bg=BG_CARD, fg=TEXT_DIM,
                     font=self.f_label).pack(side="right", padx=4)

    def _build_tree(self):
        for w in self.tree_inner.winfo_children():
            w.destroy()
        for w in self.dest_tree_inner.winfo_children():
            w.destroy()
        for folder in self.renamed_folders:
            name  = os.path.basename(folder)
            files = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
            fr = tk.Frame(self.tree_inner, bg=BG_CARD)
            fr.pack(fill="x", padx=8, pady=(8, 2))
            tk.Label(fr, text="📁 ", bg=BG_CARD, fg=ACCENT, font=self.f_body).pack(side="left")
            tk.Label(fr, text=name, bg=BG_CARD, fg=ACCENT, font=self.f_body).pack(side="left")
            for f in files[:5]:
                frow = tk.Frame(self.tree_inner, bg=BG_CARD)
                frow.pack(fill="x", padx=24, pady=1)
                tk.Label(frow, text="└ ", bg=BG_CARD, fg=TEXT_DIM, font=self.f_label).pack(side="left")
                tk.Label(frow, text=f, bg=BG_CARD, fg=TEXT, font=self.f_label).pack(side="left")
            if len(files) > 5:
                frow = tk.Frame(self.tree_inner, bg=BG_CARD)
                frow.pack(fill="x", padx=24, pady=1)
                tk.Label(frow, text=f"└ … +{len(files)-5} more",
                         bg=BG_CARD, fg=TEXT_DIM, font=self.f_label).pack(side="left")
            d_row = tk.Frame(self.dest_tree_inner, bg=BG_CARD)
            d_row.pack(fill="x", padx=8, pady=(8, 2))
            tk.Label(d_row, text="📁 ", bg=BG_CARD, fg=TEXT_DIM, font=self.f_body).pack(side="left")
            tk.Label(d_row, text=name, bg=BG_CARD, fg=TEXT_DIM, font=self.f_body).pack(side="left")
            tk.Label(d_row, text=" (pending)", bg=BG_CARD, fg=THUMB_BOR, font=self.f_label).pack(side="left")

    def _refresh_dest_tree(self, dest_root):
        for w in self.dest_tree_inner.winfo_children():
            w.destroy()
        tk.Label(self.dest_tree_inner, text=dest_root, font=self.f_label,
                 bg=BG_CARD, fg=BLUE, anchor="w", padx=8, pady=4,
                 wraplength=300, justify="left").pack(fill="x")
        tk.Frame(self.dest_tree_inner, bg=THUMB_BOR, height=1).pack(fill="x", padx=8)
        try:
            for entry in sorted(os.listdir(dest_root)):
                if os.path.isdir(os.path.join(dest_root, entry)):
                    row = tk.Frame(self.dest_tree_inner, bg=BG_CARD)
                    row.pack(fill="x", padx=8, pady=(6, 1))
                    tk.Label(row, text="📁 ", bg=BG_CARD, fg=SUCCESS, font=self.f_body).pack(side="left")
                    tk.Label(row, text=entry, bg=BG_CARD, fg=SUCCESS, font=self.f_body).pack(side="left")
        except Exception:
            pass

    def select_destination(self):
        dest = filedialog.askdirectory(title="Select destination folder")
        if not dest:
            return
        if self.path and not _is_safe_destination(self.path, dest):
            messagebox.showerror("Invalid destination",
                "The destination cannot be the same as, or inside, the source folder.\n"
                "Please choose a different location.")
            return
        if not _is_safe_source(dest):
            messagebox.showerror("Unsafe destination",
                "You selected a system or home root folder.\n"
                "Please choose a specific destination subfolder.")
            return
        self.dest_path = dest
        self.dest_lbl.config(text=dest, fg=TEXT)
        self.move_btn.config(state="normal")
        self.status2_lbl.config(
            text=f"{len(self.renamed_folders)} folder(s) ready to move", fg=TEXT_DIM)
        for w in self.dest_tree_inner.winfo_children():
            w.destroy()
        tk.Label(self.dest_tree_inner, text=dest, font=self.f_label,
                 bg=BG_CARD, fg=BLUE, anchor="w", padx=8, pady=4,
                 wraplength=300, justify="left").pack(fill="x")
        tk.Frame(self.dest_tree_inner, bg=THUMB_BOR, height=1).pack(fill="x", padx=8)
        for folder in self.renamed_folders:
            row = tk.Frame(self.dest_tree_inner, bg=BG_CARD)
            row.pack(fill="x", padx=8, pady=(6, 1))
            tk.Label(row, text="📁 ", bg=BG_CARD, fg=ACCENT, font=self.f_body).pack(side="left")
            tk.Label(row, text=os.path.basename(folder), bg=BG_CARD, fg=ACCENT,
                     font=self.f_body).pack(side="left")

    def _confirm_move(self):
        if not self.dest_path or not self.renamed_folders:
            return
        if self.path and not _is_safe_destination(self.path, self.dest_path):
            messagebox.showerror("Invalid destination",
                "The destination is inside the source folder. Aborting.")
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("Confirm move")
        dlg.resizable(False, True)
        dlg.minsize(520, 360)
        dlg.maxsize(520, 700)
        dlg.configure(bg=BG)
        dlg.grab_set()
        dlg.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width()  - 520) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - 360) // 2
        dlg.geometry(f"+{x}+{y}")
        tk.Frame(dlg, bg=ACCENT2, height=4).pack(fill="x")
        content = tk.Frame(dlg, bg=BG, padx=30, pady=22)
        content.pack(fill="both", expand=True)
        tk.Label(content, text="⚠  Confirm Move", font=self.f_title,
                 bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(content,
                 text=f"The following {len(self.renamed_folders)} folder(s) will be moved to:",
                 font=self.f_body, bg=BG, fg=TEXT_DIM).pack(anchor="w", pady=(10, 4))
        tk.Label(content, text=self.dest_path, font=self.f_mono,
                 bg=BG_CARD, fg=BLUE, padx=10, pady=7,
                 wraplength=440, justify="left").pack(fill="x")
        list_fr = tk.Frame(content, bg=BG_CARD, padx=10, pady=8)
        list_fr.pack(fill="x", pady=(10, 0))
        for folder in self.renamed_folders:
            tk.Label(list_fr, text=f"📁  {os.path.basename(folder)}", font=self.f_small,
                     bg=BG_CARD, fg=TEXT, anchor="w").pack(fill="x", pady=1)
        tk.Label(content, text="This cannot be undone.",
                 font=self.f_label, bg=BG, fg=ERROR).pack(anchor="w", pady=(12, 0))
        btn_row = tk.Frame(content, bg=BG)
        btn_row.pack(fill="x", pady=(16, 0))
        tk.Button(btn_row, text="Cancel", command=dlg.destroy,
                  font=self.f_body, bg=BG_CARD, fg=TEXT_DIM,
                  activebackground=BG_PANEL, relief="flat", bd=0,
                  padx=20, pady=8, cursor="hand2").pack(side="left")
        tk.Button(btn_row, text="Yes, Move All  →",
                  command=lambda: self._do_move(dlg),
                  font=self.f_title, bg=SUCCESS, fg="#111",
                  activebackground="#3da06a", relief="flat", bd=0,
                  padx=20, pady=8, cursor="hand2").pack(side="right")

    def _do_move(self, dlg):
        dlg.destroy()
        moved, errors = 0, []
        for folder in self.renamed_folders:
            if not os.path.isdir(folder):
                errors.append(f"Not found: {os.path.basename(folder)}")
                continue
            dest_folder = os.path.join(self.dest_path, os.path.basename(folder))
            if os.path.exists(dest_folder):
                base    = dest_folder + "_moved"
                counter = 2
                dest_folder = base
                while os.path.exists(dest_folder):
                    dest_folder = base + f"_{counter}"
                    counter += 1
            try:
                shutil.move(folder, dest_folder)
                moved += 1
            except Exception as ex:
                errors.append(f"{os.path.basename(folder)}: {ex}")

        if errors:
            self.status2_lbl.config(
                text=f"⚠ {moved} moved, {len(errors)} error(s):\n" + "\n".join(errors),
                fg=ERROR)
        else:
            self.status2_lbl.config(
                text=f"✓ {moved} session(s) moved\n→ {self.dest_path}", fg=SUCCESS)
            self.move_btn.config(state="disabled", text="✓  Done")
            self.renamed_folders = []
            self._build_summary()
            self._build_tree()
            self._refresh_dest_tree(self.dest_path)
            self._show_final_done()

    def _show_final_done(self):
        overlay = tk.Frame(self.right2, bg=BG)
        overlay.place(relx=0.5, rely=0.88, anchor="center")
        tk.Label(overlay, text="✓  All sessions moved successfully",
                 font=self.f_title, bg=BG, fg=SUCCESS).pack()


# ── MAIN ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    root = tk.Tk()
    app  = PhotoApp(root)
    root.mainloop()