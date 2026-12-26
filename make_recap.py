#!/usr/bin/env python3
"""Generate an off-center infinite zoom-out seamless loop reel with interactive frame placement."""

import argparse
import io
import json
import random
import re
import subprocess
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

JPEG_EXTS = {".jpg", ".jpeg"}
POSITIONS_FILENAME = ".recap_positions.json"
EXIF_IFD_TAG = 0x8769
EXIF_DATETIME_ORIGINAL = 36867
EXIF_DATETIME_DIGITIZED = 36868
EXIF_DATETIME = 306

FILENAME_DT_RE = re.compile(r"(20\d{2})(\d{2})(\d{2})[_-]?(\d{2})?(\d{2})?(\d{2})?")

# Alternating off-center anchor boxes (normalized top-left x0, y0 for r ~= 0.24)
# Sweeps left <-> right and upper <-> lower for dynamic camera pullback motion
ANCHOR_PATTERN = [
    (0.08, 0.28),  # upper-left
    (0.68, 0.36),  # right-mid
    (0.09, 0.54),  # lower-left
    (0.64, 0.20),  # upper-right
    (0.08, 0.38),  # left-mid
    (0.67, 0.54),  # lower-right
    (0.13, 0.24),  # upper-left
    (0.68, 0.42),  # right-mid
    (0.11, 0.50),  # lower-left
    (0.65, 0.26),  # upper-right
]

SEGMENTS = {
    "0": "abcdef",
    "1": "bc",
    "2": "abdeg",
    "3": "abcdg",
    "4": "bcfg",
    "5": "acdfg",
    "6": "acdefg",
    "7": "abc",
    "8": "abcdefg",
    "9": "abcdfg",
}


def parse_exif_dt(value: str) -> datetime | None:
    if not isinstance(value, str):
        return None
    value = value.strip().strip("\x00")
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return None


def get_photo_timestamp(path: Path) -> tuple[datetime, str]:
    """Return (timestamp, source) using EXIF DateTimeOriginal, filename, or mtime."""
    try:
        with Image.open(path, formats=["JPEG"]) as img:
            exif = img.getexif()
            if exif:
                sub = exif.get_ifd(EXIF_IFD_TAG)
                for tag in (EXIF_DATETIME_ORIGINAL, EXIF_DATETIME_DIGITIZED):
                    dt = parse_exif_dt(sub.get(tag, ""))
                    if dt:
                        return dt, "exif"
                dt = parse_exif_dt(exif.get(EXIF_DATETIME, ""))
                if dt:
                    return dt, "exif"
    except Exception:
        pass

    m = FILENAME_DT_RE.search(path.name)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        try:
            return datetime(y, mo, d, hh, mm, ss), "filename"
        except ValueError:
            pass

    return datetime.fromtimestamp(path.stat().st_mtime), "mtime"


def collect_photos(
    input_dir: Path, shuffle: bool, limit: int, seed: int | None
) -> list[tuple[Path, datetime]]:
    files = [
        p for p in sorted(input_dir.iterdir())
        if p.is_file() and p.suffix.lower() in JPEG_EXTS
    ]
    if not files:
        raise SystemExit(f"No JPEG images found in: {input_dir}")

    items = [(p, get_photo_timestamp(p)[0]) for p in files]
    if shuffle:
        rng = random.Random(seed)
        rng.shuffle(items)
        if limit and 0 < limit < len(items):
            items = items[:limit]
        return items

    items.sort(key=lambda x: (x[1], x[0].name))
    if not limit or limit >= len(items):
        return items

    if limit == 1:
        return [items[0]]

    t_start = items[0][1].timestamp()
    t_end = items[-1][1].timestamp()
    if t_end <= t_start:
        idxs = [round(i * (len(items) - 1) / (limit - 1)) for i in range(limit)]
        return [items[i] for i in idxs]

    chosen_idxs: list[int] = []
    used: set[int] = set()
    for i in range(limit):
        target = t_start + (t_end - t_start) * (i / (limit - 1))
        best_idx = min(
            (idx for idx in range(len(items)) if idx not in used),
            key=lambda idx: abs(items[idx][1].timestamp() - target),
        )
        used.add(best_idx)
        chosen_idxs.append(best_idx)

    chosen_idxs.sort()
    return [items[i] for i in chosen_idxs]


