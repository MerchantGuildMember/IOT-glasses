"""The device upload endpoint and encrypted storage."""

import pytest

from conftest import DEVICE_TOKEN, JPEG_BYTES, PNG_BYTES, upload


def test_upload_needs_device_token(client):
    assert upload(client, token="").status_code == 401
    assert upload(client, token="x" * 64).status_code == 401


def test_dashboard_login_is_not_a_device_token(logged_in):
    # A logged-in carer still cannot pretend to be the device.
    assert upload(logged_in, token="").status_code == 401


def test_good_upload_is_stored(client):
    assert upload(client).status_code == 200
    assert upload(client, data=PNG_BYTES, content_type="image/png").status_code == 200


@pytest.mark.parametrize(
    "data,content_type",
    [
        (b"<script>alert(1)</script>", "image/jpeg"),  # lies about being a JPEG
        (PNG_BYTES, "image/jpeg"),  # a PNG claiming to be a JPEG
        (JPEG_BYTES, "text/html"),  # type not allowed
    ],
)
def test_wrong_file_type_is_rejected(client, data, content_type):
    assert upload(client, data=data, content_type=content_type).status_code == 415


def test_too_large_is_rejected(env, tmp_path):
    from fastapi.testclient import TestClient

    from app.config import load_settings
    from app.main import create_app

    env["MAX_IMAGE_BYTES"] = "200"
    client = TestClient(create_app(load_settings(env)))
    big = JPEG_BYTES + b"\x00" * 500
    assert upload(client, data=big).status_code == 413


def test_photo_is_encrypted_on_disk(app, client, env):
    upload(client)
    files = list((app.state.settings.data_dir / "captures").iterdir())
    assert len(files) == 1
    on_disk = files[0].read_bytes()
    assert JPEG_BYTES not in on_disk
    assert not on_disk.startswith(b"\xff\xd8")


def test_carer_sees_decrypted_photo(client, logged_in):
    upload(logged_in)
    response = logged_in.get("/api/image")
    assert response.status_code == 200
    assert response.content == JPEG_BYTES
    assert response.headers["cache-control"] == "no-store"


def test_description_is_encrypted_in_database(app, client):
    from app.main import create_app  # noqa: F401  (just to show it is the same app)

    upload(client)
    capture_id = app.state.store.latest().id
    app.state.store.set_result(capture_id, "Done", "A red door two metres ahead")
    row = app.state.db.get_capture(capture_id)
    assert b"door" not in row["description_enc"]
    assert app.state.store.get(capture_id).description == "A red door two metres ahead"


def test_history_lists_captures(logged_in):
    upload(logged_in)
    upload(logged_in)
    captures = logged_in.get("/api/captures").json()
    assert [c["id"] for c in captures] == [2, 1]


def test_llm_is_called_and_description_saved(app, env, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import load_settings

    async def fake_llm(settings, image_bytes, media_type, on_text):
        assert settings.llm_backend == "local"
        on_text("A chair ")
        on_text("on the left.")
        return "A chair on the left."

    monkeypatch.setattr(main, "describe_image", fake_llm)
    env["LLM_BACKEND"] = "local"
    application = main.create_app(load_settings(env))
    client = TestClient(application)
    response = upload(client)
    assert response.json() == {"description": "A chair on the left."}
    assert application.state.store.latest().description == "A chair on the left."
    assert application.state.store.latest().status == "Done"


def test_llm_failure_hides_details(env, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import load_settings

    async def broken_llm(*args):
        raise RuntimeError("http://10.0.0.5:1234 key=sk-secret")

    monkeypatch.setattr(main, "describe_image", broken_llm)
    env["LLM_BACKEND"] = "local"
    application = main.create_app(load_settings(env))
    response = upload(TestClient(application))
    assert response.status_code == 502
    assert "sk-secret" not in response.text
    assert "sk-secret" not in application.state.live["status"]


def test_device_token_constant_is_long():
    assert len(DEVICE_TOKEN) >= 32
