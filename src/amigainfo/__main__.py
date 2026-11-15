"""CLI tool for inspecting, converting and creating Amiga .info files."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from PIL import Image

from .encode import (
    NO_ICON_POSITION,
    PaletteError,
    edit_tooltypes,
    image_to_classic,
    new_disk_object,
    new_drawer_data,
    set_classic_images,
    strip_newer_images,
)
from .enums import IconType
from .load import load
from .palettes import WB_1X, WB_2X
from .render import (
    argb_to_image,
    classic_to_image,
    coloricon_to_image,
    newicon_to_image,
    png_to_image,
    to_image,
)
from .save import save

PALETTES = {"wb1x": WB_1X, "wb2x": WB_2X}
ICON_TYPES = {t.name.lower(): t for t in IconType}
_DRAWER_TYPES = (IconType.DISK, IconType.DRAWER, IconType.GARBAGE)


class CLIError(Exception):
    """An error to report as a one-line message."""


def _info_text(obj) -> str:
    """Format a human-readable summary of a DiskObject."""
    lines = []
    type_name = obj.type.name if hasattr(obj.type, "name") else str(obj.type)
    lines.append(f"Type:       {type_name}")
    if obj.current_x == NO_ICON_POSITION and obj.current_y == NO_ICON_POSITION:
        lines.append("Position:   unplaced")
    else:
        lines.append(f"Position:   ({obj.current_x}, {obj.current_y})")
    lines.append(f"Gadget:     {obj.gadget.width}x{obj.gadget.height}")
    lines.append(f"Stack:      {obj.stack_size}")

    if obj.default_tool:
        lines.append(f"DefaultTool: {obj.default_tool}")

    formats = []
    if obj.classic:
        depth = obj.classic.normal.header.depth
        has_sel = obj.classic.selected is not None
        formats.append(f"classic ({depth} bitplanes, selected={has_sel})")
    if obj.newicon:
        ni = obj.newicon.normal
        has_sel = obj.newicon.selected is not None
        formats.append(f"newicon ({ni.width}x{ni.height}, {len(ni.palette)} colors, selected={has_sel})")
    if obj.coloricon:
        ci = obj.coloricon.face
        has_sel = obj.coloricon.selected is not None
        formats.append(f"coloricon ({ci.width}x{ci.height}, selected={has_sel})")
    if obj.argb:
        a = obj.argb.normal
        has_sel = obj.argb.selected is not None
        formats.append(f"argb ({a.width}x{a.height}, selected={has_sel})")
    if obj.png:
        has_sel = obj.png.selected is not None
        formats.append(f"png ({obj.gadget.width}x{obj.gadget.height}, selected={has_sel})")

    lines.append("Formats:    " + ", ".join(formats) if formats else "Formats:    none")

    if obj.drawer_data:
        dd = obj.drawer_data
        lines.append(f"Drawer:     {dd.width}x{dd.height} at ({dd.left_edge}, {dd.top_edge})")

    # Filter out NewIcon data lines from display
    user_tooltypes = [tt for tt in obj.tooltypes if not tt.startswith(("IM1=", "IM2="))]
    if user_tooltypes:
        lines.append("ToolTypes:")
        for tt in user_tooltypes:
            lines.append(f"  {tt}")

    return "\n".join(lines)


def _json_default(obj):
    """JSON serializer for types that aren't natively serializable."""
    if isinstance(obj, bytes):
        return f"<{len(obj)} bytes>"
    if hasattr(obj, "name"):
        return obj.name
    raise TypeError(f"Object of type {type(obj)} is not JSON serializable")


def _is_info(path: Path) -> bool:
    return path.suffix.lower() == ".info"


def _has_edits(args) -> bool:
    return bool(
        args.image
        or args.selected_image
        or args.no_selected_image
        or args.type
        or args.default_tool is not None
        or args.tooltype
        or args.remove_tooltype
        or args.clear_tooltypes
        or args.stack is not None
        or args.strip_newer
    )


def _writes_info(args, input_path: Path) -> bool:
    """Whether this input produces a .info file rather than a rendered image."""
    if args.output.is_dir():
        return not _is_info(input_path) or _has_edits(args)
    return _is_info(args.output)


def _resolve_output_path(output: Path, input_path: Path, suffix: str) -> Path:
    """Determine the output file path for conversion."""
    if output.is_dir():
        return output / input_path.with_suffix(suffix).name
    return output