def draw_7seg_char(
    draw: ImageDraw.ImageDraw,
    ch: str,
    x: float,
    y: float,
    w: float,
    h: float,
    t: float,
    color: tuple[int, int, int, int],
) -> float:
    if ch == " ":
        return w * 0.65
    if ch == "'":
        pts = [
            (x + w * 0.35, y),
            (x + w * 0.35 + t * 1.1, y),
            (x + w * 0.25 + t * 0.8, y + h * 0.28),
            (x + w * 0.25, y + h * 0.28),
        ]
        draw.polygon(pts, fill=color)
        return w * 0.62

    segs = SEGMENTS.get(ch, "")
    if not segs:
        return w * 0.65

    slant = 0.08 * h
    gap = t * 0.38
    half_h = h / 2.0

    def pt(px: float, py: float) -> tuple[float, float]:
        return (x + px + slant * (1.0 - py / h), y + py)

    def hbar(y_mid: float) -> None:
        r = t / 2.0
        x0, x1 = gap + r, w - gap - r
        draw.polygon(
            [
                pt(x0 - r * 0.6, y_mid),
                pt(x0, y_mid - r),
                pt(x1, y_mid - r),
                pt(x1 + r * 0.6, y_mid),
                pt(x1, y_mid + r),
                pt(x0, y_mid + r),
            ],
            fill=color,
        )

    def vbar(x_mid: float, y0: float, y1: float) -> None:
        r = t / 2.0
        ya, yb = y0 + gap + r, y1 - gap - r
        draw.polygon(
            [
                pt(x_mid, ya - r * 0.6),
                pt(x_mid + r, ya),
                pt(x_mid + r, yb),
                pt(x_mid, yb + r * 0.6),
                pt(x_mid - r, yb),
                pt(x_mid - r, ya),
            ],
            fill=color,
        )

    r = t / 2.0
    if "a" in segs:
        hbar(r)
    if "g" in segs:
        hbar(half_h)
    if "d" in segs:
        hbar(h - r)
    if "f" in segs:
        vbar(r, 0, half_h)
    if "b" in segs:
        vbar(w - r, 0, half_h)
    if "e" in segs:
        vbar(r, half_h, h)
    if "c" in segs:
        vbar(w - r, half_h, h)

    return w * 1.32


def apply_date_stamp(img: Image.Image, dt: datetime) -> Image.Image:
    w, h = img.size
    text = f"'{dt.strftime('%y')} {dt.strftime('%m')} {dt.strftime('%d')}"
    digit_h = w * 0.042
    digit_w = digit_h * 0.56
    thick = max(2.0, digit_h * 0.145)

    tmp = Image.new("RGBA", (1, 1))
    tmp_draw = ImageDraw.Draw(tmp)
    total_w = sum(
        draw_7seg_char(tmp_draw, ch, 0, 0, digit_w, digit_h, thick, (0, 0, 0, 0))
        for ch in text
    )

    start_x = w - w * 0.055 - total_w
    start_y = h - h * 0.07 - digit_h

    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)
    cx = start_x
    for ch in text:
        cx += draw_7seg_char(gdraw, ch, cx, start_y, digit_w, digit_h, thick * 1.25, (255, 68, 0, 230))
    glow_wide = glow_layer.filter(ImageFilter.GaussianBlur(radius=w * 0.008))
    glow_tight = glow_layer.filter(ImageFilter.GaussianBlur(radius=w * 0.0028))

    core_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(core_layer)
    cx = start_x
    for ch in text:
        cx += draw_7seg_char(cdraw, ch, cx, start_y, digit_w, digit_h, thick * 0.92, (255, 148, 38, 245))
    core_layer = core_layer.filter(ImageFilter.GaussianBlur(radius=max(0.6, w * 0.0007)))

    base_rgb = img.convert("RGB")
    glow_rgb = Image.new("RGB", (w, h), (0, 0, 0))
    glow_rgb.paste(glow_wide.convert("RGB"), mask=glow_wide.split()[3])
    blended = ImageChops.screen(base_rgb, glow_rgb)

    glow_rgb2 = Image.new("RGB", (w, h), (0, 0, 0))
    glow_rgb2.paste(glow_tight.convert("RGB"), mask=glow_tight.split()[3])
    blended = ImageChops.screen(blended, glow_rgb2)

    out = blended.convert("RGBA")
    out.alpha_composite(core_layer)
    return out.convert("RGB")


