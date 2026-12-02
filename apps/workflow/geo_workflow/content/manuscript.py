import re
from collections import Counter

from markdown_it import MarkdownIt
from pydantic import JsonValue

from .facts import specification_claims
from .models import BLOG_WORDS, MIN_FAQ, PAGES, PRODUCT_WORDS, Claim, Draft, DraftPage, Edit, Review


MARKDOWN = MarkdownIt("commonmark")
WORD = re.compile(r"[A-Za-z0-9]+(?:[’'-][A-Za-z0-9]+)*")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def count_words(markdown: str) -> int:
    return sum(
        len(WORD.findall(child.content))
        for token in MARKDOWN.parse(markdown)
        for child in (token.children or [])
        if child.type in {"text", "code_inline"}
    )


def claim_text(page: DraftPage, include_specs: bool = True) -> str:
    return "\n".join([page.markdown(include_specs), page.meta_title, page.meta_description])


def has_product_link(markdown: str, product_path: str) -> bool:
    return any(
        child.type == "link_open" and child.attrGet("href") == product_path
        for token in MARKDOWN.parse(markdown) for child in (token.children or [])
    )


def trim_blog(page: DraftPage, product_path: str) -> DraftPage:
    low, high = BLOG_WORDS
    words = count_words(page.markdown())
    if words <= high:
        return page

    lines = page.body.splitlines()
    sections: Counter[int] = Counter()
    candidates: list[tuple[int, int, int, int]] = []
    section = 0
    seen_intro = False
    for token in MARKDOWN.parse(page.body):
        if token.level != 0 or token.map is None:
            continue
        start, end = token.map
        if token.type == "heading_open":
            section = start + 1
        elif token.type == "paragraph_open":
            sections[section] += 1
            paragraph = "\n".join(lines[start:end])
            if seen_intro and not has_product_link(paragraph, product_path):
                candidates.append((start, end, section, count_words(paragraph)))
            seen_intro = True
        elif token.type in {"bullet_list_open", "ordered_list_open", "blockquote_open", "fence"}:
            sections[section] += 1

    # 优先删除最接近超出词数的完整段落，同时保留每节内容和商品入口。
    while words > high:
        removable = [item for item in candidates if sections[item[2]] > 1 and 0 < item[3] <= words - low]
        if not removable:
            break
        excess = words - high
        start, end, section, size = min(
            removable, key=lambda item: (item[3] < excess, abs(item[3] - excess)),
        )
        lines[start:end] = [""] * (end - start)
        candidates.remove((start, end, section, size))
        sections[section] -= 1
        words -= size
    compacted = page.model_copy(update={"body": re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()})
    return trim_sentence_tails(compacted, BLOG_WORDS, product_path)


def trim_sentence_tails(page: DraftPage, limits: tuple[int, int], product_path: str | None = None) -> DraftPage:
    low, high = limits
    if count_words(page.markdown()) <= high:
        return page

    lines = page.body.splitlines()
    paragraphs = [
        tuple(token.map) for token in MARKDOWN.parse(page.body)
        if token.type == "paragraph_open" and token.level == 0 and token.map
    ]
    # 余下大段落只从尾部删除完整句子，保留每段首句和商品链接。
    for start, end in reversed(paragraphs):
        paragraph = "\n".join(lines[start:end])
        if product_path and has_product_link(paragraph, product_path):
            continue
        sentences = SENTENCE_BREAK.split(paragraph)
        for size in range(len(sentences) - 1, 0, -1):
            replacement = " ".join(sentences[:size]).splitlines()
            candidate_lines = lines[:start] + replacement + lines[end:]
            candidate = page.model_copy(update={"body": "\n".join(candidate_lines)})
            count = count_words(candidate.markdown())
            if count < low:
                break
            page = candidate
            if count <= high:
                return page
        lines = page.body.splitlines()
    return page


