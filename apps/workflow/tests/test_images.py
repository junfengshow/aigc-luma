import base64
import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from geo_workflow.api import create_app
from geo_workflow.images import provider
from geo_workflow.images.models import AI_LABEL
from geo_workflow.images.provider import (
    ARK_URL, FALLBACK_MODEL, IMAGE_MODEL, ImageSettings, image_parameters, request_ark_image,
)
from geo_workflow.images.workflow import verified_png


def png(size: tuple[int, int]) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", size, "lightblue").save(data, "PNG")
    return data.getvalue()


@pytest.fixture
def ark(monkeypatch):
    calls = []
    real_client = httpx.Client

    def answer(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{ARK_URL}/images/generations"
        assert request.headers["Authorization"] == "Bearer test-only-ark"
        payload = json.loads(request.content)
        calls.append(payload)
        size = tuple(int(value) for value in payload["size"].split("x"))
        return httpx.Response(200, headers={"X-Request-ID": f"ark-{len(calls)}"}, json={
            "model": IMAGE_MODEL, "data": [{"b64_json": base64.b64encode(png(size)).decode()}],
        })

    monkeypatch.setattr(provider.httpx, "Client", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(answer),
    ))
    return calls


def test_luma_images_reference_edit_approval_and_export(tmp_path, monkeypatch, ark):
    monkeypatch.setenv("AIGC_WORKFLOW_MODE", "local")
    for variable in ("AIGC_IMAGE_API_KEY", "ARK_API_KEY", "AIGC_IMAGE_BASE_URL", "AIGC_IMAGE_MODEL"):
        monkeypatch.delenv(variable, raising=False)
    approval = {"caption": "AI-generated illustration of the LUMA linen shirt.", "alt": "A linen shirt on a neutral background.", "reviewed": True}
    with TestClient(create_app(tmp_path)) as client:
        settings = client.get("/api/config").json()["image"]
        assert settings["model"] == IMAGE_MODEL and settings["ready"] is False
        run = client.post("/api/runs", json={"dataset": "luma"})
        assert run.status_code == 202
        path = f"/api/images/{run.json()['id']}"
        headers = {"X-Image-API-Key": "test-only-ark", "X-Image-Credential-Scope": settings["credential_scope"]}
        project = client.get(path).json()
        assert project["product"]["colors"] == ["White", "Light Blue"]
        assert "600" not in str(project["product"]["visual_facts"])
        assert "Linen" in project["titles"]["blog"]

        initial = {"action": "product", "color": "Light Blue"}
        assert client.post(f"{path}/versions", json=initial).status_code == 503
        assert client.post(f"{path}/versions", json={**initial, "color": "Black"}, headers=headers).status_code == 422
        assert client.post(f"{path}/versions", json=initial, headers={**headers, "X-Image-Credential-Scope": "stale"}).status_code == 409
        assert client.post(f"{path}/versions", json=initial, headers=headers).status_code == 202
        first = client.get(path).json()["versions"][-1]
        assert first["status"] == "completed", first
        assert first["request_id"] == "ark-1"
        assert "image" not in ark[0] and ark[0]["watermark"] is True
        assert "100% linen" in ark[0]["prompt"] and "Light Blue" in ark[0]["prompt"]
        assert client.post(f"{path}/versions/{first['id']}/approve", json=approval).status_code == 409
        assert client.get(f"{path}/download").status_code == 409

        revision = {"action": "revise", "reference_id": first["id"],
                    "issue": "The left cuff is close to the frame.", "instruction": "Pull back and show both cuffs."}
        assert client.post(f"{path}/versions", json=revision, headers=headers).status_code == 202
        second = client.get(path).json()["versions"][-1]
        picture = client.get(f"{path}/versions/{first['id']}/asset").content
        assert ark[1]["image"] == "data:image/png;base64," + base64.b64encode(picture).decode()
        assert "show both cuffs" in ark[1]["prompt"]
        assert client.post(f"{path}/versions/{second['id']}/approve", json=approval).status_code == 200

        hero = {"action": "banner", "color": "White", "scene": "work and commute"}
        assert client.post(f"{path}/versions", json=hero, headers=headers).status_code == 202
        banner = client.get(path).json()["versions"][-1]
        assert banner["status"] == "completed", banner
        assert banner["reference_id"] == second["id"] and ark[2]["size"] == "1920x1080"
        assert "White" in ark[2]["prompt"] and "work and commute" in ark[2]["prompt"]
        assert client.post(f"{path}/versions/{banner['id']}/approve", json=approval).json()["can_export"]

        download = client.get(f"{path}/download")
        assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            assert set(archive.namelist()) == {
                "product-detail.png", "blog-banner.png", "comparison-before.png",
                "comparison-after.png", "image-manifest.json", "README.md",
            }
            for filename, expected in (("product-detail.png", (1536, 1536)), ("blog-banner.png", (1920, 1080))):
                with Image.open(io.BytesIO(archive.read(filename))) as image:
                    assert image.size == expected
                    assert AI_LABEL in image.text["Description"]
            manifest = json.loads(archive.read("image-manifest.json"))
            assert manifest["comparison"]["issue"] == revision["issue"]
            assert manifest["images"]["blog-banner.png"]["reference_file"] == "product-detail.png"
            assert approval["alt"] == manifest["images"]["product-detail.png"]["alt"]
            assert "test-only-ark" not in archive.read("image-manifest.json").decode()
        assert len(ark) == 3

    with TestClient(create_app(tmp_path)) as restarted:
        assert restarted.get(path).json()["can_export"]
        assert restarted.post(f"{path}/versions/{first['id']}/approve", json=approval).status_code == 200
        assert restarted.get(f"{path}/download").status_code == 409


