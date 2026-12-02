from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, StringConstraints


AI_LABEL = "AI 视觉示意"
IMAGE_SIZES = {"product": (1536, 1536), "banner": (1920, 1080)}
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=360)]
ImageModelId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{1,120}$")]


class ImageRequest(BaseModel):
    action: Literal["product", "revise", "banner"]
    model: ImageModelId | None = None
    color: Text | None = None
    scene: Text | None = None
    reference_id: UUID | None = None
    issue: Text | None = None
    instruction: Text | None = None


class Approval(BaseModel):
    caption: Text
    alt: Text
    reviewed: Literal[True]
