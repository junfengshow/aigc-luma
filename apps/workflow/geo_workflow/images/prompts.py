from .models import ImageRequest


def build_prompt(project: dict, kind: str, color: str | None, scene: str | None, body: ImageRequest) -> str:
    product = project["product"]
    specs = ", ".join(f"{key}: {value}" for key, value in product["visual_facts"].items())
    constraints = f"Item: {product['name']}. Category: {product['category']}. Confirmed visual specifications: {specs or 'use the named item only'}."
    if color:
        constraints += f" The item must be {color}."
    constraints += " Show one item. Do not add logos, lettering, unlisted accessories, certifications, or performance claims."
    if body.action == "revise":
        return (
            f"Edit the supplied AI reference image. {constraints} Preserve the design, silhouette, material appearance, and studio framing. "
            f"Review finding: {body.issue}. Requested visual correction: {body.instruction}. "
            "Apply the correction without changing the confirmed specifications. Keep the entire item in the square frame."
        )
    if kind == "banner":
        keywords = [word for word in (scene or "").lower().split() if len(word) > 3]
        heading = next((title for title in project.get("headings", {}).get("blog", [])
                        if any(word in title.lower() for word in keywords)), None)
        angle = f"Editorial section: {heading}. " if heading else ""
        return (
            f"Create a 16:9 editorial hero for '{project['titles']['blog']}' in this setting: {scene}. "
            f"{angle}{constraints} Use the supplied approved image as the design reference. "
            "Match the visible construction, silhouette and material appearance. Change the color and setting as specified. "
            "Use natural light, an uncluttered composition, and space for an editorial crop."
        )
    return (
        f"Create a 1:1 ecommerce studio image for '{project['titles']['product']}'. {constraints} "
        "Use a restrained neutral background, even lighting and a clear front-facing view. "
        "Show the entire item with space at all edges and render the material texture clearly."
    )