def crop_to_aspect(img: Image.Image, target_w: int, target_h: int) -> tuple[float, float, float, float]:
    target_aspect = target_w / target_h
    iw, ih = img.size
    cur_aspect = iw / ih
    if cur_aspect > target_aspect:
        new_w = ih * target_aspect
        left = (iw - new_w) / 2.0
        return (left, 0.0, left + new_w, float(ih))
    new_h = iw / target_aspect
    top = (ih - new_h) / 2.0
    return (0.0, top, float(iw), top + new_h)


def load_prepared(
    path: Path, dt: datetime, frame_w: int, frame_h: int, date_stamp: bool
) -> tuple[Image.Image, Image.Image]:
    """Return (hires_crop, base_1x) in exact frame_w:frame_h aspect ratio."""
    with Image.open(path, formats=["JPEG"]) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")

    crop_box = crop_to_aspect(img, frame_w, frame_h)
    target_aspect = frame_w / frame_h

    # Keep up to 3x output resolution so zoomed-in pullback stays razor sharp
    max_w, max_h = frame_w * 3, frame_h * 3
    crop_w = crop_box[2] - crop_box[0]
    if crop_w > max_w:
        hires = img.resize((max_w, max_h), resample=Image.Resampling.LANCZOS, box=crop_box)
    else:
        cw = max(frame_w, int(round(crop_w)))
        ch = max(frame_h, int(round(cw / target_aspect)))
        hires = img.resize((cw, ch), resample=Image.Resampling.LANCZOS, box=crop_box)

    if date_stamp:
        hires = apply_date_stamp(hires, dt)

    base_1x = hires.resize((frame_w, frame_h), resample=Image.Resampling.LANCZOS)
    return hires, base_1x


def load_preview_image(path: Path, disp_w: int, disp_h: int) -> Image.Image:
    """Fast EXIF-rotated crop for the interactive picker window."""
    with Image.open(path, formats=["JPEG"]) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
    crop_box = crop_to_aspect(img, disp_w, disp_h)
    return img.resize((disp_w, disp_h), resample=Image.Resampling.LANCZOS, box=crop_box)


def clamp_anchor(x0: float, y0: float, ratio: float, margin: float = 0.02) -> tuple[float, float]:
    max_pos = max(margin, 1.0 - ratio - margin)
    return (
        min(max(x0, margin), max_pos),
        min(max(y0, margin), max_pos),
    )


def auto_anchor_for_step(step_idx: int, ratio: float, centered: bool) -> tuple[float, float]:
    if centered:
        c = (1.0 - ratio) / 2.0
        return (c, c)
    ax, ay = ANCHOR_PATTERN[step_idx % len(ANCHOR_PATTERN)]
    return clamp_anchor(ax, ay, ratio, margin=0.06)


def load_saved_positions(pos_file: Path) -> dict[str, tuple[float, float]]:
    if not pos_file.is_file():
        return {}
    try:
        data = json.loads(pos_file.read_text(encoding="utf-8"))
        out: dict[str, tuple[float, float]] = {}
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, (list, tuple)) and len(v) == 2:
                    out[str(k)] = (float(v[0]), float(v[1]))
        return out
    except Exception:
        return {}


def save_positions(pos_file: Path, positions: dict[str, tuple[float, float]]) -> None:
    serializable = {k: [round(v[0], 4), round(v[1], 4)] for k, v in sorted(positions.items())}
    pos_file.write_text(json.dumps(serializable, indent=2) + "\n", encoding="utf-8")