def _encode(path: Path, palette, force: bool, option: str | None = None):
    """Encode an image file as a classic image. ``option`` names the flag it came from."""
    prefix = f"{option} {path}: " if option else ""
    try:
        with Image.open(path) as img:
            img.load()
            return image_to_classic(img, palette, force=force)
    except PaletteError as e:
        raise CLIError(f"{prefix}{e} (use --force to snap to the nearest colour)") from None
    except Exception as e:
        raise CLIError(f"{prefix}{e}") from None


def _edit(args, obj, image_path: Path | None) -> list[str]:
    """Apply the edit options to a DiskObject. Returns warnings."""
    warnings = []

    if args.palette:
        palette = PALETTES[args.palette]
        obj.gadget.user_data = (obj.gadget.user_data & ~0xFF) | (0 if palette is WB_1X else 1)
    else:
        palette = WB_2X if obj.gadget.user_data & 0xFF else WB_1X

    if args.strip_newer:
        strip_newer_images(obj)

    if image_path or args.selected_image or args.no_selected_image:
        if image_path:
            normal = _encode(image_path, palette, args.force, "--image" if args.image else None)
        elif obj.classic:
            normal = obj.classic.normal
        else:
            raise CLIError("icon has no classic image; give one with --image")

        if args.selected_image:
            selected = _encode(args.selected_image, palette, args.force, "--selected-image")
        elif args.no_selected_image or not obj.classic:
            selected = None
        else:
            selected = obj.classic.selected

        set_classic_images(obj, normal, selected)

        newer = [name for name in ("png", "argb", "coloricon", "newicon") if getattr(obj, name)]
        if newer:
            warnings.append(
                f"also has {', '.join(newer)} images, which Workbench shows instead of classic (--strip-newer)"
            )

    if args.type:
        obj.type = ICON_TYPES[args.type]
        if obj.type in _DRAWER_TYPES and obj.drawer_data is None:
            obj.drawer_data = new_drawer_data()

    if args.default_tool is not None:
        obj.default_tool = args.default_tool or None

    if args.tooltype or args.remove_tooltype or args.clear_tooltypes:
        obj.tooltypes = edit_tooltypes(
            obj.tooltypes,
            add=args.tooltype,
            remove=args.remove_tooltype,
            clear=args.clear_tooltypes,
        )

    if args.stack is not None:
        obj.stack_size = args.stack

    if not (obj.classic or obj.newicon or obj.coloricon or obj.argb or obj.png):
        warnings.append("icon has no images")

    return warnings


def _render(args, obj) -> Image.Image:
    """Render the requested (or best) image layer for PNG output."""
    fmt = args.format
    selected = args.selected

    if not fmt:
        if obj.png or obj.argb or obj.coloricon or obj.newicon:
            return to_image(obj, selected=selected)
        fmt = "classic"

    if fmt == "png" and obj.png:
        src = obj.png.selected if selected and obj.png.selected else obj.png.normal
        return png_to_image(src)
    if fmt == "argb" and obj.argb:
        src = obj.argb.selected if selected and obj.argb.selected else obj.argb.normal
        return argb_to_image(src)
    if fmt == "coloricon" and obj.coloricon:
        src = obj.coloricon.selected if selected and obj.coloricon.selected else obj.coloricon.normal
        return coloricon_to_image(src)
    if fmt == "newicon" and obj.newicon:
        src = obj.newicon.selected if selected and obj.newicon.selected else obj.newicon.normal
        return newicon_to_image(src)
    if fmt == "classic" and obj.classic:
        src = obj.classic.selected if selected and obj.classic.selected else obj.classic.normal
        if args.palette:
            palette = PALETTES[args.palette]
        else:
            palette = WB_2X if obj.gadget.user_data & 0xFF else WB_1X
        return classic_to_image(src, palette, indexed=True)
    raise CLIError(f"format '{fmt}' not available")


