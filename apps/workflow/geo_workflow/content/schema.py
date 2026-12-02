import re

from .models import Draft, ProductInput


def schema_documents(source: ProductInput, draft: Draft, site_url: str | None) -> dict[str, dict]:
    paths = source.paths()
    product_facts = source.product.facts
    blog = {
        "@context": "https://schema.org", "@type": "BlogPosting",
        "headline": draft.blog.title, "description": draft.blog.meta_description, "inLanguage": "en",
    }
    product = {
        "@context": "https://schema.org", "@type": "Product",
        "name": source.product.name, "sku": source.product.id, "category": source.product.category,
        "brand": {"@type": "Brand", "name": source.brand.name},
        "description": draft.product.meta_description,
    }
    for field in ("material", "color"):
        value = product_facts.get("colors" if field == "color" else field)
        if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            product[field] = ", ".join(value)
        elif isinstance(value, str) and value:
            product[field] = value
    price = product_facts.get("price")
    # 价格数值和货币必须同时有效，才输出 Offer。
    if isinstance(price, dict) and type(price.get("value")) in (int, float) and price["value"] >= 0:
        currency = price.get("currency")
        if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency):
            product["offers"] = {"@type": "Offer", "price": price["value"], "priceCurrency": currency}
    if site_url:
        blog["url"] = f"{site_url}{paths.blog}"
        product["url"] = f"{site_url}{paths.product_page}"
    return {"blog": blog, "product": product}
