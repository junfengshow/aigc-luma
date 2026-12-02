import re
from typing import Literal

from pydantic import BaseModel, Field, JsonValue, PrivateAttr, field_validator

Scenario = Literal["normal", "unsupported", "missing"]
PageName = Literal["blog", "product"]
Mode = Literal["demo", "live"]
PAGES: tuple[PageName, PageName] = ("blog", "product")
BLOG_WORDS = (1200, 1500)
PRODUCT_WORDS = (250, 400)
MIN_FAQ = 3
SAFE_PATH = re.compile(r"/[A-Za-z0-9][A-Za-z0-9._~/-]*")


class Brand(BaseModel):
    name: str = Field(min_length=1)


class Product(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    facts: dict[str, JsonValue] = Field(min_length=1)
    target_scenarios: list[str] = Field(default_factory=list)


class Paths(BaseModel):
    blog: str
    product_page: str

    @field_validator("blog", "product_page")
    @classmethod
    def validate_path(cls, value: str) -> str:
        if not SAFE_PATH.fullmatch(value) or any(part in {".", "..", ""} for part in value[1:].split("/")):
            raise ValueError("请使用站内路径，例如 /products/everyday-linen-shirt")
        return value


class BlogRequest(BaseModel):
    topic: str | None = None


class ContentRequests(BaseModel):
    blog: BlogRequest = Field(default_factory=BlogRequest)


class ProductInput(BaseModel):
    dataset_id: str | None = None
    brand: Brand
    product: Product
    target_audience: str | None = None
    content_requests: ContentRequests = Field(default_factory=ContentRequests)
    suggested_paths: Paths | None = None
    unsupported_claims: list[str] = Field(default_factory=list)
    test_scenarios: dict[str, str] = Field(default_factory=dict)

    def paths(self) -> Paths:
        if self.suggested_paths:
            return self.suggested_paths
        slug = re.sub(r"[^a-z0-9]+", "-", self.product.name.lower()).strip("-")
        return Paths(blog=f"/blog/how-to-choose-{slug or 'a-product'}", product_page=f"/products/{slug or 'product'}")


class Brief(BaseModel):
    angle: str
    headings: list[str]
    questions: list[str]


class Plan(BaseModel):
    blog: Brief
    product: Brief


class FAQ(BaseModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)


class DraftPage(BaseModel):
    title: str = Field(min_length=1)
    body: str = Field(min_length=1)
    meta_title: str = Field(min_length=1)
    meta_description: str = Field(min_length=1)
    faq: list[FAQ]
    _confirmed_specs: str = PrivateAttr(default="")

    def markdown(self, include_specs: bool = True) -> str:
        faq = "\n\n".join(f"### {item.question}\n\n{item.answer}" for item in self.faq)
        parts = [f"# {self.title}", self.body.strip()]
        if include_specs and self._confirmed_specs:
            parts.append(self._confirmed_specs)
        if faq:
            parts.extend(["## Frequently asked questions", faq])
        return "\n\n".join(parts)


class Draft(BaseModel):
    blog: DraftPage
    product: DraftPage


class Edit(BaseModel):
    page: PageName
    before: str
    after: str
    reason: str


class Polished(BaseModel):
    edits: list[Edit]


class Repairs(BaseModel):
    edits: list[Edit]


class Claim(BaseModel):
    page: PageName
    quote: str = Field(min_length=1)
    paths: list[str]
    verdict: Literal["supported", "unsupported", "not_claim"]
    reason: str


class Audit(BaseModel):
    claims: list[Claim]


class Decision(BaseModel):
    action: Literal["lookup_facts", "request_revision", "complete_review"]
    paths: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1, max_length=240)


class Issue(BaseModel):
    page: PageName
    code: str
    message: str
    quote: str | None = None


class Check(BaseModel):
    id: str
    label: str
    passed: bool
    detail: str


class Review(BaseModel):
    claims: list[Claim]
    checks: list[Check]
    issues: list[Issue]
