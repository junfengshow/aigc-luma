import base64
import io
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from PIL import Image, PngImagePlugin

from .models import AI_LABEL, IMAGE_SIZES
from .provider import ImageSettings, request_ark_image


class ImageState(TypedDict, total=False):
    payload: dict
    image: bytes
    provider_model: str
    request_id: str | None
    received_size: list[int]
    parameters: dict


def verified_png(raw: bytes, target: tuple[int, int]) -> tuple[bytes, list[int]]:
    try:
        with Image.open(io.BytesIO(raw)) as source:
            width, height = source.size
            if source.format not in {"PNG", "JPEG"} or width * height > 12_000_000:
                raise RuntimeError("模型返回的图片格式或尺寸不符合要求。")
            if abs(width / height / (target[0] / target[1]) - 1) > 0.02:
                raise RuntimeError("模型返回的图片画幅与请求不符，可重新生成。")
            if "A" in source.getbands() or "transparency" in source.info:
                rgba = source.convert("RGBA")
                image = Image.new("RGB", source.size, "#f3f3f0")
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = source.convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise RuntimeError("模型返回的图片无法解码。") from None
    # 画幅只存在像素取整差异时，保留画面边缘并统一到交付尺寸。
    if image.size != target:
        image = image.resize(target, Image.Resampling.LANCZOS)
    metadata = PngImagePlugin.PngInfo()
    metadata.add_itxt("Description", f"{AI_LABEL} / AI-generated illustration")
    stream = io.BytesIO()
    image.save(stream, format="PNG", pnginfo=metadata)
    return stream.getvalue(), [width, height]


def generate_image(
    version: dict, settings: ImageSettings, key: str, reference: bytes | None,
    emit: Callable[[str], None], allow_fallback: bool = False,
) -> ImageState:
    def prepare(_: ImageState) -> dict:
        emit("准备画幅、提示词与参考图")
        payload = {**version["parameters"], "prompt": version["prompt"]}
        if reference is not None:
            payload["image"] = f"data:image/png;base64,{base64.b64encode(reference).decode('ascii')}"
        return {"payload": payload}

    def generate(state: ImageState) -> dict:
        emit("等待 Seedream 返回图片")
        return request_ark_image(settings, key, state["payload"], emit, allow_fallback)

    def verify(state: ImageState) -> dict:
        emit("校验图片画幅和 PNG 文件")
        png, received_size = verified_png(state["image"], IMAGE_SIZES[version["kind"]])
        return {"image": png, "received_size": received_size}

    graph = StateGraph(ImageState)
    graph.add_node("prepare", prepare)
    graph.add_node("generate", generate)
    graph.add_node("verify", verify)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "generate")
    graph.add_edge("generate", "verify")
    graph.add_edge("verify", END)
    return graph.compile().invoke({})