def build_anchors(
    items: list[tuple[Path, datetime]],
    ratio: float,
    centered: bool,
    saved_positions: dict[str, tuple[float, float]],
) -> list[tuple[float, float]]:
    """Return normalized top-left (x0, y0) where photo k sits inside photo (k+1)%total."""
    total = len(items)
    anchors: list[tuple[float, float]] = []
    for k in range(total):
        host_name = items[(k + 1) % total][0].name
        if host_name in saved_positions:
            x0, y0 = clamp_anchor(saved_positions[host_name][0], saved_positions[host_name][1], ratio)
            anchors.append((x0, y0))
        else:
            anchors.append(auto_anchor_for_step(k, ratio, centered))
    return anchors


def run_interactive_picker(
    items: list[tuple[Path, datetime]],
    frame_w: int,
    frame_h: int,
    ratio: float,
    centered: bool,
    loop: bool,
    pos_file: Path,
    saved_positions: dict[str, tuple[float, float]],
    pick_only: bool,
) -> tuple[dict[str, tuple[float, float]], bool]:
    """
    Open a local Tk window showing each photo with its inset box pre-placed.
    Click or drag to move the box off faces; Enter/Space to accept & advance.
    Returns (updated_positions, should_render).
    """
    import tkinter as tk

    total = len(items)
    # In non-loop mode, Photo 0 never has a previous photo tucked inside it
    host_indices = list(range(total)) if loop else list(range(1, total))
    if not host_indices:
        return saved_positions, not pick_only

    # Fit preview cleanly inside 960x680 keeping exact frame aspect ratio
    max_w, max_h = 960, 680
    scale = min(max_w / frame_w, max_h / frame_h, 1.0)
    disp_w = max(200, int(round(frame_w * scale)))
    disp_h = max(200, int(round(frame_h * scale)))
    box_w = max(12, int(round(disp_w * ratio)))
    box_h = max(12, int(round(disp_h * ratio)))

    positions = dict(saved_positions)

    root = tk.Tk()
    root.title("Recap in Pictures — Inset Position Picker")
    root.configure(bg="#141414")
    root.resizable(False, False)

    @lru_cache(maxsize=32)
    def get_tk_bg(idx: int) -> tk.PhotoImage:
        img = load_preview_image(items[idx][0], disp_w, disp_h)
        buf = io.BytesIO()
        img.save(buf, format="PPM")
        return tk.PhotoImage(data=buf.getvalue())

    @lru_cache(maxsize=32)
    def get_tk_inset(idx: int) -> tk.PhotoImage:
        img = load_preview_image(items[idx][0], box_w, box_h)
        buf = io.BytesIO()
        img.save(buf, format="PPM")
        return tk.PhotoImage(data=buf.getvalue())

    state = {
        "pos_idx": 0,
        "should_render": False,
        "current_anchor": (0.0, 0.0),
        "is_custom": False,
        "bg_ref": None,
        "inset_ref": None,
    }

    # Top status bar
    top_frame = tk.Frame(root, bg="#141414", padx=14, pady=10)
    top_frame.pack(fill="x")

    title_lbl = tk.Label(
        top_frame,
        text="",
        fg="#F2F2F2",
        bg="#141414",
        font=("Sans", 11, "bold"),
        anchor="w",
    )
    title_lbl.pack(side="left", fill="x", expand=True)

    badge_lbl = tk.Label(
        top_frame,
        text="",
        fg="#111111",
        bg="#00E5FF",
        font=("Sans", 9, "bold"),
        padx=8,
        pady=2,
    )
    badge_lbl.pack(side="right")

    # Main photo canvas
    canvas = tk.Canvas(
        root,
        width=disp_w,
        height=disp_h,
        bg="#000000",
        highlightthickness=1,
        highlightbackground="#333333",
        cursor="fleur",
    )
    canvas.pack(padx=14)

    bg_item = canvas.create_image(0, 0, anchor="nw")
    inset_item = canvas.create_image(0, 0, anchor="nw")
    outer_rect = canvas.create_rectangle(0, 0, 1, 1, outline="#000000", width=5)
    inner_rect = canvas.create_rectangle(0, 0, 1, 1, outline="#00E5FF", width=3)

    # Hint + buttons bar
    hint_lbl = tk.Label(
        root,
        text="Click or drag anywhere on the photo to move the inset frame  •  Enter/Space: Next  •  R: Reset Auto  •  Esc: Save & Quit",
        fg="#AAAAAA",
        bg="#141414",
        font=("Sans", 9),
        pady=6,
    )
    hint_lbl.pack()

    btn_frame = tk.Frame(root, bg="#141414", padx=14, pady=10)
    btn_frame.pack(fill="x")

    def current_host_and_step() -> tuple[int, int]:
        m = host_indices[state["pos_idx"]]
        step_k = (m - 1) % total
        return m, step_k

    def update_box_graphics() -> None:
        x0, y0 = state["current_anchor"]
        ix = int(round(x0 * disp_w))
        iy = int(round(y0 * disp_h))
        canvas.coords(inset_item, ix, iy)
        canvas.coords(outer_rect, ix, iy, ix + box_w, iy + box_h)
        canvas.coords(inner_rect, ix, iy, ix + box_w, iy + box_h)
        color = "#FFB300" if state["is_custom"] else "#00E5FF"
        canvas.itemconfigure(inner_rect, outline=color)
        badge_lbl.configure(
            text="CUSTOM" if state["is_custom"] else "AUTO",
            bg=color,
        )

    def show_current() -> None:
        m, step_k = current_host_and_step()
        path, dt = items[m]
        host_name = path.name
        if host_name in positions:
            state["current_anchor"] = clamp_anchor(positions[host_name][0], positions[host_name][1], ratio)
            state["is_custom"] = True
        else:
            state["current_anchor"] = auto_anchor_for_step(step_k, ratio, centered)
            state["is_custom"] = False

        bg_photo = get_tk_bg(m)
        inset_photo = get_tk_inset(step_k)
        state["bg_ref"] = bg_photo
        state["inset_ref"] = inset_photo
        canvas.itemconfigure(bg_item, image=bg_photo)
        canvas.itemconfigure(inset_item, image=inset_photo)

        num = state["pos_idx"] + 1
        title_lbl.configure(
            text=f"Photo {num} / {len(host_indices)}  —  {host_name}  ({dt.strftime('%Y-%m-%d')})"
        )
        back_btn.configure(state="normal" if state["pos_idx"] > 0 else "disabled")
        is_last = state["pos_idx"] == len(host_indices) - 1
        if is_last:
            next_btn.configure(text="Save & Finish ✓" if pick_only else "Save & Render ✓")
        else:
            next_btn.configure(text="Accept / Next →")

        update_box_graphics()

    def move_to_pixel(mx: int, my: int) -> None:
        cx = mx / disp_w
        cy = my / disp_h
        x0, y0 = clamp_anchor(cx - ratio / 2.0, cy - ratio / 2.0, ratio)
        state["current_anchor"] = (x0, y0)
        state["is_custom"] = True
        m, _ = current_host_and_step()
        positions[items[m][0].name] = (x0, y0)
        save_positions(pos_file, positions)
        update_box_graphics()

    def on_click_or_drag(event) -> None:
        move_to_pixel(event.x, event.y)

    def on_reset(_event=None) -> None:
        m, step_k = current_host_and_step()
        positions.pop(items[m][0].name, None)
        save_positions(pos_file, positions)
        state["current_anchor"] = auto_anchor_for_step(step_k, ratio, centered)
        state["is_custom"] = False
        update_box_graphics()

    def on_back(_event=None) -> None:
        if state["pos_idx"] > 0:
            state["pos_idx"] -= 1
            show_current()

    def on_next(_event=None) -> None:
        save_positions(pos_file, positions)
        if state["pos_idx"] + 1 < len(host_indices):
            state["pos_idx"] += 1
            show_current()
        else:
            state["should_render"] = not pick_only
            root.destroy()

    def on_quit(_event=None) -> None:
        save_positions(pos_file, positions)
        state["should_render"] = False
        root.destroy()

    btn_style = {
        "bg": "#282828",
        "fg": "#F2F2F2",
        "activebackground": "#3C3C3C",
        "activeforeground": "#FFFFFF",
        "relief": "flat",
        "padx": 14,
        "pady": 6,
        "font": ("Sans", 10),
    }

    back_btn = tk.Button(btn_frame, text="← Back", command=on_back, **btn_style)
    back_btn.pack(side="left")

    reset_btn = tk.Button(btn_frame, text="Reset to Auto (R)", command=on_reset, **btn_style)
    reset_btn.pack(side="left", padx=(8, 0))

    quit_btn = tk.Button(btn_frame, text="Save & Quit", command=on_quit, **btn_style)
    quit_btn.pack(side="right", padx=(8, 0))

    next_btn = tk.Button(
        btn_frame,
        text="Accept / Next →",
        command=on_next,
        bg="#00B8D4",
        fg="#111111",
        activebackground="#00E5FF",
        activeforeground="#000000",
        relief="flat",
        padx=16,
        pady=6,
        font=("Sans", 10, "bold"),
    )
    next_btn.pack(side="right")

    canvas.bind("<Button-1>", on_click_or_drag)
    canvas.bind("<B1-Motion>", on_click_or_drag)
    root.bind("<Return>", on_next)
    root.bind("<space>", on_next)
    root.bind("<Right>", on_next)
    root.bind("<Left>", on_back)
    root.bind("<BackSpace>", on_back)
    root.bind("r", on_reset)
    root.bind("R", on_reset)
    root.bind("<Escape>", on_quit)
    root.bind("q", on_quit)
    root.bind("Q", on_quit)
    root.protocol("WM_DELETE_WINDOW", on_quit)

    show_current()
    root.mainloop()

    return positions, state["should_render"]


