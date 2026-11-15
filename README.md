# amigainfo

A Python library for loading, saving and converting Amiga `.info` icon files.

Supports five generations of the format:

* 🗺️ **Classic** (OS 1.x-3.1) — planar bitmap icons
* 🖼️ **NewIcons** — higher colour icons encoded in ToolTypes strings
* 🪟 **GlowIcons / ColorIcons** (OS 3.5+) — IFF FORM ICON with RLE compression
* 📷 **ARGB** (OS4) — 32-bit icons with zlib-compressed ARGB data
* 🖼️ **PowerIcons** (OS4) — two concatenated PNG files with metadata in an `icOn` chunk

## Links

* [🏠 home](https://bitplane.net/dev/python/amigainfo)
  * [💬 blog post](https://bitplane.net/log/2026/03/amigainfo)
* [📚 pydoc](https://bitplane.net/dev/python/amigainfo/pydoc)
* [🐍 pypi](https://pypi.org/project/amigainfo)
* [🐱 github](https://github.com/bitplane/amigainfo)

## Install

```
pip install amigainfo
```

## Library usage

```python
from amigainfo import load, save, to_image

# Load and render the best available image
obj = load(open("MyApp.info", "rb").read())
img = to_image(obj)
img.save("MyApp.png")

# Access metadata
print(obj.type)          # IconType.TOOL
print(obj.default_tool)  # "SYS:Utilities/MultiView"
print(obj.tooltypes)     # ["PUBSCREEN=Workbench", ...]

# Modify and save back
obj.default_tool = "SYS:Utilities/NewTool"
obj.tooltypes.append("DONOTWAIT")
open("MyApp.info", "wb").write(save(obj))

# Render a specific format or state
from amigainfo import classic_to_image, WB_1X

img = classic_to_image(obj.classic.normal, palette=WB_1X)
img = classic_to_image(obj.classic.normal, palette=WB_1X, indexed=True)  # "P" mode
img = to_image(obj, selected=True)
```

Create a classic icon from images:

```python
from PIL import Image
from amigainfo import IconType, WB_1X, image_to_classic, new_disk_object, save, set_classic_images

obj = new_disk_object(IconType.TOOL, palette=WB_1X)  # user_data=0: an OS 1.x icon
normal = image_to_classic(Image.open("normal.png"), WB_1X)
selected = image_to_classic(Image.open("selected.png"), WB_1X)
set_classic_images(obj, normal, selected)  # sizes the gadget, sets highlight flags
obj.default_tool = "SYS:Utilities/MultiView"
open("MyApp.info", "wb").write(save(obj))
```

`image_to_classic` treats transparent pixels as colour 0 and requires every
other pixel to be a palette colour. It raises `PaletteError` otherwise, or
snaps to the nearest colour with `force=True`. An indexed image whose palette
starts with the Workbench palette has its indices used directly.

## CLI

Inspect `.info` files (default):

```bash
# Human-readable summary (default action)
amigainfo icon.info

# Multiple files
amigainfo *.info

# JSON metadata
amigainfo --json icon.info
```

Convert to PNG with `-o`:

```bash
# Convert to PNG (picks the best available image format)
amigainfo -o icon.png icon.info

# Batch convert to a directory
amigainfo -o output_dir/ *.info

# Use the selected (highlighted) icon state
amigainfo -o icon.png --selected icon.info

# Extract a specific format layer
amigainfo -o icon.png --format classic icon.info
amigainfo -o icon.png --format newicon icon.info
amigainfo -o icon.png --format coloricon icon.info
amigainfo -o icon.png --format argb icon.info
amigainfo -o icon.png --format png icon.info

# Override the palette for classic icons
amigainfo -o icon.png --format classic --palette wb1x icon.info
```

Classic icons are written as indexed PNGs with the Workbench palette and
colour 0 transparent, so a paint program keeps the palette and the image can
go straight back into an icon.

Create a classic icon from an image (any input that isn't a `.info`):

```bash
amigainfo -o MyApp.info --palette wb1x --type tool \
    --default-tool SYS:Utilities/MultiView --tooltype DONOTWAIT --stack 8192 \
    normal.png --selected-image selected.png
```

Every pixel must be a colour from the palette (or transparent, for colour 0).
Otherwise it fails and reports where; `--force` snaps to the nearest colour.
`--palette` also sets the icon's OS version: `wb1x` makes an OS 1.x icon,
`wb2x` (the default) an OS 2.x+ one.

Edit an existing icon. `-o` can be the input file to edit it in place:

```bash
# Replace the classic images, keeping everything else
amigainfo -o MyApp.info --image edited.png --selected-image edited_sel.png MyApp.info

# Drop the selected image; Workbench inverts the colours instead
amigainfo -o MyApp.info --no-selected-image MyApp.info

# Metadata
amigainfo -o MyApp.info --type project --default-tool SYS:C/Ed --stack 16384 MyApp.info
amigainfo -o MyApp.info --default-tool "" MyApp.info   # remove it

# ToolTypes: --tooltype replaces an entry with the same KEY= or appends
amigainfo -o MyApp.info --tooltype PUBSCREEN=Workbench --remove-tooltype DONOTWAIT MyApp.info
amigainfo -o MyApp.info --clear-tooltypes --tooltype CX_PRIORITY=0 MyApp.info
```

NewIcon image data in the ToolTypes is kept through ToolType edits. If the
icon also has NewIcon, GlowIcon, ARGB or PNG images, Workbench shows those
instead of the classic one; `--strip-newer` removes them.

## Pillow plugin

`import amigainfo` registers a Pillow plugin, so you can open `.info` files
directly:

```python
from PIL import Image
import amigainfo

img = Image.open("icon.info")
img.save("icon.png")

# Multi-frame: all generations × states, best first
for i in range(img.n_frames):
    img.seek(i)
    img.save(f"frame_{i}.png")

# Full DiskObject metadata is available
obj = img.info["disk_object"]
print(obj.tooltypes)
```

## Format overview

Amiga `.info` files are icon files used by AmigaOS Workbench. The format evolved
over several OS generations, with each new format layered on top of the previous
for backward compatibility.

Every standard `.info` file starts with a DiskObject header (`0xE310` magic)
containing a Gadget structure, icon metadata (type, position, tooltypes, default
tool), and planar bitmap image data. Later formats append additional image data:

| Format | Era | Image type | Palette |
|--------|-----|-----------|---------|
| Classic | OS 1.x-3.1 | Planar bitmaps (1-8 bitplanes) | System Workbench palette |
| NewIcons | Mid-90s | Chunky pixels encoded in ToolTypes | Embedded in data |
| GlowIcons | OS 3.5+ | RLE-compressed indexed colour (IFF) | Embedded in data |
| ARGB | OS 4 | zlib-compressed 32-bit ARGB | Full colour |
| PowerIcons | OS 4 | Two concatenated PNGs | Full colour |

PowerIconss icons are a separate format — the file starts with PNG magic (`0x89504E47`)
instead of `0xE310`. Two complete PNG images are concatenated back-to-back
(normal + selected state), and icon metadata is stored in a custom `icOn` PNG
chunk in the first image.

Each file can contain up to two images: normal and selected states.

## Data model

The `load()` function returns a `DiskObject` with all parsed data accessible.
The `save()` function serializes it back to `.info` bytes:

```
DiskObject
├── magic, version, type
├── gadget (Gadget: dimensions, flags, user_data)
├── default_tool, tool_window, tooltypes
├── current_x, current_y, stack_size
├── drawer_data (DrawerData: window state, OS2+ display flags)
├── classic (ClassicImages: normal/selected planar bitmaps)
├── newicon (NewIconImages: normal/selected palette+pixels)
├── coloricon (ColorIconImages: FACE chunk + normal/selected IMAG)
├── argb (ARGBImages: normal/selected 32-bit image data)
└── png (PNGImages: normal/selected raw PNG bytes)
```

## Default palettes

Classic icons don't store palette data, they rely on the system Workbench
palette. Two palettes are included:

- `WB_1X` — OS 1.x, 4 colours (blue, white, black, orange)
- `WB_2X` — OS 2.x/3.x, 8 colours (the standard Workbench palette)

The default is `WB_2X`. The `to_image()` function auto-selects based on
`gadget.user_data` (OS 2.x+ icons set this to 1).

## License

WTFPL: do whatever you want, but don't blame me if it unplumps your gf's pillow.
