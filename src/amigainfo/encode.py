"""Build and edit Amiga .info icons from Pillow Images.

The inverse of :mod:`amigainfo.render` for classic planar icons, plus helpers
for creating a new DiskObject and editing its ToolTypes.
"""

from __future__ import annotations

from PIL import Image

from .enums import GadgetActivation, GadgetFlag, IconType
from .models import ClassicImage, ClassicImages, DiskObject, DrawerData, Gadget, ImageHeader
from .palettes import DEFAULT, WB_1X

# Workbench places icons with this position automatically (NO_ICON_POSITION).
NO_ICON_POSITION = -0x80000000

# NewIcons keep their image data after this sentinel line in the ToolTypes.
NEWICON_SENTINEL = "*** DON'T EDIT THE FOLLOWING LINES!! ***"

_DRAWER_TYPES = (IconType.DISK, IconType.DRAWER, IconType.GARBAGE)


class PaletteError(ValueError):
    """Raised when an image uses colours that are not in the target palette."""

    def __init__(self, count: int, first: tuple[int, int], colour: tuple[int, int, int]):
        self.count = count
        self.first = first
        self.colour = colour
        x, y = first
        r, g, b = colour
        super().__init__(f"{count} pixel(s) not in the palette, first at ({x}, {y}) colour #{r:02x}{g:02x}{b:02x}")


def _nearest(rgb: tuple[int, int, int], palette) -> int:
    r, g, b = rgb
    return min(
        range(len(palette)),
        key=lambda i: (palette[i][0] - r) ** 2 + (palette[i][1] - g) ** 2 + (palette[i][2] - b) ** 2,
    )


def _indices_from_palette_image(img: Image.Image, palette) -> list[int] | None:
    """Use a "P" image's indices directly if its palette starts with ours.

    This makes a round trip through :func:`classic_to_image` with
    ``indexed=True`` lossless, even for indices beyond the palette.
    """
    if img.mode != "P":
        return None
    raw = img.getpalette() or []
    ours = [c for rgb in palette for c in rgb]
    if raw[: len(ours)] != ours:
        return None
    return list(img.tobytes())


