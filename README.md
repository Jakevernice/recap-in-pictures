# recap-in-pictures

<img width="480" height="320" alt="recap" src="https://github.com/user-attachments/assets/8585fb56-2175-427e-8d6c-5d65af7ccf58" />


Generate an off-center recursive infinite zoom-out video reel from a folder of JPEG photos, complete with seamless looping, stop-motion cadence, optional 7-segment EXIF date stamps, film grain/color grading, and an interactive inset-position picker so nested frames never cover faces.

## Features

- **Recursive Off-Center Infinite Zoom-Out:** Each photo starts tucked inside the next photo and smoothly pulls back with alternating left/right and upper/lower camera motion (or centered pullback with `--centered`).
- **Seamless Loop or One-Shot:** Wraps the final photo cleanly back into the first photo by default, or holds on the final photo with `--no-loop`.
- **Interactive Position Picker (`--pick` / `--pick-only`):** Opens a local Tkinter preview window where you can click or drag the inset frame away from faces and subjects. Custom positions are saved to `.recap_positions.json` inside your photo directory.
- **Smart Chronological Sampling:** Extracts photo timestamps from EXIF (`DateTimeOriginal` / `DateTimeDigitized` / `DateTime`), `YYYYMMDD` filename patterns, or file modification times, and samples evenly across the timeline when `--limit` is set.
- **Analog Aesthetics:** Optional glowing orange 7-segment EXIF date stamp (`--date-stamp`), warm film color grade + grain (`--vintage`), and configurable stop-motion cadence (`--motion-fps`).

## Prerequisites

1. **Python 3.11+**
2. **Pillow >= 13.0.0**
3. **FFmpeg** on your `PATH` compiled with `libx264` support *(not required for `--dry-run` or `--pick-only`)*
4. **Tkinter** *(optional — only needed when using `--pick` or `--pick-only`; included by default with standard Python installers on Windows and macOS, or via `python3-tk` on Debian/Ubuntu)*

## Installation

### Linux / macOS

```bash
# Install FFmpeg (example: Ubuntu/Debian or Homebrew)
# sudo apt install ffmpeg python3-tk
# brew install ffmpeg

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Windows (PowerShell)

```powershell
# Install FFmpeg via winget (restart terminal afterward so PATH updates)
winget install Gyan.FFmpeg

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(You can also install the CLI entry point directly with `pip install .` to get the `recap-in-pictures` command.)*

## Usage

`input_dir` is required and must point to a directory containing `.jpg` / `.jpeg` images:

```bash
# Render a 12-photo seamless loop reel (writes recap_cinematic.mp4 inside input_dir by default)
python make_recap.py "/path/to/photos"

# Preview which photos will be selected without rendering
python make_recap.py "/path/to/photos" --dry-run

# Adjust inset positions interactively before rendering
python make_recap.py "/path/to/photos" --pick

# Add EXIF date stamps, vintage film look, and custom output path
python make_recap.py "/path/to/photos" --date-stamp --vintage -o my_recap.mp4

# Smooth 24fps full-vertical (9:16) reel using all photos in the folder
python make_recap.py "/path/to/photos" --limit 0 --frame-height 1920 --motion-fps 24
```

On Windows:

```powershell
python make_recap.py "C:\Users\YourName\Pictures\Trip" --pick --date-stamp
```

### Interactive Picker Controls (`--pick` / `--pick-only`)

- **Left-click / Drag:** Move the nested inset box anywhere on the host photo
- **`Enter` / `Space` / `Right Arrow`:** Save and advance to the next photo
- **`Left Arrow` / `Backspace`:** Go back to the previous photo
- **`R`:** Reset the current photo back to automatic anchor placement
- **`Esc` / `Q`:** Save custom positions to `.recap_positions.json` and exit without rendering

## CLI Options

| Argument | Default | Description |
| :--- | :--- | :--- |
| `input_dir` | *(Required)* | Directory containing `.jpg` / `.jpeg` photos |
| `-o`, `--output` | `<input_dir>/recap_cinematic.mp4` | Output MP4 path |
| `--limit` | `12` | Number of photos to include (`0` = all photos) |
| `--shuffle` | `False` | Shuffle photo order instead of sorting chronologically |
| `--seed` | `None` | Random seed when using `--shuffle` |
| `--sec-per-photo` | `1.125` | Seconds per photo zoom-out transition |
| `--ratio` | `0.24` | Nested photo scale ratio (`0.05` to `0.95`) |
| `--motion-fps` | `8.0` | Stop-motion cadence in FPS (set equal to `--fps` for smooth motion) |
| `--fps` | `24` | Output MP4 container frame rate |
| `--width` | `1080` | Output video canvas width in pixels |
| `--height` | `1920` | Output video canvas height in pixels |
| `--frame-height` | `720` | Inner photo height (`720` for 3:2 letterbox in 1080x1920; `1920` for full vertical) |
| `--centered` | `False` | Place nested photos dead-center instead of alternating off-center |
| `--vintage` | `False` | Apply warm film grade and heavier grain |
| `--date-stamp` | `False` | Overlay glowing orange 7-segment date stamp |
| `--no-loop` | `False` | Disable seamless wrap-around loop and hold on the final photo |
| `--pick` | `False` | Open interactive Tkinter window to place inset frames before rendering |
| `--pick-only` | `False` | Open interactive Tkinter window, save positions, and exit without rendering |
| `--ignore-saved-positions` | `False` | Ignore `.recap_positions.json` and use automatic placement |
| `--crf` | `18` | `libx264` CRF quality (lower = higher quality / larger file) |
| `--preset` | `slow` | `libx264` encoding speed/compression preset |
| `--dry-run` | `False` | Print selected photos with timestamps and exit |

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
