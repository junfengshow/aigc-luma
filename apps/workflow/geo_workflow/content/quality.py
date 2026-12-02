from .facts import CORE_SPECIFICATIONS, fact_catalog, has_fact_sources, normalize_claim_sources, specification_claims
from .manuscript import MARKDOWN, claim_text, count_words, has_product_link
from .models import BLOG_WORDS, MIN_FAQ, PAGES, PRODUCT_WORDS, Audit, Check, Claim, Draft, Issue, ProductInput, Review


def check_draft(draft: Draft, audit: Audit, source: ProductInput, probe: str | None) -> Review:
    issue_list: list[Issue] = []
    checks: list[Check] = []
    claims: list[Claim] = []
    facts = fact_catalog(source)
    deterministic_claims = [
        claim for claim in specification_claims(facts) if claim.quote in draft.product._confirmed_specs
    ]

    for name, limits in zip(PAGES, (BLOG_WORDS, PRODUCT_WORDS), strict=True):
        page = getattr(draft, name)
        markdown = page.markdown()
        words = count_words(markdown)
        tokens = MARKDOWN.parse(markdown)
        headings = [token.tag for token in tokens if token.type == "heading_open"]
        questions = {item.question.strip().casefold() for item in page.faq}
        page_checks = [
            ("words", "英文词数", limits[0] <= words <= limits[1],
             f"{words} 词，要求 {limits[0]}–{limits[1]} 词"),
            ("headings", "标题结构", headings.count("h1") == 1 and headings.count("h2") >= 2,
             "使用一个 H1，正文和 FAQ 使用 H2"),
            ("faq", "FAQ", len(questions) >= MIN_FAQ, f"{len(questions)} 组，要求至少 {MIN_FAQ} 组"),
        ]
        if name == "blog":
            product_path = source.paths().product_page
            page_checks.append(("link", "商品站内链接", has_product_link(markdown, product_path), product_path))
        for code, label, passed, detail in page_checks:
            checks.append(Check(id=f"{name}.{code}", label=f"{'Blog' if name == 'blog' else '详情页'} · {label}",
                                passed=passed, detail=detail))
            if not passed:
                issue_list.append(Issue(page=name, code=code, message=detail))

    # 条件 1，报告只接受成稿中的原句。条件 2，所有引用路径必须确实存在。
    seen: set[tuple[str, str]] = set()
    if probe and probe in claim_text(draft.product):
        audit = Audit(claims=[
            Claim(page="product", quote=probe, paths=[], verdict="unsupported",
                  reason="The injected selling points have no source in the product JSON."),
            *audit.claims,
        ])
    for claim in [*deterministic_claims, *audit.claims]:
        key = (claim.page, claim.quote)
        if claim.verdict == "not_claim" or key in seen or claim.quote not in claim_text(getattr(draft, claim.page)):
            continue
        seen.add(key)
        claim = normalize_claim_sources(claim, facts)
        if claim.verdict == "supported" and not has_fact_sources(claim, facts):
            reason = "A cited fact path is missing."
            claims.append(claim.model_copy(update={"verdict": "unsupported", "reason": reason}))
            issue_list.append(Issue(page=claim.page, code="citation", quote=claim.quote, message=f"{claim.quote} — {reason}"))
            continue
        claims.append(claim)
        if claim.verdict == "unsupported":
            issue_list.append(Issue(page=claim.page, code="unsupported", quote=claim.quote, message=f"{claim.quote} — {claim.reason}"))

    # 输入已确认的常见规格，应能在详情页中找到有来源的陈述。
    product_paths = {
        path for claim in claims if claim.page == "product" and claim.verdict == "supported"
        for path in claim.paths
    }
    required_paths = {
        path for path in facts
        if path.startswith("product.facts.") and path.split(".")[2] in CORE_SPECIFICATIONS
    }
    uncovered = sorted(required_paths - product_paths)
    checks.append(Check(id="facts.coverage", label="详情页规格覆盖", passed=not uncovered,
                        detail="已覆盖确认规格" if not uncovered else "缺少 " + "、".join(uncovered)))
    for path in uncovered:
        issue_list.append(Issue(page="product", code="coverage", message=f"Cover this supplied specification in the product page: {path}"))

    supported = {
        (claim.quote, tuple(sorted(claim.paths))) for claim in claims if claim.verdict == "supported"
    }
    supported_min = min(5, len(facts))
    checks.extend([
        Check(id="facts.supported", label="无依据商品主张", passed=not any(issue.code == "unsupported" for issue in issue_list),
              detail=f"核对 {len(claims)} 条主张"),
        Check(id="facts.sources", label="证据引用有效性", passed=not any(issue.code == "citation" for issue in issue_list),
              detail="引用须能定位到商品 JSON 字段"),
        Check(id="facts.traceability", label="商品事实追溯", passed=len(supported) >= supported_min,
              detail=f"{len(supported)} 条已找到来源，要求至少 {supported_min} 条"),
    ])
    if len(supported) < supported_min:
        issue_list.append(Issue(page="product", code="traceability",
                                message=f"Show at least {supported_min} distinct sourced product claims across both pages."))
    return Review(claims=claims, checks=checks, issues=issue_list)