def _process_one(args, input_path: Path) -> bool:
    """Process a single input file. Returns True on success."""
    try:
        if _is_info(input_path):
            obj = load(input_path.read_bytes())
            image_path = args.image
        else:
            if args.image:
                raise CLIError("--image is for editing a .info file; the input image is already the icon image")
            icon_type = ICON_TYPES[args.type] if args.type else IconType.TOOL
            palette = PALETTES[args.palette] if args.palette else None
            obj = new_disk_object(icon_type, palette)
            image_path = input_path

        warnings = _edit(args, obj, image_path)
    except Exception as e:
        print(f"Error: {input_path}: {e}", file=sys.stderr)
        return False

    for warning in warnings:
        print(f"Warning: {input_path}: {warning}", file=sys.stderr)

    # JSON mode
    if args.json:
        print(json.dumps(dataclasses.asdict(obj), indent=2, default=_json_default))
        return True

    if not args.output:
        if len(args.input) > 1:
            print(f"--- {input_path} ---")
        print(_info_text(obj))
        return True

    try:
        if _writes_info(args, input_path):
            output_path = _resolve_output_path(args.output, input_path, ".info")
            output_path.write_bytes(save(obj))
            print(f"{input_path} -> {output_path} ({obj.gadget.width}x{obj.gadget.height})", file=sys.stderr)
        else:
            output_path = _resolve_output_path(args.output, input_path, ".png")
            img = _render(args, obj)
            img.save(output_path)
            print(f"{input_path} -> {output_path} ({img.size[0]}x{img.size[1]} {img.mode})", file=sys.stderr)
        return True
    except Exception as e:
        print(f"Error: {input_path}: {e}", file=sys.stderr)
        return False


def main():
    parser = argparse.ArgumentParser(
        prog="amigainfo",
        description=(
            "Inspect, convert and create Amiga .info icon files. Shows info by default. "
            "An image input (any non-.info file) creates a new classic icon. "
            "With -o, a .info output (or edit options) saves an icon; anything else renders an image."
        ),
    )
    parser.add_argument("input", nargs="+", type=Path, help="Input .info file(s), or images to make icons from")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output file or directory")
    parser.add_argument("--json", action="store_true", help="Dump metadata as JSON")
    parser.add_argument("--selected", action="store_true", help="Use selected (highlighted) state")
    parser.add_argument(
        "--format",
        choices=["classic", "newicon", "coloricon", "argb", "png"],
        help="Extract a specific image format layer",
    )
    parser.add_argument(
        "--palette",
        choices=list(PALETTES),
        help=(
            "Palette for classic icons (default: auto-detect from the icon, wb2x for new icons). "
            "When saving a .info, also sets the icon's OS version (wb1x: OS 1.x, wb2x: OS 2.x+)"
        ),
    )

    edit = parser.add_argument_group("editing")
    edit.add_argument("--image", type=Path, metavar="PNG", help="Replace the classic image of a .info file")
    edit.add_argument("--selected-image", type=Path, metavar="PNG", help="Set the classic selected (highlighted) image")
    edit.add_argument(
        "--no-selected-image", action="store_true", help="Remove the selected image; Workbench inverts colours instead"
    )
    edit.add_argument(
        "--force", action="store_true", help="Snap image colours that are not in the palette to the nearest one"
    )
    edit.add_argument("--strip-newer", action="store_true", help="Remove NewIcon, GlowIcon, ARGB and PNG images")
    edit.add_argument("--type", choices=list(ICON_TYPES), help="Icon type (default for new icons: tool)")
    edit.add_argument("--default-tool", metavar="PATH", help="Set the default tool; an empty string removes it")
    edit.add_argument(
        "--tooltype",
        action="append",
        default=[],
        metavar="ENTRY",
        help="Add a tooltype, replacing any with the same KEY= (repeatable)",
    )
    edit.add_argument(
        "--remove-tooltype", action="append", default=[], metavar="KEY", help="Remove tooltypes by key (repeatable)"
    )
    edit.add_argument("--clear-tooltypes", action="store_true", help="Remove all tooltypes before applying --tooltype")
    edit.add_argument("--stack", type=int, metavar="BYTES", help="Stack size")

    args = parser.parse_args()

    # Validate: -o with multiple inputs must be a directory
    if args.output and len(args.input) > 1 and not args.output.is_dir():
        print("Error: -o must be a directory when converting multiple files", file=sys.stderr)
        sys.exit(1)

    if args.image and len(args.input) > 1:
        print("Error: --image can only be used with a single input", file=sys.stderr)
        sys.exit(1)

    if args.selected_image and args.no_selected_image:
        print("Error: --selected-image and --no-selected-image conflict", file=sys.stderr)
        sys.exit(1)

    has_image_input = any(not _is_info(p) for p in args.input)
    if (_has_edits(args) or has_image_input) and not args.output and not args.json:
        print(
            "Error: give -o for the result (it can be the input .info file to edit it in place)",
            file=sys.stderr,
        )
        sys.exit(1)

    ok = True
    for path in args.input:
        if not _process_one(args, path):
            ok = False

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
