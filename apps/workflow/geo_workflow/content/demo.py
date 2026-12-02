import re

from pydantic import BaseModel

from ..data import DATA_DIR
from .models import Audit, Claim, Decision, Draft, DraftPage, Edit, FAQ, Plan, Polished, Repairs

COPY_DIR = DATA_DIR / "demo"
BLOG_BEFORE = "Choosing the perfect option can be an overwhelming journey."
BLOG_AFTER = "Start with the constraint you run into most often."
PRODUCT_BEFORE = "This product is designed with your everyday routine in mind."
PRODUCT_AFTER = "Compare these specifications with one item you already use."
SAMPLES = {
    "luma": {
        "blog_title": "How to Choose a Linen Shirt for Work, Travel, and Everyday Wear",
        "product_title": "LUMA Everyday Linen Shirt",
        "blog_meta": "Compare linen shirt fit, layering, packing, colour and care for a real workweek, a trip and time off.",
        "product_meta": "Compare the LUMA Everyday Linen Shirt in 100% linen with a relaxed fit and two colours.",
        "blog_faq": [
            ("What should I check first when shopping for a linen shirt?",
             "Start with fit in motion and the layers you will wear. Reach for a bag, sit down, and check the shoulders with your normal layers in place."),
            ("How do I plan for creases when travelling?",
             "Check the garment's care instructions and where you can hang it after arrival. Decide how much visible creasing suits the occasion."),
            ("How can I compare a relaxed style with my current shirt?",
             "Use the seller's measurement method if it is available. Measure a shirt you already own in the same way, then check where you want more room."),
        ],
        "product_faq": [
            ("What is the fit of this shirt?",
             "It has a relaxed fit. Check your own measurements and think about the layers you will wear when deciding how much room you want."),
            ("Which colours and sizes can I compare?",
             "The listed colours are White and Light Blue. The listed sizes are S, M, L and XL. Use a familiar garment as a reference when comparing sizes."),
            ("What kind of occasions is it intended for?",
             "The listed scenarios are work and commute, travel, and weekends. Try it with the pieces you would normally wear for your most frequent scenario."),
        ],
    },
    "orbit": {
        "blog_title": "How to Choose a Reusable Water Bottle for Work and Everyday Travel",
        "product_title": "ORBIT Daily Steel Bottle",
        "blog_meta": "Compare capacity, lid style, carrying space and cleaning before choosing a reusable bottle for work or daily travel.",
        "product_meta": "Compare the 600 mL ORBIT Daily Steel Bottle, made of stainless steel with a screw-top lid.",
        "blog_faq": [
            ("What capacity should I start with?",
             "Start with the volume you usually drink between refills. Compare the size and weight of a filled bottle with your carrying space."),
            ("How do I choose between lid styles?",
             "Think about when you open the bottle and whether both hands are usually free. Check how the lid opens and how you intend to wash it."),
            ("What should I measure for a bag pocket or holder?",
             "Measure the narrowest point and leave room to take the bottle out. Compare those measurements with the published dimensions of each option."),
        ],
        "product_faq": [
            ("What are the capacity and lid type?",
             "The bottle holds 600 mL and has a screw-top lid. Compare that capacity with the time between refill stops on your usual route."),
            ("What material and finishes are listed?",
             "It is made of stainless steel. The listed finishes are Forest Green and Silver. Choose the one that is easiest to recognise among your other belongings."),
            ("What settings is the bottle intended for?",
             "The listed settings are an office desk, a daily commute and day trips. Compare how often you will open it and where the next refill is available."),
        ],
    },
}


