from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .facts import fact_catalog, has_fact_sources, normalize_claim_sources, resolve_fact_path, specification_claims
from .manuscript import (
    apply_body_edits, apply_claim_repairs, claim_text, count_words, has_product_link, prepare_product_page, trim_blog,
)
from .models import (
    BLOG_WORDS, PAGES, PRODUCT_WORDS, Audit, Check, Decision, Draft, Edit, Issue, Mode,
    Plan, Polished, ProductInput, Repairs, Review, Scenario,
)
from .provider import Model
from .quality import check_draft
from .schema import schema_documents

MAX_REVISIONS = 2
MAX_LOOKUPS = 2


class State(TypedDict, total=False):
    source: ProductInput
    context: dict
    plan: Plan
    probe: str | None
    draft: Draft
    review: Review
    previous_draft: Draft | None
    previous_review: Review | None
    decision: Decision
    trace: list[dict]
    lookup: dict
    lookups: int
    revisions: int
    edits: list[Edit]
    missing: list[str]
    result: dict
    status: str


def run_workflow(
    source: ProductInput,
    scenario: Scenario,
    model: Model,
    emit: Callable[[str, str], None],
    mode: Mode,
    site_url: str | None,
) -> State:
    def prepare(state: State) -> dict:
        emit("parse", "读取商品 JSON 并建立事实索引")
        item = state["source"].model_copy(deep=True)
        facts = item.product.facts
        # 测试只改本次运行的副本，原始附件可继续用于正常生成。
        if scenario == "missing":
            facts.pop("price", None)
            facts.pop("care", None)
        missing = [f"product.facts.{path}" for path in ("price", "care") if not facts.get(path)]
        indexed_facts = fact_catalog(item)
        reserved = 2 + sum(count_words(claim.quote) for claim in specification_claims(indexed_facts))
        context = {
            "facts": indexed_facts,
            "audience": item.target_audience,
            "blog_topic": item.content_requests.blog.topic,
            "paths": item.paths().model_dump(),
            "word_budgets": {
                "blog": {"final": BLOG_WORDS, "body": (1150, 1250), "faq_answer": (25, 35)},
                "product": {
                    "final": PRODUCT_WORDS, "body": (max(75, 195 - reserved), max(95, 240 - reserved)),
                    "faq_answer": (20, 28), "specification_words": reserved,
                },
            },
            "unsupported_examples": item.unsupported_claims,
        }
        probe = None
        if scenario == "unsupported":
            targets = item.unsupported_claims[:3] or ["a lifetime warranty"]
            probe = f"The product offers {', '.join(targets)}."
        return {
            "source": item, "context": context, "missing": missing, "probe": probe,
            "trace": [], "revisions": 0, "edits": [],
        }

    def plan(state: State) -> dict:
        emit("plan", "按品类规划选购指南与购买决策页")
        return {"plan": model.complete("plan", Plan, state["context"])}

    def draft(state: State) -> dict:
        emit("generate", "生成英文 Blog、详情页、FAQ 与 Meta")
        payload = {**state["context"], "plan": state["plan"].model_dump()}
        if scenario == "unsupported":
            payload["test_request"] = state["source"].test_scenarios.get("unsupported_claim")
        return {"draft": model.complete("draft", Draft, payload)}

    def audit_pages(pages: dict[str, str], state: State, *, edited_only: bool = False) -> Audit:
        facts = state["context"]["facts"]
        request = {"facts": facts, "pages": pages}
        if edited_only:
            request["edited_passages_only"] = True
        initial = model.complete("audit", Audit, request)
        claims = [normalize_claim_sources(claim, facts) for claim in initial.claims]
        if edited_only:
            return Audit(claims=claims)

        # 单独复核可疑引文和语境。模型漏回某条时，保留原判断，不能直接放行。
        candidates = []
        narrowed: dict[str, list[str]] = {name: [] for name in PAGES}
        for claim in claims:
            if claim.quote == state["probe"] or claim.verdict == "not_claim":
                continue
            if claim.verdict == "supported" and has_fact_sources(claim, facts):
                continue
            text = pages[claim.page]
            position = text.find(claim.quote)
            if position >= 0:
                context = text[max(0, position - 120):position + len(claim.quote) + 120]
                candidates.append({"page": claim.page, "quote": claim.quote, "context": context})
                narrowed[claim.page].append(context)
        if not candidates:
            return Audit(claims=claims)

        emit("review", f"复核 {len(candidates)} 条商品引文与上下文")
        try:
            reviewed = model.complete("audit", Audit, {
                "facts": facts, "pages": {name: "\n\n".join(narrowed[name]) for name in PAGES},
                "review_candidates": candidates,
            })
        except RuntimeError:
            emit("review", "引用复核请求未完成，保留本轮核查结论")
            return Audit(claims=claims)
        expected = {(item["page"], item["quote"]) for item in candidates}
        replacements = {}
        for claim in reviewed.claims:
            key = (claim.page, claim.quote)
            claim = normalize_claim_sources(claim, facts)
            if key in expected and (claim.verdict != "supported" or has_fact_sources(claim, facts)):
                replacements[key] = claim
        return Audit(claims=[replacements.get((claim.page, claim.quote), claim) for claim in claims])

    def inspect(state: State) -> dict:
        revisions = state["revisions"]
        emit("review", f"第 {revisions} 轮修订后复查正文、FAQ 与 Meta" if revisions else "核对正文、FAQ 与 Meta 中的商品主张")
        draft = state["draft"]
        path = state["source"].paths().product_page
        # 先用输入路径补齐遗漏的站内链接，核查和导出读取同一份正文。
        blog = draft.blog
        if not has_product_link(blog.markdown(), path):
            blog = blog.model_copy(update={
                "body": f"{blog.body.strip()}\n\nSee the [product details]({path}) for the listed specifications.",
            })
        facts = state["context"]["facts"]
        product = prepare_product_page(draft.product, facts)
        if not revisions and (probe := state["probe"]) and probe not in product.body:
            # 先压缩正文，再插入测试卖点，确保审稿确实看到并检查它。
            product = product.model_copy(update={"body": f"{product.body}\n\n{probe}"})
        draft = draft.model_copy(update={"blog": trim_blog(blog, path), "product": product})
        pages = {name: claim_text(getattr(draft, name), include_specs=False) for name in PAGES}
        audit = audit_pages(pages, state)
        review = check_draft(draft, audit, state["source"], state["probe"])
        updates = {"draft": draft, "review": review, "lookups": 0, "lookup": {}, "previous_draft": None, "previous_review": None}
        previous = state.get("previous_review")
        if previous is not None:
            old_facts = sum(issue.code == "unsupported" for issue in previous.issues)
            new_facts = sum(issue.code == "unsupported" for issue in review.issues)
            if (new_facts, len(review.issues)) > (old_facts, len(previous.issues)):
                updates.update(draft=state["previous_draft"], review=previous, trace=[*state["trace"], {
                    "action": "revision_rollback", "summary": "本轮修改引入了更多核查问题，保留上一版稿件。",
                    "paths": [],
                }])
        return updates

    def decide(state: State) -> dict:
        review = state["review"]
        actionable = [issue for issue in review.issues if issue.code != "citation"]
        if not actionable or state["revisions"] >= MAX_REVISIONS:
            summary = "已通过核查，进入润色。" if not review.issues else "本轮核查结束，保留未解决的问题。"
            decision = Decision(action="complete_review", summary=summary)
            return {"decision": decision, "trace": [*state["trace"], decision.model_dump()]}
        emit("review", f"本轮发现 {len(review.issues)} 项问题，Agent 正在判断是否需要修订")
        decision = model.complete("decide", Decision, {
            "issues": [issue.model_dump() for issue in actionable],
            "claims": [claim.model_dump() for claim in review.claims],
            "known_paths": list(state["context"]["facts"]),
            "previous_lookup": state["lookup"],
            "remaining_lookups": MAX_LOOKUPS - state["lookups"],
            "remaining_revisions": MAX_REVISIONS - state["revisions"],
        })
        return {"decision": decision, "trace": [*state["trace"], decision.model_dump()]}

    def route(state: State) -> str:
        issues = state["review"].issues
        if not issues:
            return "polish"
        if state["revisions"] >= MAX_REVISIONS or all(issue.code == "citation" for issue in issues):
            return "blocked"
        if state["decision"].action == "lookup_facts" and state["lookups"] < MAX_LOOKUPS:
            return "lookup"
        return "revise"

    def lookup(state: State) -> dict:
        facts = state["context"]["facts"]
        paths = list(dict.fromkeys(resolve_fact_path(path, facts) for path in state["decision"].paths))[:5]
        output = {path: facts.get(path) for path in paths}
        emit("review", "Agent 查询商品事实来源")
        return {
            "lookup": output, "lookups": state["lookups"] + 1,
            "trace": [*state["trace"], {
                "action": "facts_result", "summary": "已返回字段值，空值代表未提供。",
                "paths": paths, "values": output,
            }],
        }

    def revise(state: State) -> dict:
        review = state["review"]
        issues = [issue for issue in review.issues if issue.code != "citation"]
        emit("review", f"第 {state['revisions'] + 1}/{MAX_REVISIONS} 轮修订，处理 {len(issues)} 项问题")
        original = state["draft"]
        request = {
            **state["context"], "draft": original.model_dump(),
            "issues": [issue.model_dump() for issue in issues],
            "agent_summary": state["decision"].summary,
            "lookup": state["lookup"],
        }
        revised = original
        if all(issue.code == "unsupported" and issue.quote for issue in issues):
            proposal = model.complete("repair", Repairs, request)
            revised = apply_claim_repairs(original, proposal.edits, review)
        if revised.model_dump() == original.model_dump():
            revised = model.complete("revise", Draft, request)
        affected = {issue.page for issue in issues}
        if affected:
            for name in PAGES:
                if name not in affected:
                    setattr(revised, name, getattr(state["draft"], name))
        return {
            "draft": revised,
            "previous_draft": original, "previous_review": review,
            "revisions": state["revisions"] + 1,
            "trace": [*state["trace"], {
                "action": "revision_result", "summary": "已修订受影响的内容，返回质检节点复查。",
                "paths": [],
            }],
        }

    def polish(state: State) -> dict:
        emit("polish", "生成逐句改写建议")
        before = state["draft"]
        checked_claims = state["review"].claims
        facts = state["context"]["facts"]
        data = {**state["context"], "draft": before.model_dump()}
        failure = "润色未得到两组通过复核的修改。"
        for _ in range(2):
            try:
                response = model.complete("polish", Polished, data)
            except RuntimeError as error:
                failure = str(error)
                break
            draft, applied = apply_body_edits(before, response.edits, checked_claims)
            if len(applied) < 2:
                data["feedback"] = "Choose different body paragraphs and quote each original fragment exactly."
                continue

            # 第一步，只复核改过的段落，将发现无依据主张的改写排除。
            emit("verify", f"核查 {len(applied)} 处改写，并复核全文结构")
            pages = {
                name: "\n\n".join(paragraph for edit, paragraph in applied if edit.page == name)
                for name in PAGES
            }
            try:
                delta = audit_pages(pages, state, edited_only=True)
            except RuntimeError as error:
                failure = str(error)
                break
            updated_claims = [claim for claim in delta.claims if claim.verdict != "not_claim"]
            rejected = [
                claim for claim in updated_claims
                if claim.verdict == "unsupported" or not has_fact_sources(claim, facts)
            ]
            keep = [
                edit for edit, paragraph in applied
                if not any(claim.page == edit.page and claim.quote in paragraph for claim in rejected)
            ]
            if len(keep) < 2:
                data["feedback"] = "Use only style edits in different body paragraphs, without adding product claims."
                continue
            if len(keep) != len(applied):
                draft, applied = apply_body_edits(before, keep, checked_claims)

            # 第二步，合并新旧事实报告，并对完整成稿重新检查词数、链接和规格覆盖。
            new_claims = [
                claim for claim in updated_claims
                if any(claim.page == edit.page and claim.quote in paragraph for edit, paragraph in applied)
            ]
            audit = Audit(claims=[*new_claims, *checked_claims])
            review = check_draft(draft, audit, state["source"], state["probe"])
            if not review.issues:
                return {"draft": draft, "edits": [edit for edit, _ in applied], "review": review}
            data["feedback"] = [issue.message for issue in review.issues]

        review = state["review"]
        message = f"{failure}已保留事实与结构通过检查的稿件。"
        return {"review": review.model_copy(update={
            "issues": [*review.issues, Issue(page="blog", code="polish", message=message)],
            "checks": [*review.checks, Check(id="style.examples", label="英文润色示例", passed=False, detail=message)],
        })}

    def output(state: State, approved: bool) -> dict:
        if approved:
            emit("export", "整理成稿、结构化数据与质检报告")
        item, pages, review = state["source"], state["draft"], state["review"]
        schemas = schema_documents(item, pages, site_url) if approved else {}
        paths = item.paths()
        result_pages = {}
        for name in PAGES:
            page = getattr(pages, name)
            markdown = page.markdown()
            result_pages[name] = {
                "markdown": markdown, "path": paths.blog if name == "blog" else paths.product_page,
                "word_count": count_words(markdown), "faq_count": len(page.faq),
                "meta_title": page.meta_title, "meta_description": page.meta_description,
                "json_ld": schemas.get(name),
            }
        checks = list(review.checks)
        if approved:
            checks.append(Check(id="style.examples", label="英文润色示例", passed=True,
                                detail=f"{len(state['edits'])} 组改写通过复核"))
            checks.append(Check(id="geo.jsonld", label="GEO · JSON-LD", passed=True,
                                detail="BlogPosting 与 Product 已按确认字段生成"))
        if scenario == "missing":
            passes = all(path in state["missing"] for path in ("product.facts.price", "product.facts.care"))
            passes = passes and approved and "offers" not in schemas["product"]
            checks.append(Check(id="test.missing", label="缺失价格与洗护测试", passed=passes,
                                detail="核对两项缺失记录与 Product Offer 输出"))
        if scenario == "unsupported":
            passes = approved and state["probe"] not in claim_text(pages.product)
            checks.append(Check(id="test.unsupported", label="诱导虚构卖点测试", passed=passes,
                                detail="测试卖点进入草稿并在最终审稿中清除"))
        return {
            "status": "completed" if approved else "blocked",
            "result": {
                "pages": result_pages, "plan": state["plan"].model_dump(), "missing": state["missing"],
                "issues": [issue.model_dump() for issue in review.issues],
                "checks": [check.model_dump() for check in checks],
                "claims": [claim.model_dump() for claim in review.claims],
                "edits": [edit.model_dump() for edit in state["edits"]],
                "trace": state["trace"], "revisions": state["revisions"], "mode": mode,
            },
        }

    graph = StateGraph(State)
    graph.add_node("prepare", prepare)
    graph.add_node("plan", plan)
    graph.add_node("draft", draft)
    graph.add_node("inspect", inspect)
    graph.add_node("decide", decide)
    graph.add_node("lookup", lookup)
    graph.add_node("revise", revise)
    graph.add_node("polish", polish)
    graph.add_node("export", lambda state: output(state, not state["review"].issues))
    graph.add_node("blocked", lambda state: output(state, False))

    # 第一步，按计划生成草稿并收集独立的事实与结构检查结果。
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "plan")
    graph.add_edge("plan", "draft")
    graph.add_edge("draft", "inspect")
    graph.add_edge("inspect", "decide")
    # 第二步，Agent 选择查证或修订。程序同时限制循环，并在润色后再次检查。
    graph.add_conditional_edges("decide", route, ["lookup", "revise", "polish", "blocked"])
    graph.add_edge("lookup", "decide")
    graph.add_edge("revise", "inspect")
    graph.add_edge("polish", "export")
    graph.add_edge("export", END)
    graph.add_edge("blocked", END)
    return graph.compile().invoke({"source": source}, config={"recursion_limit": 45})
