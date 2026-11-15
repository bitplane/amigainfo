import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

from amigainfo import load
from amigainfo.__main__ import main
from amigainfo.encode import user_tooltypes
from amigainfo.enums import GadgetFlag, IconType
from amigainfo.palettes import WB_1X

TEST_ICONS = Path(__file__).resolve().parent / "test-icons"


def run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["amigainfo", *map(str, argv)])
    with pytest.raises(SystemExit) as e:
        main()
    return e.value.code


@pytest.fixture
def wb1x_png(tmp_path):
    path = tmp_path / "icon.png"
    img = Image.new("RGBA", (20, 10), (0, 0, 0, 0))
    for x in range(20):
        img.putpixel((x, 3), WB_1X[3] + (255,))
        img.putpixel((x, 5), WB_1X[1] + (255,))
    img.save(path)
    return path


def test_png_to_new_icon(monkeypatch, tmp_path, wb1x_png):
    out = tmp_path / "Foo.info"
    code = run(
        monkeypatch,
        "-o", out, "--palette", "wb1x", "--type", "project",
        "--default-tool", "SYS:Foo", "--tooltype", "DONOTWAIT", "--stack", "8192",
        wb1x_png,
    )  # fmt: skip
    assert code == 0

    obj = load(out.read_bytes())
    assert obj.type == IconType.PROJECT
    assert obj.default_tool == "SYS:Foo"
    assert obj.tooltypes == ["DONOTWAIT"]
    assert obj.stack_size == 8192
    assert obj.gadget.user_data == 0
    assert (obj.gadget.width, obj.gadget.height) == (20, 10)
    assert obj.classic.normal.header.depth == 2


def test_png_to_icon_needs_output(monkeypatch, wb1x_png, capsys):
    assert run(monkeypatch, wb1x_png) == 1
    assert "-o" in capsys.readouterr().err


def test_off_palette_fails_without_force(monkeypatch, tmp_path, wb1x_png, capsys):
    out = tmp_path / "Foo.info"
    # Orange is not in the default WB 2.x palette
    assert run(monkeypatch, "-o", out, wb1x_png) == 1
    assert "--force" in capsys.readouterr().err
    assert not out.exists()

    assert run(monkeypatch, "-o", out, "--force", wb1x_png) == 0
    assert out.exists()


def test_classic_exports_indexed_png(monkeypatch, tmp_path):
    out = tmp_path / "prefs.png"
    assert run(monkeypatch, "-o", out, TEST_ICONS / "OS1.3/Prefs.info") == 0
    img = Image.open(out)
    assert img.mode == "P"
    assert img.getpalette()[:12] == [c for rgb in WB_1X for c in rgb]


def test_edit_image_round_trip(monkeypatch, tmp_path):
    icon = tmp_path / "Prefs.info"
    shutil.copy(TEST_ICONS / "OS1.3/Prefs.info", icon)
    normal, selected = tmp_path / "n.png", tmp_path / "s.png"
    assert run(monkeypatch, "-o", normal, icon) == 0
    assert run(monkeypatch, "-o", selected, "--selected", icon) == 0

    assert run(monkeypatch, "-o", icon, "--image", normal, "--selected-image", selected, icon) == 0

    assert load(icon.read_bytes()) == load((TEST_ICONS / "OS1.3/Prefs.info").read_bytes())


def test_edit_metadata_in_place(monkeypatch, tmp_path):
    icon = tmp_path / "Apps.info"
    shutil.copy(TEST_ICONS / "Newicons/Apps.info", icon)

    assert run(monkeypatch, "-o", icon, "--tooltype", "FOO=1", "--tooltype", "BAR", icon) == 0
    assert run(monkeypatch, "-o", icon, "--tooltype", "foo=2", "--remove-tooltype", "bar", icon) == 0

    obj = load(icon.read_bytes())
    assert user_tooltypes(obj.tooltypes) == ["foo=2"]
    assert obj.newicon is not None


def test_no_selected_image(monkeypatch, tmp_path):
    out = tmp_path / "Prefs.info"
    assert run(monkeypatch, "-o", out, "--no-selected-image", TEST_ICONS / "OS1.3/Prefs.info") == 0
    obj = load(out.read_bytes())
    assert obj.classic.selected is None
    assert obj.gadget.flags & GadgetFlag.GADGHIGHBITS == GadgetFlag.GADGHCOMP


def test_warns_about_newer_layers(monkeypatch, tmp_path, capsys):
    src = TEST_ICONS / "OS3/green.info"
    png = tmp_path / "green.png"
    assert run(monkeypatch, "-o", png, "--format", "classic", src) == 0

    assert run(monkeypatch, "-o", tmp_path / "a.info", "--image", png, src) == 0
    assert "--strip-newer" in capsys.readouterr().err

    assert run(monkeypatch, "-o", tmp_path / "b.info", "--image", png, "--strip-newer", src) == 0
    assert "Warning" not in capsys.readouterr().err
    assert load((tmp_path / "b.info").read_bytes()).coloricon is None


def test_change_type_to_drawer_adds_drawer_data(monkeypatch, tmp_path, wb1x_png):
    out = tmp_path / "Foo.info"
    assert run(monkeypatch, "-o", out, "--palette", "wb1x", wb1x_png) == 0
    assert run(monkeypatch, "-o", out, "--type", "drawer", out) == 0
    obj = load(out.read_bytes())
    assert obj.type == IconType.DRAWER
    assert obj.drawer_data is not None


def test_batch_images_to_directory(monkeypatch, tmp_path, wb1x_png):
    outdir = tmp_path / "out"
    outdir.mkdir()
    assert run(monkeypatch, "-o", outdir, "--palette", "wb1x", wb1x_png) == 0
    assert (outdir / "icon.info").exists()
