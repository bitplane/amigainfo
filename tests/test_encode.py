from pathlib import Path

import pytest
from PIL import Image

from amigainfo import load, save
from amigainfo.encode import (
    NEWICON_SENTINEL,
    NO_ICON_POSITION,
    PaletteError,
    edit_tooltypes,
    image_to_classic,
    new_disk_object,
    set_classic_images,
    strip_newer_images,
    user_tooltypes,
)
from amigainfo.enums import GadgetFlag, IconType
from amigainfo.palettes import WB_1X, WB_2X
from amigainfo.render import classic_to_image

TEST_ICONS = Path(__file__).resolve().parent / "test-icons"


def load_file(name):
    return load((TEST_ICONS / name).read_bytes())


def classic_files():
    return [p for p in sorted(TEST_ICONS.rglob("*.info")) if load(p.read_bytes()).classic]


def indices(classic_image):
    return list(classic_to_image(classic_image, indexed=True).tobytes())


# --- indexed rendering ---


def test_classic_indexed_render():
    obj = load_file("OS1.3/Prefs.info")
    img = classic_to_image(obj.classic.normal, WB_1X, indexed=True)
    assert img.mode == "P"
    assert img.info["transparency"] == 0
    assert img.getpalette()[:12] == [c for rgb in WB_1X for c in rgb]


def test_classic_indexed_matches_rgba():
    obj = load_file("OS3/Disk.info")
    rgba = classic_to_image(obj.classic.normal, WB_2X)
    indexed = classic_to_image(obj.classic.normal, WB_2X, indexed=True).convert("RGBA")
    # Transparent pixels only differ in their (invisible) colour
    assert indexed.getchannel("A").tobytes() == rgba.getchannel("A").tobytes()
    assert indexed.convert("RGBa").tobytes() == rgba.convert("RGBa").tobytes()


# --- image_to_classic ---


@pytest.mark.parametrize("icon_path", classic_files(), ids=lambda p: str(p.relative_to(TEST_ICONS)))
def test_indexed_round_trip(icon_path):
    obj = load(icon_path.read_bytes())
    palette = WB_2X if obj.gadget.user_data & 0xFF else WB_1X
    for original in (obj.classic.normal, obj.classic.selected):
        if original is None:
            continue
        img = classic_to_image(original, palette, indexed=True)
        encoded = image_to_classic(img, palette)
        assert indices(encoded) == indices(original)


def test_rgba_round_trip():
    obj = load_file("OS1.3/Prefs.info")
    img = classic_to_image(obj.classic.normal, WB_1X)
    encoded = image_to_classic(img, WB_1X)
    assert indices(encoded) == indices(obj.classic.normal)


def test_encoded_planes_layout():
    img = Image.new("RGBA", (17, 2), (0, 0, 0, 0))
    img.putpixel((0, 0), WB_1X[1] + (255,))  # index 1: plane 0
    img.putpixel((16, 1), WB_1X[3] + (255,))  # index 3: planes 0 and 1
    encoded = image_to_classic(img, WB_1X)

    assert encoded.header.depth == 2
    assert encoded.header.plane_pick == 0b11
    # 17 pixels wide pads to two 16-bit words per row
    assert encoded.planes[0] == bytes([0x80, 0, 0, 0, 0, 0, 0x80, 0])
    assert encoded.planes[1] == bytes([0, 0, 0, 0, 0, 0, 0x80, 0])


def test_transparent_pixels_are_colour_0():
    img = Image.new("RGBA", (4, 1), (255, 255, 255, 0))
    encoded = image_to_classic(img, WB_1X)
    assert indices(encoded) == [0, 0, 0, 0]


def test_depth_is_minimal():
    img = Image.new("RGBA", (4, 1), WB_2X[1] + (255,))
    assert image_to_classic(img, WB_2X).header.depth == 1
    img.putpixel((0, 0), WB_2X[5] + (255,))
    assert image_to_classic(img, WB_2X).header.depth == 3


def test_explicit_depth():
    img = Image.new("RGBA", (4, 1), WB_2X[1] + (255,))
    assert image_to_classic(img, WB_2X, depth=3).header.depth == 3
    img.putpixel((0, 0), WB_2X[5] + (255,))
    with pytest.raises(ValueError, match="needs 3 bitplanes"):
        image_to_classic(img, WB_2X, depth=2)


def test_off_palette_fails():
    img = Image.new("RGBA", (4, 4), WB_1X[3] + (255,))
    img.putpixel((2, 1), (250, 130, 10, 255))
    img.putpixel((3, 3), (250, 130, 10, 255))
    with pytest.raises(PaletteError) as e:
        image_to_classic(img, WB_1X)
    assert e.value.count == 2
    assert e.value.first == (2, 1)
    assert e.value.colour == (250, 130, 10)


