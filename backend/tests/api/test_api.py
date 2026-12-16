import io
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from bagpipe.api.app import create_app
from bagpipe.library.db import local_user, make_engine, migrate
from bagpipe.library.models import Page, Tune, User
from tests.library.outputs import T, load, make_output


@dataclass
class Api:
    client: TestClient
    engine: Engine
    tunes: list[int]
    folder: Path


@pytest.fixture
def api(fresh_database: str, tmp_path: Path) -> Iterator[Api]:
    migrate(fresh_database)
    engine = make_engine(fresh_database)
    out = make_output(
        tmp_path / "o",
        [T("Pitnacree Ferryman", tune_type="march", composer="Ann Gray")],
        sources={1: "a.jpg"},
        book="Guards",
        printed={1: "35"},
    )
    second = make_output(tmp_path / "p", [T("Pitnacree Ferrymen")], sources={1: "b.jpg"})
    with Session(engine) as session:
        user = local_user(session)
        load(session, user, out)
        load(session, user, second)
        tunes = list(session.scalars(select(Tune.id).order_by(Tune.id)))
    with TestClient(create_app(engine), base_url="http://localhost") as client:
        yield Api(client, engine, tunes, out)
    engine.dispose()


def test_search_returns_groups_with_sources(api: Api) -> None:
    body = api.client.get("/api/search", params={"q": "ferryman", "tune_type": "march"}).json()
    assert body["total"] == 1
    [result] = body["results"]
    assert (result["title"], result["setting_count"]) == ("Pitnacree Ferryman", 1)
    assert result["settings"][0]["source"] == "Loose sheet"
    loose = api.client.get("/api/search", params={"source": "loose"}).json()
    assert loose["results"][0]["settings"][0]["source"] == "Loose sheet"


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"offset": 10**30},
        {"parts": "many"},
        {"book_id": "1"},
        {"q": "a\x00"},
        {"composer": "\x00"},
        {"source": "elsewhere"},
        {"nonsense": "1"},
    ],
)
def test_bad_search_values_are_422(api: Api, params: dict[str, str]) -> None:
    assert api.client.get("/api/search", params=params).status_code == 422


def test_facets_and_books(api: Api) -> None:
    assert api.client.get("/api/facets").json()["composers"] == ["Ann Gray"]
    # Pictures are not books.
    assert api.client.get("/api/books").json() == []


def test_tune_detail_has_segments_and_suggestions(api: Api) -> None:
    body = api.client.get(f"/api/tunes/{api.tunes[1]}").json()
    assert body["segments"][0]["box"] == pytest.approx([0.1, 0.1, 0.9, 0.3])
    [suggestion] = body["suggestions"]
    assert suggestion["title"] == "Pitnacree Ferryman"
    assert api.client.delete(f"/api/suggestions/{suggestion['id']}").status_code == 204
    assert api.client.get(f"/api/tunes/{api.tunes[1]}").json()["suggestions"] == []


def test_patch_changes_only_what_is_sent_and_persists(api: Api) -> None:
    url = f"/api/tunes/{api.tunes[0]}"
    assert api.client.patch(url, json={"parts": 4}).status_code == 200
    body = api.client.get(url).json()
    assert (body["parts"], body["composer"]) == (4, "Ann Gray")
    assert api.client.patch(url, json={"composer": None}).json()["composer"] is None


@pytest.mark.parametrize(
    "body",
    [{"parts": 0}, {"parts": True}, {"title": ""}, {"tune_type": "x"}, {"identity_id": 1}],
)
def test_bad_edits_are_422(api: Api, body: dict[str, object]) -> None:
    assert api.client.patch(f"/api/tunes/{api.tunes[0]}", json=body).status_code == 422


def test_grouping_by_hand(api: Api) -> None:
    first = api.client.get(f"/api/tunes/{api.tunes[0]}").json()
    url = f"/api/tunes/{api.tunes[1]}/identity"
    joined = api.client.put(url, json={"identity_id": first["identity_id"]}).json()
    assert joined["identity_id"] == first["identity_id"]
    split = api.client.put(url, json={"identity_id": None}).json()
    assert split["identity_id"] != first["identity_id"]
    assert api.client.put(url, json={"identity_id": 999999}).status_code == 404
    assert api.client.put(url, json={}).status_code == 422


