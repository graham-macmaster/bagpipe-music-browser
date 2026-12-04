from pathlib import Path

import pytest
from PIL import Image
from pillow_heif import register_heif_opener

register_heif_opener()

pytest_plugins = ["tests.conftest_db"]


@pytest.fixture(autouse=True)
def private_config(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No test may see this machine's Drive settings or key."""
    monkeypatch.setenv("BAGPIPE_CONFIG_DIR", str(tmp_path_factory.mktemp("config")))
    monkeypatch.setenv("BAGPIPE_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))
    monkeypatch.setenv("BAGPIPE_WORK_DIR", str(tmp_path_factory.mktemp("work") / "w"))


@pytest.fixture
def two_page_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "book.pdf"
    first = Image.new("RGB", (200, 300), "white")
    second = Image.new("RGB", (200, 300), "white")
    second.paste((0, 0, 0), (50, 50, 150, 90))
    first.save(path, save_all=True, append_images=[second])
    return path


@pytest.fixture
def sideways_jpeg(tmp_path: Path) -> Path:
    path = tmp_path / "sideways.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to display
    Image.new("RGB", (200, 100), "white").save(path, exif=exif)
    return path


@pytest.fixture
def heic_file(tmp_path: Path) -> Path:
    path = tmp_path / "photo.HEIC"
    Image.new("RGB", (64, 64), "white").save(path, format="HEIF")
    return path
