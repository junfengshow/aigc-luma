from pydantic import JsonValue

from .models import Claim, ProductInput


CORE_SPECIFICATIONS = {
    "type": "Product type", "material": "Material", "fit": "Fit", "capacity": "Capacity",
    "lid": "Lid", "colors": "Colors", "sizes": "Sizes", "price": "Price", "care": "Care",
}


def fact_catalog(source: ProductInput) -> dict[str, JsonValue]:
    facts: dict[str, JsonValue] = {
        "brand.name": source.brand.name,
        "product.name": source.product.name,
        "product.category": source.product.category,
    }
    if source.product.target_scenarios:
        facts["product.target_scenarios"] = source.product.target_scenarios

    def collect(path: str, value: JsonValue) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                collect(f"{path}.{key}", item)
        elif value not in (None, "", []):
            facts[path] = value

    collect("product.facts", source.product.facts)
    return facts


def specification_claims(facts: dict[str, JsonValue]) -> list[Claim]:
    entries = []
    value_path, currency_path = "product.facts.price.value", "product.facts.price.currency"
    combined_price = value_path in facts and currency_path in facts
    for field, label in CORE_SPECIFICATIONS.items():
        prefix = f"product.facts.{field}"
        if field == "price" and combined_price:
            entries.append((label, f"{facts[currency_path]} {facts[value_path]}", [value_path, currency_path]))
        else:
            for path, value in facts.items():
                if path == prefix or path.startswith(f"{prefix}."):
                    suffix = path.removeprefix(prefix).lstrip(".").replace(".", " ")
                    entries.append((f"{label} ({suffix})" if suffix else label, value, [path]))
    if "product.target_scenarios" in facts:
        entries.append(("Intended use", facts["product.target_scenarios"], ["product.target_scenarios"]))

    claims = []
    for label, value, paths in entries:
        text = ", ".join(str(item) for item in value) if isinstance(value, list) else str(value)
        quote = f"{label}: {' '.join(text.split())}"
        claims.append(Claim(page="product", quote=quote, paths=paths, verdict="supported",
                            reason="Rendered directly from the supplied JSON."))
    return claims


def resolve_fact_path(path: str, facts: dict[str, JsonValue]) -> str:
    # 优先匹配真实路径，再处理模型常见的容器前缀或已知字段位置误写。
    if path in facts:
        return path
    key = path.removeprefix("facts.")
    if key in facts:
        return key
    if key == "product.facts.target_scenarios" and "product.target_scenarios" in facts:
        return "product.target_scenarios"
    return path


def normalize_claim_sources(claim: Claim, facts: dict[str, JsonValue]) -> Claim:
    paths = list(dict.fromkeys(resolve_fact_path(path, facts) for path in claim.paths))
    return claim.model_copy(update={"paths": paths})


def has_fact_sources(claim: Claim, facts: dict[str, JsonValue]) -> bool:
    return bool(claim.paths) and all(path in facts for path in claim.paths)
