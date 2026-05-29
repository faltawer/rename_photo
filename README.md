# Untitled Folder 47 📸

A fast, desktop photo session organizer built with **Python + Tkinter**.
It groups photos by date, previews RAW/images instantly, renames sessions cleanly, and optionally moves completed folders into a destination archive.

Designed for photographers who dump chaotic SD card folders and want a fast manual culling + organization workflow.
![img.png](documentation/img.png)

<div style="display:flex; gap:10px; justify-content:center;">

  <div style="text-align:center; width:48%;">
    <div><strong>Before</strong></div>
    <img src="documentation/initial.png" width="100%">
  </div>

  <div style="text-align:center; width:48%;">
    <div><strong>After</strong></div>
    <img src="documentation/after.png" width="100%">
  </div>

</div>

## Features

### Smart Date Grouping

Automatically groups photos by modification date.

```txt
2026-05-21
2026-05-22
2026-05-23
```

Each group becomes a renameable “session”.

---

### Live Preview System

* Large image preview
* Thumbnail strip
* Keyboard navigation
* Async image loading
* RAW support

Supported formats include:

* JPG / PNG / TIFF
* WEBP / BMP / GIF
* CR2 / CR3
* NEF / ARW
* DNG / RAF
* RW2 / ORF / PEF / SRW
* HEIC / HEIF / AVIF

---

### RAW File Support

Uses:

* `rawpy`
* `Pillow`

RAW files load thumbnails first for speed, then fall back to full decode when needed.

---

### Clean Session Renaming

Example:

```txt
2026-05-24-Paris Fashion Week
2026-05-24-Paris Fashion Week-(1)
2026-05-24-Paris Fashion Week-(2)
```

Automatically avoids filename collisions.

---

### Undo System

Mistake while renaming?

```txt
CTRL + Z
```

Restores previous filenames and folder structure.

---

### Move Workflow

After renaming sessions:

```txt
Source Folder
    ↓
Destination Archive
```

The app safely moves organized folders into another location.

Collision-safe destination naming included.

---

### Safety Protections

Prevents:

* Moving into system folders
* Recursive destination paths
* Invalid session names
* Dangerous root selections

---

# UI Preview

Dark modern interface inspired by lightweight creative tools.

### Includes

* Accent-color workflow
* Status banners
* Progress bar
* Thumbnail navigation
* Session preview cards
* Confirmation dialogs

---

# Installation

## 1. Clone Repository

```bash
git clone https://github.com/yourusername/untitled-folder-47.git
cd untitled-folder-47
```

---

## 2. Install Dependencies

```bash
pip install pillow rawpy
```

---

## 3. Run

```bash
python main.py
```

---

# Dependencies

| Package | Purpose            |
| ------- | ------------------ |
| Pillow  | Image processing   |
| rawpy   | RAW photo decoding |
| tkinter | Desktop GUI        |

---

# Project Structure

```txt
project/
│
├── main.py
├── lumina.ico
└── README.md
```

---

# Keyboard Shortcuts

| Shortcut | Action           |
| -------- | ---------------- |
| ← / →    | Navigate photos  |
| Enter    | Validate session |
| CTRL + Z | Undo last rename |

---

# Workflow Example

## 1. Select Source Folder

```txt
DCIM/
```

## 2. Review Daily Groups

```txt
2026-05-24 → 143 photos
```

## 3. Enter Session Name

```txt
Paris Street Shoot
```

## 4. Rename

Generated folder:

```txt
2026-05-24-Paris Street Shoot/
```

## 5. Move to Archive

```txt
Photos/2026/May/
```

---

# Technical Notes

### Async Image Pipeline

Image loading runs in a background thread to keep the UI responsive.

### Thread-Safe Cache

Custom in-memory cache avoids repeated decoding.

### Collision Handling

Destination folders and filenames are automatically deduplicated.

---

# Future Improvements

* Make an app !

---

# License

MIT License

---

# Author

Built for photographers who hate sorting folders manually.