def test_image_dimensions_allow_only_minor_rounding():
    corrected, actual = verified_png(png((1920, 1088)), (1920, 1080))
    assert actual == [1920, 1088]
    with Image.open(io.BytesIO(corrected)) as image:
        assert image.size == (1920, 1080)
    with pytest.raises(RuntimeError, match="画幅"):
        verified_png(png((1536, 1536)), (1920, 1080))


def test_ark_model_not_found_tries_compatible_default_fallback(monkeypatch):
    seen = []
    real_client = httpx.Client

    def answer(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload)
        if payload["model"] == IMAGE_MODEL:
            return httpx.Response(404, json={"error": {"code": "InvalidEndpointOrModel.NotFound"}})
        return httpx.Response(200, json={
            "model": FALLBACK_MODEL, "data": [{"b64_json": base64.b64encode(png((1536, 1536))).decode()}],
        })

    monkeypatch.setattr(provider.httpx, "Client", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(answer),
    ))
    settings = ImageSettings(ARK_URL, IMAGE_MODEL, "")
    payload = {**image_parameters(IMAGE_MODEL, "1536x1536"), "prompt": "Linen shirt"}
    progress = []
    generated = request_ark_image(settings, "test-only", payload, progress.append, allow_fallback=True)
    assert [item["model"] for item in seen] == [IMAGE_MODEL, FALLBACK_MODEL]
    assert seen[1]["prompt"] == seen[0]["prompt"]
    assert "background" not in seen[1] and "output_format" not in seen[1]
    assert generated["parameters"]["model"] == generated["provider_model"] == FALLBACK_MODEL
    assert any("尝试 Seedream 4.0" in entry for entry in progress)


def test_ark_custom_endpoint_404_reports_provider_code_without_retry_or_raw_text(monkeypatch):
    calls = []
    real_client = httpx.Client

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return httpx.Response(404, headers={"X-Request-ID": "ark-example-123"}, json={
            "error": {"code": "InvalidEndpointOrModel.NotFound", "message": "Do not expose this upstream text."},
        })

    monkeypatch.setattr(provider.httpx, "Client", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(answer),
    ))
    endpoint = "ep-example-123"
    settings = ImageSettings(ARK_URL, IMAGE_MODEL, "")
    with pytest.raises(RuntimeError, match=r"404.*InvalidEndpointOrModel.NotFound.*ep-example-123") as info:
        request_ark_image(settings, "test-only", {**image_parameters(endpoint, "1536x1536"), "prompt": "Linen shirt"},
                          lambda _: None, allow_fallback=False)
    assert calls == [endpoint]
    assert "ark-example-123" in str(info.value)
    assert "Do not expose" not in str(info.value)


@pytest.mark.parametrize(("model", "code", "expected_hint", "expected_calls"), [
    (IMAGE_MODEL, "SetLimitExceeded", "「开通管理」", 1),
    ("ep-example-123", "SetLimitExceeded", "接入点详情", 1),
    (IMAGE_MODEL, "ModelAccountIpmRateLimitExceeded", "请稍后重试", 2),
])
def test_ark_distinguishes_usage_caps_from_rate_limits(monkeypatch, model, code, expected_hint, expected_calls):
    called_models = []
    real_client = httpx.Client

    def answer(request: httpx.Request) -> httpx.Response:
        called_models.append(json.loads(request.content)["model"])
        return httpx.Response(429, headers={"X-Request-ID": "ark-limit-123"}, json={"error": {"code": code}})

    monkeypatch.setattr(provider.httpx, "Client", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(answer),
    ))
    monkeypatch.setattr(provider.time, "sleep", lambda _seconds: None)
    settings = ImageSettings(ARK_URL, IMAGE_MODEL, "")
    payload = {**image_parameters(model, "1536x1536"), "prompt": "Linen shirt"}
    progress = []
    with pytest.raises(RuntimeError, match=expected_hint) as info:
        request_ark_image(settings, "test-only", payload, progress.append, allow_fallback=model == IMAGE_MODEL)
    assert called_models == [model] * expected_calls
    assert len(progress) == expected_calls - 1
    assert f"HTTP 429 / {code}" in str(info.value)
    assert "ark-limit-123" in str(info.value)
