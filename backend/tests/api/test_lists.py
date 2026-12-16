from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.library.models import ListTune, Tune
from tests.api.test_api import Api, api  # noqa: F401  (the fixture)


def titles(answer: dict) -> list[str]:  # type: ignore[type-arg]
    return [t["title"] for t in answer["tunes"]]


def test_build_reorder_and_read_a_list(api: Api) -> None:  # noqa: F811
    first, second = api.tunes
    made = api.client.post("/api/lists", json={"name": " Medley "})
    assert made.status_code == 200
    (list_id, name, count) = made.json().values()
    assert (name, count) == ("Medley", 0)
    for tune in (first, second):
        assert api.client.put(f"/api/lists/{list_id}/tunes/{tune}", json={}).status_code == 200
    moved = api.client.put(f"/api/lists/{list_id}/tunes/{second}", json={"position": 0}).json()
    assert titles(moved) == ["Pitnacree Ferrymen", "Pitnacree Ferryman"]
    read = api.client.get(f"/api/lists/{list_id}").json()
    assert read == moved
    assert read["tunes"][1] == {
        "id": first,
        "title": "Pitnacree Ferryman",
        "composer": "Ann Gray",
        "tune_type": "march",
    }
    assert api.client.get("/api/lists").json() == [{"id": list_id, "name": "Medley", "tunes": 2}]
    left = api.client.delete(f"/api/lists/{list_id}/tunes/{second}").json()
    assert titles(left) == ["Pitnacree Ferryman"]


def test_a_tune_knows_its_lists(api: Api) -> None:  # noqa: F811
    one = api.client.post("/api/lists", json={"name": "One"}).json()["id"]
    two = api.client.post("/api/lists", json={"name": "Two"}).json()["id"]
    api.client.put(f"/api/lists/{two}/tunes/{api.tunes[0]}", json={})
    found = api.client.get(f"/api/tunes/{api.tunes[0]}/lists").json()
    assert found == [
        {"id": one, "name": "One", "member": False},
        {"id": two, "name": "Two", "member": True},
    ]


def test_favorite_star_toggles(api: Api) -> None:  # noqa: F811
    tune = api.tunes[0]
    on = api.client.put(f"/api/tunes/{tune}/favorite").json()
    assert [(m["name"], m["member"]) for m in on] == [("Favorites", True)]
    off = api.client.delete(f"/api/tunes/{tune}/favorite").json()
    assert [(m["name"], m["member"]) for m in off] == [("Favorites", False)]
    assert api.client.delete(f"/api/tunes/{tune}/favorite").status_code == 200


def test_rename_and_delete(api: Api) -> None:  # noqa: F811
    list_id = api.client.post("/api/lists", json={"name": "Jigs"}).json()["id"]
    renamed = api.client.put(f"/api/lists/{list_id}/name", json={"name": "Slow airs"}).json()
    assert renamed == {"id": list_id, "name": "Slow airs", "tunes": []}
    assert api.client.delete(f"/api/lists/{list_id}").status_code == 204
    assert api.client.get(f"/api/lists/{list_id}").status_code == 404
    assert api.client.delete(f"/api/lists/{list_id}").status_code == 404


def test_list_limits_and_unknown_ids(api: Api) -> None:  # noqa: F811
    api.client.post("/api/lists", json={"name": "Taken"})
    for body in ({"name": ""}, {"name": " "}, {"name": "x" * 101}, {"name": "a\x00"}, {}):
        assert api.client.post("/api/lists", json=body).status_code == 422
    assert api.client.post("/api/lists", json={"name": " Taken"}).status_code == 422
    assert api.client.post("/api/lists", json={"name": "N", "extra": 1}).status_code == 422
    list_id = api.client.post("/api/lists", json={"name": "Real"}).json()["id"]
    tune = api.tunes[0]
    assert api.client.put(f"/api/lists/{list_id}/name", json={"name": "Taken"}).status_code == 422
    for position in (-1, "x", 2**31):
        body = {"position": position}
        assert api.client.put(f"/api/lists/{list_id}/tunes/{tune}", json=body).status_code == 422
    assert api.client.put(f"/api/lists/{list_id}/tunes/{tune}", json={"x": 1}).status_code == 422
    assert api.client.get("/api/lists/999").status_code == 404
    assert api.client.put("/api/lists/999/tunes/" + str(tune), json={}).status_code == 404
    assert api.client.put(f"/api/lists/{list_id}/tunes/999", json={}).status_code == 404
    assert api.client.delete(f"/api/lists/{list_id}/tunes/999").status_code == 404
    assert api.client.get("/api/tunes/999/lists").status_code == 404
    assert api.client.put("/api/tunes/999/favorite").status_code == 404


def test_list_goes_with_its_tune(api: Api) -> None:  # noqa: F811
    list_id = api.client.post("/api/lists", json={"name": "Set"}).json()["id"]
    api.client.put(f"/api/lists/{list_id}/tunes/{api.tunes[0]}", json={})
    with Session(api.engine) as session, session.begin():
        session.delete(session.get_one(Tune, api.tunes[0]))
    with Session(api.engine) as session:
        assert list(session.scalars(select(ListTune))) == []
    assert api.client.get(f"/api/lists/{list_id}").json()["tunes"] == []
