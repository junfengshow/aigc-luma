import base64
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from urllib.parse import urlsplit

import httpx


IMAGE_MODEL = "doubao-seedream-5-5-261028"
FALLBACK_MODEL = "doubao-seedream-4-0-260415"
IMAGE_MODELS = {
    IMAGE_MODEL: "Seedream 5.5",
    "doubao-seedream-5-0-flash-260915": "Seedream 5.0 Flash",
    FALLBACK_MODEL: "Seedream 4.0",
}
ARK_URL = "https://ark.cn-beijing.volces.com/api/v3"
RETRYABLE_STATUS = {429, 502, 503, 504}
MODEL_UNAVAILABLE = {"InvalidEndpointOrModel.NotFound", "ModelNotOpen"}
USAGE_LIMIT_CODE = "SetLimitExceeded"


@dataclass(frozen=True)
class ImageSettings:
    base_url: str
    model: str
    env_key: str = field(repr=False)

    @classmethod
    def from_env(cls) -> "ImageSettings":
        base_url = os.getenv("AIGC_IMAGE_BASE_URL", "").strip().rstrip("/") or ARK_URL
        model = os.getenv("AIGC_IMAGE_MODEL", "").strip() or IMAGE_MODEL
        key = os.getenv("AIGC_IMAGE_API_KEY", "").strip()
        if not key and urlsplit(base_url).hostname == "ark.cn-beijing.volces.com":
            key = os.getenv("ARK_API_KEY", "").strip()
        return cls(base_url, model, key)

    @property
    def scope(self) -> str:
        return sha256(f"images:{self.base_url}".encode()).hexdigest()

    @property
    def is_ark(self) -> bool:
        return urlsplit(self.base_url).hostname == "ark.cn-beijing.volces.com"

    def public(self) -> dict:
        return {
            "model": self.model, "ready": bool(self.env_key), "credential_scope": self.scope,
            "model_options": IMAGE_MODELS if self.is_ark else {},
        }


def image_parameters(model: str, size: str) -> dict:
    parameters = {"model": model, "size": size, "response_format": "b64_json", "watermark": True}
    if model.startswith("doubao-seedream-5-5-"):
        parameters.update(output_format="png", background="opaque")
    elif model.startswith(("doubao-seedream-5-0-pro-", "doubao-seedream-5-0-flash-")):
        parameters["output_format"] = "png"
    return parameters


def ark_error_code(response: httpx.Response) -> str:
    try:
        code = response.json()["error"]["code"]
    except (ValueError, TypeError, KeyError):
        return ""
    return code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", code) else ""


def post_image_request(
    client: httpx.Client, settings: ImageSettings, key: str, payload: dict, on_progress: Callable[[str], None],
) -> httpx.Response:
    for attempt in range(2):
        try:
            response = client.post(
                f"{settings.base_url}/images/generations",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if attempt == 1:
                raise RuntimeError("无法连接火山方舟，请检查网络后再试。") from None
        except httpx.TimeoutException:
            raise RuntimeError("等待火山方舟生成超时，可在工作台重试该版本。") from None
        except httpx.RequestError:
            raise RuntimeError("火山方舟连接中断，可在工作台重试该版本。") from None
        else:
            # 用量上限需要在控制台调整，直接返回供工作台显示。
            if response.status_code == 429 and settings.is_ark and ark_error_code(response) == USAGE_LIMIT_CODE:
                return response
            if response.status_code not in RETRYABLE_STATUS or attempt == 1:
                return response
        on_progress("生图服务暂不可用，正在重试")
        time.sleep(2)
    raise RuntimeError("火山方舟生图未完成。")


def request_ark_image(
    settings: ImageSettings, key: str, payload: dict, on_progress: Callable[[str], None],
    allow_fallback: bool = False,
) -> dict:
    requested_model = payload["model"]
    with httpx.Client(timeout=httpx.Timeout(150.0, connect=10.0)) as client:
        response = post_image_request(client, settings, key, payload, on_progress)
        if (
            allow_fallback and settings.is_ark and requested_model == IMAGE_MODEL
            and response.status_code == 404 and ark_error_code(response) in MODEL_UNAVAILABLE
        ):
            # 只在预设型号明确不可用时换用兼容型号。用户选择的型号或接入点按原值调用。
            on_progress("Seedream 5.5 暂不可用，正在尝试 Seedream 4.0")
            parameters = image_parameters(FALLBACK_MODEL, payload["size"])
            payload = {**parameters, **{key: payload[key] for key in ("prompt", "image") if key in payload}}
            response = post_image_request(client, settings, key, payload, on_progress)

    request_id = response.headers.get("x-request-id") or response.headers.get("x-tt-logid")
    if not response.is_success:
        code = ark_error_code(response)
        status = response.status_code
        detail = {
            400: "请检查参数或参考图。",
            401: "请检查火山方舟 API Key。",
            403: "请确认当前账号已开通模型服务。",
            404: "请在「设置 → 图像模型」选择已开通的型号，或填写有权限的推理接入点 ID（ep- 开头）。",
            429: "请求达到限流，请稍后重试。",
        }.get(status, "可在工作台重试该版本。")
        if code == "InvalidEndpointOrModel.ModelIDAccessDisabled":
            detail = "当前账号限制通过 Model ID 调用。请在「图像模型」填写有权限的推理接入点 ID（ep- 开头）。"
        elif code == USAGE_LIMIT_CODE and settings.is_ark:
            if payload["model"].startswith("ep-"):
                detail = "已触发推理接入点用量上限，请在方舟控制台的接入点详情中检查并调整上限。"
            else:
                detail = "已触发模型用量上限，请在方舟控制台「开通管理」检查该模型的剩余用量和安心体验模式。"
        model = f"{requested_model} → {payload['model']}" if requested_model != payload["model"] else requested_model
        diagnostic = f"HTTP {status}" + (f" / {code}" if code else "")
        request_note = f" 请求 ID：{request_id}" if request_id and re.fullmatch(r"[A-Za-z0-9_-]{8,150}", request_id) else ""
        raise RuntimeError(f"火山方舟生图失败（{diagnostic}，模型 {model}）。{detail}{request_note}")
    try:
        data = response.json()
        raw = base64.b64decode(data["data"][0]["b64_json"], validate=True)
    except (ValueError, TypeError, KeyError, IndexError):
        raise RuntimeError("火山方舟未返回可读取的图片。") from None
    return {
        "image": raw, "provider_model": data.get("model") or payload["model"], "request_id": request_id,
        "parameters": {key: value for key, value in payload.items() if key not in {"prompt", "image"}},
    }