def prepare_product_page(page: DraftPage, facts: dict[str, JsonValue]) -> DraftPage:
    # 第一步，规格由已确认字段直接渲染，不交给模型重写。
    specs = specification_claims(facts)
    page = page.model_copy()
    page._confirmed_specs = "## Confirmed specifications\n\n" + "\n".join(f"- {claim.quote}" for claim in specs) if specs else ""
    low, high = PRODUCT_WORDS
    words = count_words(page.markdown())
    if words <= high:
        return page

    # 第二步，优先缩减超出最低要求的 FAQ，接着整段移除可选的小节。
    unique_faq = {}
    for item in page.faq:
        unique_faq.setdefault(item.question.strip().casefold(), item)
    faq = list(unique_faq.values())
    for size in range(len(faq), MIN_FAQ - 1, -1):
        candidate = page.model_copy(update={"faq": faq[:size]})
        count = count_words(candidate.markdown())
        if count < low:
            break
        if count < words:
            page, words = candidate, count
        if words <= high:
            return page

    lines = page.body.splitlines()
    headings = [
        token.map[0] for token in MARKDOWN.parse(page.body)
        if token.level == 0 and token.type == "heading_open" and token.tag == "h2" and token.map
    ]
    # 保留第一个 H2 及引言，给商品规格、链接和购买 FAQ 留出空间。
    for start, end in reversed(list(zip(headings[1:], [*headings[2:], len(lines)]))):
        remainder = lines[:start] + lines[end:]
        candidate = page.model_copy(update={"body": "\n".join(remainder).strip()})
        count = count_words(candidate.markdown())
        if low <= count < words:
            lines, page, words = remainder, candidate, count
        if words <= high:
            break
    return trim_sentence_tails(page, PRODUCT_WORDS)


def apply_claim_repairs(draft: Draft, edits: list[Edit], review: Review) -> Draft:
    repaired = draft.model_copy(deep=True)
    for name in PAGES:
        page = getattr(repaired, name)
        rejected = [issue.quote for issue in review.issues if issue.page == name and issue.code == "unsupported" and issue.quote]
        protected = [claim.quote for claim in review.claims if claim.page == name and claim.verdict == "supported"]

        def replace(text: str, edit: Edit) -> str:
            if edit.before not in text:
                return text
            updated = text.replace(edit.before, edit.after).strip()
            if updated and all(quote not in text or quote in updated for quote in protected):
                return updated
            return text

        # 编辑只作用于包含被驳回原句的字段，其他内容沿用当轮已核查的文本。
        for edit in edits:
            if edit.page != name or not any(quote in edit.before for quote in rejected) or edit.before == edit.after:
                continue
            if "\n" in edit.before or "\n" in edit.after:
                continue
            for field in ("title", "body", "meta_title", "meta_description"):
                setattr(page, field, replace(getattr(page, field), edit))
            for item in page.faq:
                item.question = replace(item.question, edit)
                item.answer = replace(item.answer, edit)
    return repaired


def apply_body_edits(draft: Draft, edits: list[Edit], claims: list[Claim]) -> tuple[Draft, list[tuple[Edit, str]]]:
    pages = {}
    applied = []
    for name, limits in zip(PAGES, (BLOG_WORDS, PRODUCT_WORDS), strict=True):
        page = getattr(draft, name)
        words = count_words(page.markdown())
        lines = page.body.splitlines()
        paragraphs = [
            tuple(token.map) for token in MARKDOWN.parse(page.body)
            if token.type == "paragraph_open" and token.level == 0 and token.map
        ]
        used = set()
        protected = [claim.quote for claim in claims if claim.page == name and claim.verdict == "supported"]
        for edit in edits:
            before, after = edit.before, edit.after
            if edit.page != name or not before.strip() or not after.strip() or before == after:
                continue
            if any(char in before or char in after for char in ("\n", "\r")) or page.body.count(before) != 1:
                continue
            for start, end in paragraphs:
                paragraph = "\n".join(lines[start:end])
                if start in used or before not in paragraph:
                    continue
                updated = paragraph.replace(before, after, 1)
                updated_words = words + count_words(updated) - count_words(paragraph)
                if not limits[0] <= updated_words <= limits[1] or any(
                    quote in paragraph and quote not in updated for quote in protected
                ):
                    break
                words = updated_words
                # 只改原稿中精确匹配的片段。其余段落及商品事实沿用已通过核查的版本。
                lines[start:end] = updated.split("\n")
                used.add(start)
                applied.append((edit, updated))
                break
        pages[name] = page.model_copy(update={"body": "\n".join(lines)})
    return Draft(**pages), applied