def test_off_palette_force_snaps_to_nearest():
    img = Image.new("RGBA", (2, 1), (250, 130, 10, 255))
    img.putpixel((1, 0), (10, 10, 10, 255))
    encoded = image_to_classic(img, WB_1X, force=True)
    assert indices(encoded) == [3, 2]


def test_foreign_palette_image_maps_by_colour():
    img = Image.new("P", (2, 1))
    img.putpalette(list(WB_1X[3] + WB_1X[1]) + [0] * 762)
    img.putpixel((1, 0), 1)
    encoded = image_to_classic(img, WB_1X)
    assert indices(encoded) == [3, 1]


# --- DiskObject helpers ---


def test_new_disk_object_tool():
    obj = new_disk_object(IconType.TOOL, WB_1X)
    assert obj.gadget.user_data == 0
    assert obj.stack_size == 4096
    assert obj.drawer_data is None
    assert obj.current_x == obj.current_y == NO_ICON_POSITION


def test_new_disk_object_drawer():
    obj = new_disk_object(IconType.DRAWER)
    assert obj.gadget.user_data == 1
    assert obj.drawer_data is not None
    assert obj.stack_size == 0


def test_new_icon_saves_and_loads():
    obj = new_disk_object(IconType.DRAWER, WB_2X)
    img = Image.new("RGBA", (10, 5), WB_2X[3] + (255,))
    sel = Image.new("RGBA", (12, 5), WB_2X[2] + (255,))
    set_classic_images(obj, image_to_classic(img, WB_2X), image_to_classic(sel, WB_2X))

    reloaded = load(save(obj))

    assert reloaded == obj
    assert (reloaded.gadget.width, reloaded.gadget.height) == (12, 5)
    assert reloaded.gadget.flags & GadgetFlag.GADGHIGHBITS == GadgetFlag.GADGHIMAGE


def test_set_classic_images_keeps_gadget_size_for_same_size_image():
    obj = load_file("OS3/Disk.info")
    old = (obj.gadget.width, obj.gadget.height)
    assert old[1] == obj.classic.normal.header.height + 1

    set_classic_images(obj, obj.classic.normal, obj.classic.selected)

    assert (obj.gadget.width, obj.gadget.height) == old


def test_set_classic_images_without_selected_uses_complement():
    obj = load_file("OS1.3/Prefs.info")
    assert obj.gadget.flags & GadgetFlag.GADGHIGHBITS == GadgetFlag.GADGHIMAGE

    set_classic_images(obj, obj.classic.normal)

    assert obj.gadget.flags & GadgetFlag.GADGHIGHBITS == GadgetFlag.GADGHCOMP
    assert obj.gadget.flags & GadgetFlag.GADGIMAGE


def test_set_classic_images_keeps_box_highlight():
    obj = load_file("OS1.3/Disk.info")
    assert obj.gadget.flags & GadgetFlag.GADGHIGHBITS == GadgetFlag.GADGHBOX

    set_classic_images(obj, obj.classic.normal)

    assert obj.gadget.flags & GadgetFlag.GADGHIGHBITS == GadgetFlag.GADGHBOX


# --- ToolTypes ---


def test_edit_tooltypes_replaces_by_key_case_insensitively():
    result = edit_tooltypes(["DONOTWAIT", "PUBSCREEN=Workbench"], add=["pubscreen=Other", "TOOLPRI=1"])
    assert result == ["DONOTWAIT", "pubscreen=Other", "TOOLPRI=1"]


def test_edit_tooltypes_remove_and_clear():
    assert edit_tooltypes(["A=1", "B", "a=2"], remove=["a"]) == ["B"]
    assert edit_tooltypes(["A=1", "B"], add=["C"], clear=True) == ["C"]


def test_edit_tooltypes_keeps_newicon_data():
    obj = load_file("Newicons/Apps.info")
    tail = obj.tooltypes[:]
    assert tail[1] == NEWICON_SENTINEL

    obj.tooltypes = edit_tooltypes(obj.tooltypes, add=["FOO=1"])
    assert obj.tooltypes == ["FOO=1", *tail]

    obj.tooltypes = edit_tooltypes(obj.tooltypes, clear=True)
    assert obj.tooltypes == tail

    reloaded = load(save(obj))
    assert reloaded.newicon is not None
    assert user_tooltypes(reloaded.tooltypes) == []


def test_strip_newer_images():
    obj = load_file("Newicons/Apps.info")
    strip_newer_images(obj)
    reloaded = load(save(obj))
    assert reloaded.newicon is None
    assert reloaded.tooltypes == []
    assert reloaded.classic is not None


def test_strip_newer_images_coloricon():
    obj = load_file("OS3/green.info")
    strip_newer_images(obj)
    reloaded = load(save(obj))
    assert reloaded.coloricon is None
    assert reloaded.classic == obj.classic