def render_offcenter_zoom_out(
    get_photo,
    anchors: list[tuple[float, float]],
    total: int,
    step_idx: int,
    t: float,
    ratio: float,
    frame_w: int,
    frame_h: int,
    loop: bool,
    max_depth: int = 5,
) -> Image.Image:
    """
    Seamless projective pan+zoom-out transition:
      - Camera starts locked onto photo `step_idx` tucked at anchors[step_idx] inside photo `step_idx+1`
      - Smoothly pulls back and pans out to reveal full photo `step_idx+1`
      - Previously tucked photos stay recursively anchored inside each photo's exact box
    """
    x0_k, y0_k = anchors[step_idx]
    w = ratio ** (1.0 - t)  # r -> 1.0
    vx0 = x0_k * (1.0 - w) / (1.0 - ratio)
    vy0 = y0_k * (1.0 - w) / (1.0 - ratio)

    next_idx = (step_idx + 1) % total if loop else min(step_idx + 1, total - 1)
    hires_bg, _ = get_photo(next_idx)
    sw, sh = hires_bg.size
    crop_box = (vx0 * sw, vy0 * sh, (vx0 + w) * sw, (vy0 + w) * sh)
    frame_canvas = hires_bg.resize(
        (frame_w, frame_h),
        resample=Image.Resampling.BICUBIC,
        box=crop_box,
    )

    fx = ((x0_k - vx0) / w) * frame_w
    fy = ((y0_k - vy0) / w) * frame_h
    fw = (ratio / w) * frame_w
    fh = (ratio / w) * frame_h

    for depth in range(0, max_depth + 1):
        idx = step_idx - depth
        if idx < 0:
            if loop:
                idx %= total
            else:
                break

        if depth > 0:
            ax, ay = anchors[idx]
            fx = fx + ax * fw
            fy = fy + ay * fh
            fw = fw * ratio
            fh = fh * ratio

        if fw < 2.0 or fh < 2.0:
            break

        rw = max(2, int(round(fw)))
        rh = max(2, int(round(fh)))
        ix = int(round(fx))
        iy = int(round(fy))

        _, base_1x = get_photo(idx)
        if depth == 0 and rw >= frame_w and rh >= frame_h and ix <= 0 and iy <= 0:
            frame_canvas = base_1x.copy()
        else:
            layer = base_1x.resize((rw, rh), resample=Image.Resampling.BICUBIC)
            frame_canvas.paste(layer, (ix, iy))

    return frame_canvas


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create an off-center infinite zoom-out seamless loop reel."
    )
    parser.add_argument(
        "input_dir",
        help="Directory containing JPEG photos",
    )
    parser.add_argument("-o", "--output", default=None, help="Output MP4 path")
    parser.add_argument("--limit", type=int, default=12, help="Number of photos (default 12; 0 = all)")
    parser.add_argument("--shuffle", action="store_true", help="Shuffle photo order")
    parser.add_argument("--seed", type=int, default=None, help="Random seed when using --shuffle")
    parser.add_argument("--sec-per-photo", type=float, default=1.125, help="Seconds per photo zoom-out (default 1.125)")
    parser.add_argument("--ratio", type=float, default=0.24, help="Nested photo scale ratio (default 0.24)")
    parser.add_argument(
        "--motion-fps",
        type=float,
        default=8.0,
        help="Choppy stop-motion cadence in FPS (default 8; set equal to --fps for smooth motion)",
    )
    parser.add_argument("--fps", type=int, default=24, help="Output video container FPS (default 24)")
    parser.add_argument("--width", type=int, default=1080, help="Canvas width (default 1080)")
    parser.add_argument("--height", type=int, default=1920, help="Canvas height (default 1920)")
    parser.add_argument(
        "--frame-height",
        type=int,
        default=720,
        help="Inner photo frame height in pixels (default 720 for 3:2 cinema letterbox; 1920 for full vertical)",
    )
    parser.add_argument("--centered", action="store_true", help="Keep nested photos dead-center instead of off-center")
    parser.add_argument("--vintage", action="store_true", help="Add warm 2016 film grade + heavier grain")
    parser.add_argument("--date-stamp", action="store_true", help="Add glowing orange 7-segment EXIF date stamp")
    parser.add_argument("--no-loop", action="store_true", help="Disable seamless loop wrap-around")
    parser.add_argument(
        "--pick",
        action="store_true",
        help="Open a local click-to-place window to adjust inset positions before rendering",
    )
    parser.add_argument(
        "--pick-only",
        action="store_true",
        help="Open the local click-to-place window and save positions without rendering yet",
    )
    parser.add_argument(
        "--ignore-saved-positions",
        action="store_true",
        help="Ignore any saved .recap_positions.json and use pure auto placement",
    )
    parser.add_argument("--crf", type=int, default=18, help="x264 CRF quality (default 18)")
    parser.add_argument("--preset", default="slow", help="x264 preset (default slow)")
    parser.add_argument("--dry-run", action="store_true", help="Print selected photos and exit")
    args = parser.parse_args()
    if not (0.05 <= args.ratio <= 0.95):
        parser.error("--ratio must be between 0.05 and 0.95")

    input_dir = Path(args.input_dir)
    if not input_dir.is_dir():
        raise SystemExit(f"Directory not found: {input_dir}")

    items = collect_photos(input_dir, args.shuffle, args.limit, args.seed)
    total = len(items)
    print(f"Selected {total} photos from {input_dir}:")
    for i, (p, dt) in enumerate(items, 1):
        print(f"  {i:3d}. [{dt.strftime('%Y-%m-%d %H:%M:%S')}] {p.name}")

    if args.dry_run:
        return

    loop = not args.no_loop
    frame_w = args.width
    frame_h = min(args.height, max(2, (args.frame_height // 2) * 2))
    pad_y = (args.height - frame_h) // 2

    pos_file = input_dir / POSITIONS_FILENAME
    saved_positions = {} if args.ignore_saved_positions else load_saved_positions(pos_file)

    if args.pick or args.pick_only:
        print(f"\nOpening local position picker (saving to {pos_file})...", flush=True)
        saved_positions, should_render = run_interactive_picker(
            items=items,
            frame_w=frame_w,
            frame_h=frame_h,
            ratio=args.ratio,
            centered=args.centered,
            loop=loop,
            pos_file=pos_file,
            saved_positions=saved_positions,
            pick_only=args.pick_only,
        )
        print(f"Saved {len(saved_positions)} custom position(s) to {pos_file}.")
        if not should_render:
            print("Picker closed without rendering. Run again without --pick to render using saved positions.")
            return
    elif saved_positions:
        matched = sum(1 for p, _ in items if p.name in saved_positions)
        if matched:
            print(f"Loaded {matched} saved custom position(s) from {pos_file}.")

    if args.output:
        out_path = Path(args.output)
        if not out_path.is_absolute() and len(out_path.parts) == 1:
            out_path = input_dir / out_path
    else:
        out_path = input_dir / "recap_cinematic.mp4"
    if not out_path.parent.is_dir():
        raise SystemExit(f"Output directory not found: {out_path.parent}")
    motion_fps = min(args.motion_fps, float(args.fps)) if args.motion_fps > 0 else float(args.fps)
    frames_per_step = max(2, round(motion_fps * args.sec_per_photo))
    steps = total if loop else max(1, total - 1)
    extra_end_frames = 0 if loop else max(1, round(motion_fps * 0.5))
    total_frames = steps * frames_per_step + extra_end_frames
    duration = total_frames / motion_fps

    anchors = build_anchors(items, args.ratio, args.centered, saved_positions)

    @lru_cache(maxsize=16)
    def get_photo(idx: int) -> tuple[Image.Image, Image.Image]:
        p, dt = items[idx]
        return load_prepared(p, dt, frame_w, frame_h, args.date_stamp)

    print(
        f"\nRendering {total_frames} stop-motion frames ({duration:.2f}s @ {motion_fps:g}fps motion / {args.fps}fps out, "
        f"{frame_w}x{frame_h} in {args.width}x{args.height}, "
        f"{'seamless loop' if loop else 'one-shot'}) -> {out_path}",
        flush=True,
    )

    vf_parts = []
    if args.vintage:
        vf_parts.extend([
            "curves=master='0/0.035 0.5/0.52 1/0.98':red='0/0.02 0.5/0.53 1/1':blue='0/0.055 0.5/0.46 1/0.91'",
            "eq=contrast=1.05:brightness=0.01:saturation=0.86",
            "colorbalance=rs=0.06:gs=0.02:bs=-0.05:rh=0.08:gh=0.03:bh=-0.07",
            "noise=alls=14:allf=t+u",
        ])
    else:
        vf_parts.extend([
            "eq=contrast=1.04:saturation=0.96",
            "noise=alls=4:allf=t+u",
        ])

    if pad_y > 0:
        vf_parts.append(f"pad={args.width}:{args.height}:0:{pad_y}:black")
    if motion_fps < args.fps:
        vf_parts.append(f"fps={args.fps}")
    vf_parts.append("format=yuv420p")
    vf = ",".join(vf_parts)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{frame_w}x{frame_h}",
        "-r", f"{motion_fps:g}",
        "-i", "-",
        "-vf", vf,
        "-c:v", "libx264",
        "-crf", str(args.crf),
        "-preset", args.preset,
        "-movflags", "+faststart",
        str(out_path.resolve()),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    rendered = 0
    try:
        for k in range(steps):
            for f in range(frames_per_step):
                t = f / frames_per_step
                frame = render_offcenter_zoom_out(
                    get_photo,
                    anchors,
                    total,
                    k,
                    t,
                    args.ratio,
                    frame_w,
                    frame_h,
                    loop=loop,
                )
                proc.stdin.write(frame.tobytes())
                rendered += 1
            if (k + 1) % 3 == 0 or (k + 1) == steps:
                print(
                    f"  Progress: {rendered}/{total_frames} frames ({100 * rendered / total_frames:.0f}%)",
                    flush=True,
                )

        # In --no-loop mode, land cleanly on the final photo and hold briefly
        if extra_end_frames > 0:
            final_frame = render_offcenter_zoom_out(
                get_photo,
                anchors,
                total,
                steps - 1,
                1.0,
                args.ratio,
                frame_w,
                frame_h,
                loop=False,
            )
            raw_final = final_frame.tobytes()
            for _ in range(extra_end_frames):
                proc.stdin.write(raw_final)
                rendered += 1

        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise SystemExit(f"ffmpeg exited with code {ret}")
    except BaseException:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        proc.kill()
        proc.wait()
        raise

    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Done! Wrote {out_path} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
