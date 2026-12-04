from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from bagpipe.library.models import Flag, SourceFile, Tune
from tests.api.test_api import Api, api  # noqa: F401  (the fixture)


def test_flag_change_and_take_back(api: Api) -> None:  # noqa: F811
    tune = api.tunes[0]
    assert api.client.get(f"/api/tunes/{tune}").json()["flag"] is None
    for note in ("wrong title", "two tunes joined"):
        answer = api.client.put(f"/api/tunes/{tune}/flag", json={"note": note})
        assert answer.status_code == 200
        assert answer.json()["flag"] == note
    (page,) = api.client.get("/api/flags").json()
    assert (page["source_name"], page["source_page"], page["rereadable"]) == ("a.jpg", 1, False)
    assert page["tunes"] == [
        {"id": tune, "title": "Pitnacree Ferryman", "note": "two tunes joined"}
    ]
    assert api.client.delete(f"/api/tunes/{tune}/flag").json()["flag"] is None
    assert api.client.get("/api/flags").json() == []
    # Taking back what is not there is fine.
    assert api.client.delete(f"/api/tunes/{tune}/flag").status_code == 200


def test_flagged_pages_say_whether_they_can_be_read_again(api: Api) -> None:  # noqa: F811
    api.client.put(f"/api/tunes/{api.tunes[0]}/flag", json={"note": ""})
    with Session(api.engine) as session, session.begin():
        tune = session.get_one(Tune, api.tunes[0])
        sha = tune.segments[0].page.source_sha256
        session.add(SourceFile(user_id=tune.user_id, sha256=sha, name="a.jpg", file_id="copy"))
    (page,) = api.client.get("/api/flags").json()
    assert page["rereadable"] is True


def test_flag_limits_and_unknown_tunes(api: Api) -> None:  # noqa: F811
    tune = api.tunes[0]
    for body in ({"note": "x" * 501}, {"note": "a\x00"}, {}, {"note": 5}):
        assert api.client.put(f"/api/tunes/{tune}/flag", json=body).status_code == 422
    assert api.client.put("/api/tunes/999/flag", json={"note": ""}).status_code == 404
    assert api.client.delete("/api/tunes/999/flag").status_code == 404


def test_flag_goes_with_its_tune(api: Api) -> None:  # noqa: F811
    api.client.put(f"/api/tunes/{api.tunes[0]}/flag", json={"note": "n"})
    with Session(api.engine) as session, session.begin():
        session.delete(session.get_one(Tune, api.tunes[0]))
    with Session(api.engine) as session:
        assert list(session.scalars(select(Flag))) == []


def test_other_devices_can_flag(api: Api) -> None:  # noqa: F811
    lan = TestClient(api.client.app, base_url="http://localhost", client=("192.168.0.9", 1))
    answer = lan.put(f"/api/tunes/{api.tunes[0]}/flag", json={"note": "from the sofa"})
    assert answer.status_code == 200