def _indices_from_colours(img: Image.Image, palette, force: bool) -> list[int]:
    """Map each pixel to a palette index by colour. Transparent pixels are 0."""
    lookup = {tuple(rgb): i for i, rgb in reversed(list(enumerate(palette)))}
    width = img.width
    indices = []
    bad = 0
    first = None
    rgba = img.convert("RGBA").tobytes()
    for pos in range(len(rgba) // 4):
        r, g, b, a = rgba[pos * 4 : pos * 4 + 4]
        if a < 128:
            indices.append(0)
            continue
        index = lookup.get((r, g, b))
        if index is None:
            if force:
                index = lookup[(r, g, b)] = _nearest((r, g, b), palette)
            else:
                bad += 1
                if first is None:
                    first = ((pos % width, pos // width), (r, g, b))
                index = 0
        indices.append(index)
    if bad:
        raise PaletteError(bad, *first)
    return indices


def image_to_classic(
    img: Image.Image,
    palette=None,
    depth: int | None = None,
    force: bool = False,
) -> ClassicImage:
    """Encode a Pillow Image as a classic planar icon image.

    Transparent pixels (alpha < 128) become colour 0, the Workbench background.
    Other pixels must exactly match a palette colour, unless ``force`` is set,
    in which case they are snapped to the nearest one.

    A palette ("P") image whose palette starts with ``palette`` has its indices
    used as they are, so an indexed PNG from :func:`classic_to_image` comes
    back unchanged.

    Args:
        img: The image to encode.
        palette: The Workbench palette to match against. Defaults to WB 2.x.
        depth: Number of bitplanes. Defaults to the fewest that hold the
            highest colour index used, as Workbench icons do.
        force: Snap colours that are not in the palette instead of failing.

    Raises:
        PaletteError: If a pixel's colour is not in the palette and ``force``
            is not set.
    """
    if palette is None:
        palette = DEFAULT

    width, height = img.size
    if not (1 <= width <= 0x7FFF and 1 <= height <= 0x7FFF):
        raise ValueError("image dimensions out of range")

    indices = _indices_from_palette_image(img, palette)
    if indices is None:
        indices = _indices_from_colours(img, palette, force)

    needed = max(1, max(indices).bit_length())
    if depth is None:
        depth = needed
    if not 1 <= depth <= 8:
        raise ValueError("depth must be between 1 and 8")
    if needed > depth:
        raise ValueError(f"colour index {max(indices)} needs {needed} bitplanes, but depth is {depth}")

    bytes_per_row = ((width + 15) // 16) * 2
    planes = [bytearray(bytes_per_row * height) for _ in range(depth)]
    for y in range(height):
        row = y * width
        for x in range(width):
            index = indices[row + x]
            if not index:
                continue
            byte_idx = y * bytes_per_row + (x >> 3)
            bit = 0x80 >> (x & 7)
            for plane in range(depth):
                if index & (1 << plane):
                    planes[plane][byte_idx] |= bit

    header = ImageHeader(width=width, height=height, depth=depth, plane_pick=(1 << depth) - 1)
    return ClassicImage(header=header, planes=[bytes(p) for p in planes])


def set_classic_images(obj: DiskObject, normal: ClassicImage, selected: ClassicImage | None = None) -> None:
    """Replace a DiskObject's classic images and fix up the Gadget to match.

    Sets the gadget size to cover both images and the highlight mode:
    a selected image uses GADGHIMAGE, no selected image uses complement
    (GADGHCOMP) unless the icon already used a box or no highlight.

    If the images are the same size as the ones they replace, the gadget size
    is left alone: many icons have a gadget one pixel taller than the image.
    """

    def size(images):
        if not images:
            return None
        sel = images.selected.header if images.selected else None
        return (
            max(images.normal.header.width, sel.width if sel else 0),
            max(images.normal.header.height, sel.height if sel else 0),
        )

    old_size = size(obj.classic)
    obj.classic = ClassicImages(normal=normal, selected=selected)
    new_size = size(obj.classic)

    g = obj.gadget
    if new_size != old_size:
        g.width, g.height = new_size
    # Non-zero pointers on disk mean "image present"
    g.gadget_render = g.gadget_render or 1
    g.select_render = (g.select_render or 1) if selected else 0

    highlight = g.flags & GadgetFlag.GADGHIGHBITS
    if selected:
        highlight = GadgetFlag.GADGHIMAGE
    elif highlight == GadgetFlag.GADGHIMAGE:
        highlight = GadgetFlag.GADGHCOMP
    g.flags = (g.flags & ~GadgetFlag.GADGHIGHBITS) | highlight | GadgetFlag.GADGIMAGE


def new_disk_object(icon_type: IconType = IconType.TOOL, palette=None) -> DiskObject:
    """Create an empty DiskObject with the defaults Workbench would use.

    ``gadget.user_data`` is 0 (OS 1.x) for the WB 1.x palette and 1 (OS 2.x+)
    otherwise. Disk, drawer and trashcan icons get a default drawer window.
    The icon is unplaced, so Workbench chooses its position.
    """
    if palette is None:
        palette = DEFAULT
    obj = DiskObject(
        type=icon_type,
        gadget=Gadget(
            flags=GadgetFlag.GADGIMAGE | GadgetFlag.GADGHCOMP,
            activation=GadgetActivation.RELVERIFY | GadgetActivation.GADGIMMEDIATE,
            gadget_type=1,  # GTYP_BOOLGADGET
            user_data=0 if palette == WB_1X else 1,
        ),
        current_x=NO_ICON_POSITION,
        current_y=NO_ICON_POSITION,
        stack_size=4096 if icon_type in (IconType.TOOL, IconType.PROJECT) else 0,
    )
    if icon_type in _DRAWER_TYPES:
        obj.drawer_data = new_drawer_data()
    return obj


def new_drawer_data() -> DrawerData:
    """A default drawer window, as Workbench creates for a new drawer."""
    return DrawerData(left_edge=50, top_edge=50, width=400, height=150)


# --- ToolTypes ---


def _newicon_tail_start(tooltypes: list[str]) -> int:
    """Index where the NewIcon block starts, or len(tooltypes) if none."""
    for i, tt in enumerate(tooltypes):
        if tt == NEWICON_SENTINEL:
            return i - 1 if i and not tooltypes[i - 1].strip() else i
        if tt.startswith(("IM1=", "IM2=")):
            return i
    return len(tooltypes)


def user_tooltypes(tooltypes: list[str]) -> list[str]:
    """The ToolTypes before any NewIcon image data."""
    return tooltypes[: _newicon_tail_start(tooltypes)]


def _tooltype_key(tooltype: str) -> str:
    return tooltype.split("=", 1)[0].strip().upper()


def edit_tooltypes(
    tooltypes: list[str],
    add: list[str] = (),
    remove: list[str] = (),
    clear: bool = False,
) -> list[str]:
    """Return a copy of ``tooltypes`` with edits applied, keeping NewIcon data.

    Keys are compared case-insensitively, as Workbench's FindToolType does.

    Args:
        tooltypes: The current ToolTypes.
        add: Entries like ``KEY=VALUE`` or ``FLAG``. Replaces the first entry
            with the same key, or is appended.
        remove: Keys whose entries are deleted.
        clear: Delete all entries first.

    Edits apply in that order: clear, then remove, then add.
    """
    tail_start = _newicon_tail_start(tooltypes)
    user = [] if clear else list(tooltypes[:tail_start])
    tail = tooltypes[tail_start:]

    drop = {k.strip().upper() for k in remove}
    user = [tt for tt in user if _tooltype_key(tt) not in drop]

    for entry in add:
        key = _tooltype_key(entry)
        for i, tt in enumerate(user):
            if _tooltype_key(tt) == key:
                user[i] = entry
                break
        else:
            user.append(entry)

    return user + tail


def strip_newer_images(obj: DiskObject) -> None:
    """Drop every image layer newer than classic, so classic is what shows."""
    obj.tooltypes = user_tooltypes(obj.tooltypes)
    obj.newicon = None
    obj.coloricon = None
    obj.argb = None
    obj.png = None
    obj.magic = 0xE310
