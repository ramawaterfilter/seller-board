"""If-Match on revisioned writes (spec §6.3 / §7.4): the header works wherever a write takes a
`revision`; the body / query revision keeps working; both present must agree (400 otherwise)."""

from app.errors import install_error_handlers
from app.platform.http.if_match import IfMatchMiddleware
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int
    hidden: bool


app = FastAPI()
app.add_middleware(IfMatchMiddleware)
install_error_handlers(app)


@app.patch("/things/{id}")
async def patch(id: str, body: Patch):
    return body.model_dump()


@app.delete("/things/{id}")
async def delete(id: str, revision: int):
    return {"revision": revision}


@app.post("/raw")
async def raw(request: Request):
    return {"body": (await request.body()).decode()}


client = TestClient(app)


def test_header_supplies_the_body_revision():
    r = client.patch("/things/1", json={"hidden": True}, headers={"If-Match": '"rev-4"'})
    assert r.status_code == 200 and r.json() == {"revision": 4, "hidden": True}


def test_body_revision_alone_still_works():
    r = client.patch("/things/1", json={"revision": 2, "hidden": False})
    assert r.json() == {"revision": 2, "hidden": False}


def test_header_and_body_must_agree():
    r = client.patch(
        "/things/1", json={"revision": 3, "hidden": True}, headers={"If-Match": '"rev-4"'}
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    same = client.patch(
        "/things/1", json={"revision": 4, "hidden": True}, headers={"If-Match": "rev-4"}
    )
    assert same.status_code == 200


def test_header_supplies_the_delete_query_revision():
    assert client.delete("/things/1", headers={"If-Match": '"rev-7"'}).json() == {"revision": 7}
    clash = client.delete("/things/1?revision=6", headers={"If-Match": '"rev-7"'})
    assert clash.status_code == 400


def test_malformed_header_is_a_validation_error():
    r = client.patch("/things/1", json={"hidden": True}, headers={"If-Match": "*"})
    assert r.status_code == 400 and "rev-3" in r.json()["error"]["message"]


def test_non_json_bodies_pass_through_unchanged():
    r = client.post("/raw", content=b"a,b\n1,2\n", headers={"If-Match": '"rev-1"'})
    assert r.json() == {"body": "a,b\n1,2\n"}