def test_pdf_and_page_image_are_served_privately(api: Api) -> None:
    detail = api.client.get(f"/api/tunes/{api.tunes[0]}").json()
    pdf = api.client.get(f"/api/tunes/{api.tunes[0]}/pdf")
    assert pdf.content.startswith(b"%PDF")
    assert pdf.headers["cache-control"] == "private"
    assert pdf.headers["content-disposition"].startswith("inline")
    image = api.client.get(f"/api/pages/{detail['segments'][0]['page_id']}/image")
    assert image.headers["content-type"] == "image/jpeg"
    assert image.headers["cache-control"] == "private"


@pytest.mark.parametrize("path", ["../secret.pdf", "", None, "gone.pdf", "/etc/hosts"])
def test_only_files_inside_the_folder_are_served(api: Api, path: str | None) -> None:
    (api.folder.parent / "secret.pdf").write_text("secret")
    with Session(api.engine) as session:
        session.get_one(Tune, api.tunes[0]).file_path = path
        page = session.scalars(select(Page).order_by(Page.id)).first()
        assert page is not None
        page.image_path = path or ""
        page_id = page.id
        session.commit()
    assert api.client.get(f"/api/tunes/{api.tunes[0]}/pdf").status_code == 404
    assert api.client.get(f"/api/pages/{page_id}/image").status_code == 404


def test_other_users_rows_are_404(api: Api, tmp_path: Path) -> None:
    with Session(api.engine) as session:
        other = User(email="other@example.test")
        session.add(other)
        session.flush()
        out = make_output(tmp_path / "q", [T("Theirs")], sources={1: "c.jpg"})
        load(session, other.id, out)
        tune = session.scalars(select(Tune).where(Tune.user_id == other.id)).one()
        tune_id, page_id = tune.id, tune.segments[0].page_id
    for url in (
        f"/api/tunes/{tune_id}",
        f"/api/tunes/{tune_id}/pdf",
        f"/api/pages/{page_id}/image",
    ):
        assert api.client.get(url).status_code == 404
    assert api.client.patch(f"/api/tunes/{tune_id}", json={"parts": 2}).status_code == 404
    assert api.client.get("/api/search").json()["total"] == 2


@pytest.mark.parametrize("tune_id,status", [("999999", 404), (str(10**30), 422), ("x", 422)])
def test_unknown_ids(api: Api, tune_id: str, status: int) -> None:
    assert api.client.get(f"/api/tunes/{tune_id}").status_code == status


def test_foreign_host_header_is_refused(api: Api) -> None:
    response = api.client.get("/api/search", headers={"Host": "evil.example"})
    assert response.status_code == 400
    assert api.client.get("/api/search", headers={"Host": "127.0.0.1:8000"}).status_code == 200


def test_detail_gives_crop_and_size(api: Api) -> None:
    [segment] = api.client.get(f"/api/tunes/{api.tunes[0]}").json()["segments"]
    assert segment["size"] == [200, 300]
    assert segment["crop"] == pytest.approx([0.09, 0.09, 0.91, 0.31], abs=0.005)


@pytest.mark.parametrize("damage", ["gone", "broken"])
def test_missing_image_gives_null_crop_not_an_error(api: Api, damage: str) -> None:
    for image in (api.folder / ".work" / "pages").iterdir():
        if damage == "gone":
            image.unlink()
        else:
            image.write_bytes(b"not a picture")
    response = api.client.get(f"/api/tunes/{api.tunes[0]}")
    assert response.status_code == 200
    [segment] = response.json()["segments"]
    assert (segment["crop"], segment["size"]) == (None, None)