class DemoModel:
    """本地模式读取预置内容和工具动作，使用与在线模型相同的图和最终核验。"""

    def __init__(self, dataset: str):
        self.sample = SAMPLES[dataset]
        self.blog_body = (COPY_DIR / f"{dataset}-blog.md").read_text(encoding="utf-8").strip()
        self.product_body = (COPY_DIR / f"{dataset}-product.md").read_text(encoding="utf-8").strip()

    def complete[T: BaseModel](self, step: str, schema: type[T], data: dict) -> T:
        handlers = {
            "plan": self.plan, "draft": self.draft, "audit": self.audit,
            "decide": self.decide, "revise": self.revise, "repair": self.repair, "polish": self.polish,
        }
        return schema.model_validate(handlers[step](data))

    def plan(self, data: dict) -> Plan:
        return Plan.model_validate({
            "blog": {
                "angle": self.sample["blog_title"],
                "headings": re.findall(r"^## (.+)", self.blog_body, re.MULTILINE),
                "questions": [question for question, _ in self.sample["blog_faq"]],
            },
            "product": {
                "angle": f"Who should consider the {self.sample['product_title']}?",
                "headings": re.findall(r"^## (.+)", self.product_body, re.MULTILINE),
                "questions": [question for question, _ in self.sample["product_faq"]],
            },
        })

    def draft(self, data: dict) -> Draft:
        facts = data["facts"]
        price = facts.get("product.facts.price.value")
        currency = facts.get("product.facts.price.currency")
        care = facts.get("product.facts.care")
        body = self.product_body.replace("{{PRICE}}", f"Listed price: {currency} {price}." if price is not None and currency else "")
        body = body.replace("{{CARE}}", f"Care: {care}" if care else "")
        body = re.sub(r"\n{3,}", "\n\n", body)
        return Draft(
            blog=self.page("blog", f"{BLOG_BEFORE}\n\n{self.blog_body}"),
            product=self.page("product", f"{PRODUCT_BEFORE}\n\n{body}"),
        )

    def page(self, name: str, body: str) -> DraftPage:
        return DraftPage(
            title=self.sample[f"{name}_title"], body=body,
            meta_title=self.sample[f"{name}_title"], meta_description=self.sample[f"{name}_meta"],
            faq=[FAQ(question=question, answer=answer) for question, answer in self.sample[f"{name}_faq"]],
        )

    def audit(self, data: dict) -> Audit:
        product = data["pages"]["product"]
        claims = []
        for path, value in data["facts"].items():
            if path.endswith(".price.currency"):
                continue
            paths = [path]
            if path.endswith(".price.value"):
                value = f"{data['facts'].get('product.facts.price.currency')} {value}"
                paths.append("product.facts.price.currency")
            if isinstance(value, list) and len(value) > 1:
                prefix = ", ".join(value[:-1])
                variants = [", ".join(value), f"{prefix} and {value[-1]}", f"{prefix}, and {value[-1]}"]
            else:
                variants = [", ".join(value) if isinstance(value, list) else str(value)]
            match = re.search("|".join(re.escape(variant) for variant in variants), product, re.IGNORECASE)
            if match:
                claims.append(Claim(
                    page="product", quote=match.group(), paths=paths, verdict="supported",
                    reason="This wording matches the supplied source value.",
                ))
        probe = re.search(r"(?m)^The product offers .+$", product)
        if probe:
            claims.append(Claim(page="product", quote=probe.group(), paths=[], verdict="unsupported",
                                reason="No confirmed product facts support the inserted selling points."))
        return Audit(claims=claims)

    def decide(self, data: dict) -> Decision:
        if data["issues"]:
            unsupported = next((issue for issue in data["issues"] if issue["code"] == "unsupported"), None)
            if unsupported and not data["previous_lookup"] and data["remaining_lookups"]:
                phrase = unsupported["message"].split(" offers ", 1)[-1].split(",", 1)[0]
                field = re.sub(r"[^a-zA-Z0-9]+", "_", phrase.lower()).strip("_")
                return Decision(action="lookup_facts", paths=[f"product.facts.{field}"],
                                summary="草稿含未确认卖点，先查询商品 JSON 中的对应字段。")
            return Decision(action="request_revision", summary="根据事实来源或结构检查结果修订草稿。")
        return Decision(action="complete_review", summary="现有检查通过，继续到下一阶段。")

    def repair(self, data: dict) -> Repairs:
        return Repairs(edits=[
            Edit(page="product", before=item["quote"], after="", reason="Remove the unsupported statement.")
            for item in data["issues"]
            if (item.get("quote") or "").startswith("The product offers ")
        ])

    def revise(self, data: dict) -> Draft:
        draft = Draft.model_validate(data["draft"])
        draft.product.body = re.sub(r"(?m)^The product offers .+$", "", draft.product.body).strip()
        return draft

    def polish(self, data: dict) -> Polished:
        return Polished(edits=[
            Edit(page="blog", before=BLOG_BEFORE, after=BLOG_AFTER, reason="Give the reader a concrete starting point."),
            Edit(page="product", before=PRODUCT_BEFORE, after=PRODUCT_AFTER, reason="Replace a generic benefit with a practical comparison."),
        ])