def test_detail_lists_every_setting_of_the_tune(api: Api) -> None:
    url = f"/api/tunes/{api.tunes[1]}"
    assert [s["id"] for s in api.client.get(url).json()["settings"]] == [api.tunes[1]]
    first = api.client.get(f"/api/tunes/{api.tunes[0]}").json()
    api.client.put(f"{url}/identity", json={"identity_id": first["identity_id"]})
    assert [s["id"] for s in api.client.get(url).json()["settings"]] == api.tunes


def test_pdf_available_is_false_when_the_file_is_gone(api: Api) -> None:
    url = f"/api/tunes/{api.tunes[0]}"
    assert api.client.get(url).json()["pdf_available"] is True
    for pdf in api.folder.rglob("*.pdf"):
        pdf.unlink()
    assert api.client.get(url).json()["pdf_available"] is False


def test_composer_exact_is_the_whole_name(api: Api) -> None:
    def total(**params: str) -> int:
        return int(api.client.get("/api/search", params=params).json()["total"])

    assert total(composer="Gray") == 1
    assert total(composer_exact="Gray") == 0
    assert total(composer_exact="Ann Gray") == 1


def _page_of(api: Api, tune: int) -> int:
    [segment] = api.client.get(f"/api/tunes/{tune}").json()["segments"]
    return int(segment["page_id"])


def test_turning_a_page_is_kept_and_shown_in_the_tune(api: Api) -> None:
    page_id = _page_of(api, api.tunes[0])
    turn = api.client.put(f"/api/pages/{page_id}/rotation", json={"rotation": 90})
    assert turn.status_code == 204
    [segment] = api.client.get(f"/api/tunes/{api.tunes[0]}").json()["segments"]
    assert segment["rotation"] == 90
    assert segment["size"] == [300, 200]
    assert segment["box"] == pytest.approx([0.7, 0.1, 0.9, 0.9])
    assert segment["crop"] == pytest.approx([0.69, 0.09, 0.91, 0.91], abs=0.005)
    image = api.client.get(f"/api/pages/{page_id}/image")
    assert image.headers["content-type"] == "image/jpeg"
    assert image.headers["cache-control"] == "private"
    assert Image.open(io.BytesIO(image.content)).size == (300, 200)
    # The other page is untouched.
    other = api.client.get(f"/api/tunes/{api.tunes[1]}").json()["segments"][0]
    assert (other["rotation"], other["size"]) == (0, [200, 300])
    api.client.put(f"/api/pages/{page_id}/rotation", json={"rotation": 0})
    straight = api.client.get(f"/api/pages/{page_id}/image")
    assert Image.open(io.BytesIO(straight.content)).size == (200, 300)


@pytest.mark.parametrize(
    "body", [{"rotation": 45}, {"rotation": "90"}, {}, {"rotation": 90, "x": 1}]
)
def test_bad_rotations_are_422(api: Api, body: dict[str, object]) -> None:
    page_id = _page_of(api, api.tunes[0])
    assert api.client.put(f"/api/pages/{page_id}/rotation", json=body).status_code == 422


def test_only_ones_own_pages_can_be_turned(api: Api, tmp_path: Path) -> None:
    assert api.client.put("/api/pages/999999/rotation", json={"rotation": 90}).status_code == 404
    with Session(api.engine) as session:
        other = User(email="other@example.test")
        session.add(other)
        session.flush()
        out = make_output(tmp_path / "q", [T("Theirs")], sources={1: "c.jpg"})
        load(session, other.id, out)
        theirs = session.scalars(select(Page).where(Page.user_id == other.id)).one().id
    assert api.client.put(f"/api/pages/{theirs}/rotation", json={"rotation": 90}).status_code == 404


def test_turning_a_page_survives_loading_its_folder_again(api: Api) -> None:
    page_id = _page_of(api, api.tunes[0])
    api.client.put(f"/api/pages/{page_id}/rotation", json={"rotation": 270})
    with Session(api.engine) as session:
        load(session, local_user(session), api.folder)
    assert api.client.get(f"/api/tunes/{api.tunes[0]}").json()["segments"][0]["rotation"] == 270
