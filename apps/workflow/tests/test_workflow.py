import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_openai import ChatOpenAI

from geo_workflow.api import create_app
from geo_workflow.content import provider, routes
from geo_workflow.content.demo import DemoModel
from geo_workflow.content.graph import run_workflow
from geo_workflow.content.models import Audit, Claim, Decision, Draft, Edit, FAQ, Polished, ProductInput, Repairs
from geo_workflow.content.facts import fact_catalog
from geo_workflow.content.quality import check_draft
from geo_workflow.data import DATASET_FILES, DATA_DIR


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIGC_WORKFLOW_MODE", "local")
    monkeypatch.delenv("AIGC_SITE_URL", raising=False)
    with TestClient(create_app(tmp_path)) as app:
        yield app


@pytest.mark.parametrize("dataset", ("luma", "orbit"))
@pytest.mark.parametrize("scenario", ("normal", "unsupported", "missing"))
def test_demo_api_runs_and_exports(client, dataset, scenario):
    response = client.post("/api/runs", json={"dataset": dataset, "scenario": scenario})
    assert response.status_code == 202
    run_id = response.json()["id"]
    job = client.get(f"/api/runs/{run_id}").json()
    assert job["status"] == "completed", job
    result = job["result"]
    assert all(check["passed"] for check in result["checks"]), result["checks"]
    blog, product = (result["pages"][name] for name in ("blog", "product"))
    assert 1200 <= blog["word_count"] <= 1500 and 250 <= product["word_count"] <= 400
    assert blog["faq_count"] >= 3 and product["faq_count"] >= 3
    assert blog["json_ld"]["@type"] == "BlogPosting"
    assert product["json_ld"]["@type"] == "Product"
    assert product["json_ld"]["sku"] == ("LUMA-001" if dataset == "luma" else "ORB-201")
    assert len(result["claims"]) >= 5
    assert len(result["edits"]) >= 2
    assert client.get("/api/runs").json()[0]["id"] == run_id

    archive = client.get(f"/api/runs/{run_id}/download")
    assert archive.status_code == 200
    with zipfile.ZipFile(io.BytesIO(archive.content)) as files:
        assert files.read("blog.md").decode() == blog["markdown"]
        assert json.loads(files.read("product.jsonld")) == product["json_ld"]
        assert json.loads(files.read("quality.json"))["scenario"] == scenario
        if scenario == "missing":
            assert "offers" not in product["json_ld"]
            source = json.loads(files.read("product-input.json"))["product"]["facts"]
            effective = json.loads(files.read("effective-product-input.json"))["product"]["facts"]
            assert "price" in source and "care" in source
            assert "price" not in effective and "care" not in effective

    if scenario == "unsupported":
        actions = [entry["action"] for entry in result["trace"]]
        assert actions[:4] == ["lookup_facts", "facts_result", "request_revision", "revision_result"]
        assert result["revisions"] == 1
        assert "The product offers" not in product["markdown"]
        assert any("第 1/2 轮修订" in entry["message"] for entry in job["progress"])
        assert any("第 1 轮修订后复查" in entry["message"] for entry in job["progress"])


def test_demo_accepts_uploaded_original_and_explains_other_products(client):
    report = client.get("/api/datasets").json()
    sample = report[0]["input"]
    assert client.post("/api/runs", json={"product_json": sample}).status_code == 202
    sample["product"]["name"] = "Another product"
    unsupported = client.post("/api/runs", json={"product_json": sample})
    assert unsupported.status_code == 422
    assert "配置模型服务" in unsupported.json()["detail"]
    assert client.post("/api/runs", json={"product_json": {}}).status_code == 422


def test_unsupported_run_recreates_missing_history_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("AIGC_WORKFLOW_MODE", "local")
    run_dir = tmp_path / ".runs"
    with TestClient(create_app(run_dir)) as client:
        run_dir.rmdir()
        response = client.post("/api/runs", json={"dataset": "luma", "scenario": "unsupported"})
        assert response.status_code == 202
        run_id = response.json()["id"]
        job = client.get(f"/api/runs/{run_id}").json()
        assert job["status"] == "completed", job
        assert all(check["passed"] for check in job["result"]["checks"])
        assert (run_dir / f"{run_id}.json").is_file()


def test_validation_vetoes_agent_approval_when_claim_remains():
    class UncorrectingModel(DemoModel):
        def decide(self, data: dict) -> Decision:
            return Decision(action="complete_review", summary="Proceed.")

        def repair(self, data: dict) -> Repairs:
            return Repairs(edits=[])

        def revise(self, data: dict) -> Draft:
            return Draft.model_validate(data["draft"])

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    result = run_workflow(source, "unsupported", UncorrectingModel("luma"), lambda *_: None, "demo", None)
    assert result["status"] == "blocked"
    assert result["result"]["revisions"] == 2
    assert result["result"]["pages"]["product"]["json_ld"] is None


def test_default_deepseek_configuration_with_browser_key(tmp_path, monkeypatch):
    for variable in ("AIGC_WORKFLOW_MODE", "AIGC_LLM_MODEL", "AIGC_LLM_BASE_URL", "AIGC_LLM_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    secret = "test-key-for-single-run"
    models_used = []

    class MockDeepSeek(DemoModel):
        def __init__(self, model, key, base_url):
            assert (key, base_url) == (secret, "https://api.deepseek.com")
            models_used.append(model)
            super().__init__("luma")

    monkeypatch.setattr(routes, "LiveModel", MockDeepSeek)
    with TestClient(create_app(tmp_path)) as client:
        config = client.get("/api/config").json()
        assert (config["mode"], config["model"], config["ready"]) == ("live", "deepseek-flash", False)
        assert set(config["model_options"]) == {"deepseek-flash", "deepseek-v4-pro"}
        scope = config["credential_scope"]
        headers = {"X-Model-API-Key": secret, "X-Model-Credential-Scope": scope}
        assert client.post("/api/runs", json={"dataset": "luma"}).status_code == 503
        wrong_provider = client.post(
            "/api/runs", json={"dataset": "luma"}, headers={**headers, "X-Model-Credential-Scope": "old-provider"},
        )
        assert wrong_provider.status_code == 409 and secret not in wrong_provider.text
        started = client.post("/api/runs", json={"dataset": "luma"}, headers=headers)
        assert started.status_code == 202 and secret not in started.text
        completed = client.get(f"/api/runs/{started.json()['id']}").json()
        assert (completed["status"], completed["mode"], completed["model"]) == ("completed", "live", "deepseek-flash")
        assert secret not in next(tmp_path.glob("*.json")).read_text()
        assert client.post("/api/runs", json={"dataset": "luma"}).status_code == 503
        switched = client.post("/api/runs", json={"dataset": "luma", "model": "deepseek-v4-pro"}, headers=headers)
        assert switched.status_code == 202 and switched.json()["model"] == "deepseek-v4-pro"
        run_id = switched.json()["id"]
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "completed"
        records = {job["id"]: job["model"] for job in client.get("/api/runs").json()}
        assert records == {started.json()["id"]: "deepseek-flash", run_id: "deepseek-v4-pro"}
        archive = client.get(f"/api/runs/{run_id}/download")
        with zipfile.ZipFile(io.BytesIO(archive.content)) as files:
            assert json.loads(files.read("quality.json"))["model"] == "deepseek-v4-pro"
        invalid = client.post("/api/runs", json={"dataset": "luma", "model": "unknown-model"}, headers=headers)
        assert invalid.status_code == 422
        assert models_used == ["deepseek-flash", "deepseek-v4-pro"]
    with TestClient(create_app(tmp_path)) as restarted:
        fresh = restarted.get("/api/config").json()
        assert fresh["ready"] is False and fresh["credential_scope"] == scope
        assert restarted.post("/api/runs", json={"dataset": "luma"}, headers=headers).status_code == 202


def test_custom_provider_keeps_configured_model(tmp_path, monkeypatch):
    monkeypatch.delenv("AIGC_WORKFLOW_MODE", raising=False)
    monkeypatch.setenv("AIGC_LLM_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("AIGC_LLM_MODEL", "local-model")
    with TestClient(create_app(tmp_path)) as client:
        config = client.get("/api/config").json()
        assert config["model"] == "local-model" and config["model_options"] == {}
        assert client.post("/api/runs", json={"dataset": "luma", "model": "deepseek-v4-pro"}).status_code == 422


@pytest.mark.parametrize(("base_url", "model_name", "path"), [
    ("http://127.0.0.1:1234/v1", "test-model", "/v1/chat/completions"),
    ("https://api.deepseek.com", "deepseek-flash", "/chat/completions"),
    ("https://api.deepseek.com", "deepseek-v4-pro", "/chat/completions"),
])
def test_provider_handles_structured_tool_response(monkeypatch, base_url, model_name, path):
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == path
        assert body["model"] == model_name
        if base_url == "https://api.deepseek.com":
            assert body["thinking"] == {"type": "disabled"}
        assert body["messages"][0]["role"] == "system"
        assert body["tools"][0]["function"]["name"] == "Decision"
        tool = {
            "id": "call_1", "type": "function",
            "function": {"name": "Decision", "arguments": json.dumps({
                "action": "lookup_facts", "paths": ["product.facts.material"], "summary": "Verify material.",
            })},
        }
        return httpx.Response(200, json={
            "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": "test-model",
            "choices": [{"index": 0, "finish_reason": "tool_calls",
                         "message": {"role": "assistant", "content": None, "tool_calls": [tool]}}],
        })

    with httpx.Client(transport=httpx.MockTransport(answer)) as transport:
        monkeypatch.setattr(provider, "ChatOpenAI", lambda **kwargs: ChatOpenAI(**kwargs, http_client=transport))
        model = provider.LiveModel(model_name, "test-key", base_url)
        decision = model.complete("decide", Decision, {"issues": []})
    assert decision.paths == ["product.facts.material"]


def test_deepseek_fact_check_retries_an_empty_json_response(monkeypatch):
    responses = iter(["   ", json.dumps({"claims": [{
        "page": "product", "quote": "100% linen", "paths": ["F001"], "verdict": "supported", "reason": "Material matches.",
    }]})])
    prompts = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert "tools" not in body
        payload = json.loads(body["messages"][-1]["content"])
        assert payload["fact_sources"] == [{"id": "F001", "path": "product.facts.material", "value": "100% linen"}]
        assert "facts" not in payload
        prompts.append(body["messages"][0]["content"])
        return httpx.Response(200, json={
            "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": next(responses)}}],
        })

    with httpx.Client(transport=httpx.MockTransport(answer)) as transport:
        monkeypatch.setattr(provider, "ChatOpenAI", lambda **kwargs: ChatOpenAI(**kwargs, http_client=transport))
        model = provider.LiveModel("deepseek-flash", "test-key", "https://api.deepseek.com")
        result = model.complete("audit", Audit, {"facts": {"product.facts.material": "100% linen"}, "pages": {}})
    assert result.claims[0].paths == ["product.facts.material"]
    assert len(prompts) == 2
    assert "Illustrative JSON" in prompts[0]
    assert "previous output could not be parsed" in prompts[1]


def test_deepseek_falls_back_to_json_after_invalid_tool_arguments(monkeypatch):
    requests = []
    decision = {"action": "complete_review", "summary": "Proceed."}

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if "tools" in body:
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": "call_invalid", "type": "function",
                "function": {"name": "Decision", "arguments": '{"action":"invalid"}'},
            }]}
        else:
            message = {"role": "assistant", "content": json.dumps(decision)}
        return httpx.Response(200, json={
            "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": "deepseek-flash",
            "choices": [{"index": 0, "finish_reason": "tool_calls" if "tools" in body else "stop",
                         "message": message}],
        })

    with httpx.Client(transport=httpx.MockTransport(answer)) as transport:
        monkeypatch.setattr(provider, "ChatOpenAI", lambda **kwargs: ChatOpenAI(**kwargs, http_client=transport))
        model = provider.LiveModel("deepseek-flash", "test-key", "https://api.deepseek.com")
        result = model.complete("decide", Decision, {"issues": []})
    assert result.action == "complete_review"
    assert len(requests) == 2 and requests[1]["response_format"] == {"type": "json_object"}


def test_model_authentication_error_names_the_step(monkeypatch):
    count = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        return httpx.Response(401, json={"error": {"message": "test-key rejected", "type": "auth_error"}})

    with httpx.Client(transport=httpx.MockTransport(answer)) as transport:
        monkeypatch.setattr(provider, "ChatOpenAI", lambda **kwargs: ChatOpenAI(**kwargs, http_client=transport))
        model = provider.LiveModel("deepseek-flash", "test-key", "https://api.deepseek.com")
        with pytest.raises(RuntimeError, match="事实核查.*HTTP 401.*API Key") as caught:
            model.complete("audit", Audit, {"facts": {}, "pages": {}})
    assert count == 1
    assert "test-key" not in str(caught.value)


def test_workflow_adds_omitted_product_link_before_auditing():
    class MissingLinkModel(DemoModel):
        def draft(self, data: dict) -> Draft:
            draft = super().draft(data)
            expected = data["paths"]["product_page"]
            draft.blog.body = draft.blog.body.replace(f"]({expected})", "]")
            return draft

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    run = run_workflow(source, "normal", MissingLinkModel("luma"), lambda *_: None, "demo", None)
    assert run["status"] == "completed"
    result = run["result"]
    assert result["pages"]["blog"]["markdown"].count("](/products/everyday-linen-shirt)") == 1
    assert result["revisions"] == 0


def test_workflow_trims_a_long_blog_without_discarding_its_product_link():
    class LongBlogModel(DemoModel):
        def draft(self, data: dict) -> Draft:
            draft = super().draft(data)
            draft.blog.body += "\n\n" + "Compare the choices with the needs of your own wardrobe. " * 31
            return draft

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    run = run_workflow(source, "normal", LongBlogModel("luma"), lambda *_: None, "demo", None)
    assert run["status"] == "completed"
    blog = run["result"]["pages"]["blog"]
    assert 1200 <= blog["word_count"] <= 1500
    assert blog["path"] == source.paths().blog
    assert f"]({source.paths().product_page})" in blog["markdown"]
    assert blog["faq_count"] == 3
    assert run["result"]["revisions"] == 0


def test_polish_rejects_new_claim_even_when_the_revision_budget_is_spent():
    class UnsafePolishModel(DemoModel):
        initial_claim = "This shirt is wrinkle-free."
        new_claim = "The shirt delivers exceptional breathability."

        def __init__(self):
            super().__init__("luma")
            self.revision_count = 0
            self.edited_audits = []

        def draft(self, data: dict) -> Draft:
            draft = super().draft(data)
            draft.product.body += "\n\n" + self.initial_claim
            return draft

        def revise(self, data: dict) -> Draft:
            self.revision_count += 1
            draft = Draft.model_validate(data["draft"])
            if self.revision_count == 2:
                draft.product.body = draft.product.body.removesuffix(self.initial_claim).strip()
            return draft

        def polish(self, data: dict) -> Polished:
            suggestions = super().polish(data)
            suggestions.edits.append(Edit(
                page="product", before="For work, pair it with trousers you already wear and check how the hem sits when tucked.",
                after=self.new_claim, reason="Make the opening more direct.",
            ))
            return suggestions

        def audit(self, data: dict) -> Audit:
            report = super().audit(data)
            if data.get("edited_passages_only"):
                self.edited_audits.append(data["pages"])
            for quote in (self.initial_claim, self.new_claim):
                if quote in data["pages"]["product"]:
                    report.claims.append(Claim(
                        page="product", quote=quote, paths=[], verdict="unsupported", reason="No source.",
                    ))
            return report

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    model = UnsafePolishModel()
    run = run_workflow(source, "normal", model, lambda *_: None, "demo", None)
    assert run["status"] == "completed"
    result = run["result"]
    assert result["revisions"] == 2 and len(result["edits"]) == 2
    assert len(model.edited_audits) == 1 and model.new_claim in model.edited_audits[0]["product"]
    assert model.new_claim not in result["pages"]["product"]["markdown"]
    assert model.initial_claim not in result["pages"]["product"]["markdown"]
    assert any("product.facts.material" in claim["paths"] for claim in result["claims"])


def test_fact_catalog_wrapper_is_resolved_only_for_existing_source_paths():
    class PrefixedAuditModel(DemoModel):
        def audit(self, data: dict) -> Audit:
            report = super().audit(data)
            for claim in report.claims:
                claim.paths = [f"facts.{path}" for path in claim.paths]
            return report

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    result = run_workflow(source, "normal", PrefixedAuditModel("luma"), lambda *_: None, "demo", None)
    assert result["status"] == "completed"
    assert result["result"]["revisions"] == 0
    facts = fact_catalog(source)
    assert result["result"]["claims"]
    assert all(path in facts for claim in result["result"]["claims"] for path in claim["paths"])

    draft = result["draft"]
    bad_source = Claim(
        page="product", quote="100% linen", paths=["facts.product.facts.certification"],
        verdict="supported", reason="A nonexistent reference.",
    )
    audit = Audit(claims=[bad_source])
    checked = check_draft(draft, audit, source, None)
    invalid = next(claim for claim in checked.claims if claim.paths == bad_source.paths)
    assert invalid.verdict == "unsupported"


def test_orbit_overlong_product_and_omitted_type_citation_are_resolved():
    class OverlongOrbitModel(DemoModel):
        def draft(self, data: dict) -> Draft:
            draft = super().draft(data)
            self.note = "The stated target scenarios are the office desk, the daily commute and day trips."
            draft.product.body += "\n\n" + self.note
            draft.product.faq.extend(
                FAQ(question=f"What should I check before ordering, item {index}?",
                    answer="Compare published specifications with your daily needs and check with the retailer before ordering.")
                for index in range(7)
            )
            return draft

        def audit(self, data: dict) -> Audit:
            report = super().audit(data)
            report.claims = [claim for claim in report.claims if "product.facts.type" not in claim.paths]
            if self.note in data["pages"]["product"]:
                report.claims.append(Claim(
                    page="product", quote=self.note, paths=["product.facts.target_scenarios"],
                    verdict="supported", reason="The scenarios match the source.",
                ))
            return report

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["orbit"]).read_text())
    result = run_workflow(source, "normal", OverlongOrbitModel("orbit"), lambda *_: None, "demo", None)
    assert result["status"] == "completed"
    output = result["result"]
    product = output["pages"]["product"]
    assert 250 <= product["word_count"] <= 400 and product["faq_count"] >= 3
    assert "Product type: reusable water bottle" in product["markdown"]
    assert any(claim["paths"] == ["product.facts.type"] for claim in output["claims"])
    assert any(claim["paths"] == ["product.target_scenarios"] and claim["verdict"] == "supported" for claim in output["claims"])
    assert output["revisions"] == 0


def test_audit_rechecks_bad_sources_and_shopping_advice_before_revision():
    class NeedsCitationReview(DemoModel):
        advice = "Ask the retailer to confirm availability before ordering."
        rechecks = 0

        def draft(self, data: dict) -> Draft:
            page = super().draft(data)
            page.product.body = f"{self.advice}\n\n{page.product.body}"
            return page

        def audit(self, data: dict) -> Audit:
            if data.get("edited_passages_only"):
                return super().audit(data)
            if candidates := data.get("review_candidates"):
                self.rechecks += 1
                assert {item["quote"] for item in candidates} == {"600 mL", self.advice}
                return Audit(claims=[
                    Claim(page="product", quote="600 mL", paths=["product.facts.capacity"],
                          verdict="supported", reason="The capacity is stated."),
                    Claim(page="product", quote=self.advice, paths=[], verdict="not_claim",
                          reason="This is a shopping question."),
                ])
            report = super().audit(data)
            report.claims = [claim for claim in report.claims if claim.quote != "600 mL"]
            report.claims += [
                Claim(page="product", quote="600 mL", paths=["F999"], verdict="supported", reason="Wrong ID."),
                Claim(page="product", quote=self.advice, paths=[], verdict="unsupported", reason="Review scope needed."),
            ]
            return report

        def decide(self, data: dict) -> Decision:
            raise AssertionError("A clean review must go straight to polish.")

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["orbit"]).read_text())
    model = NeedsCitationReview("orbit")
    run = run_workflow(source, "normal", model, lambda *_: None, "demo", None)
    assert run["status"] == "completed"
    assert model.rechecks == 1
    assert run["result"]["revisions"] == 0
    assert model.advice in run["result"]["pages"]["product"]["markdown"]
    assert all(claim["quote"] != model.advice for claim in run["result"]["claims"])


def test_claim_repair_is_local_and_rolls_back_a_worse_revision():
    class RegressionModel(DemoModel):
        changed = ["The bottle cannot leak.", "The bottle keeps drinks warm for two days."]
        repairs = 0

        def audit(self, data: dict) -> Audit:
            report = super().audit(data)
            for quote in self.changed:
                if quote in data["pages"]["product"]:
                    report.claims.append(Claim(page="product", quote=quote, paths=[],
                                              verdict="unsupported", reason="No supporting fact."))
            return report

        def repair(self, data: dict) -> Repairs:
            self.repairs += 1
            proposal = super().repair(data)
            assert len(proposal.edits) == 1
            if self.repairs == 1:
                proposal.edits[0].after = " ".join(self.changed)
            proposal.edits.append(Edit(page="product", before="Use the 600 mL capacity",
                                       after="This has a larger capacity", reason="Unrelated edit."))
            return proposal

        def revise(self, data: dict) -> Draft:
            raise AssertionError("Do not rewrite an entire page for one rejected claim.")

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["orbit"]).read_text())
    model = RegressionModel("orbit")
    run = run_workflow(source, "unsupported", model, lambda *_: None, "demo", None)
    assert run["status"] == "completed"
    product = run["result"]["pages"]["product"]["markdown"]
    assert all(text not in product for text in model.changed)
    assert "Use the 600 mL capacity" in product and "larger capacity" not in product
    assert run["result"]["revisions"] == 2
    assert any(item["action"] == "revision_rollback" for item in run["result"]["trace"])


def test_trim_long_single_paragraph_product_to_a_sentence_boundary():
    from geo_workflow.content.models import DraftPage
    from geo_workflow.content.manuscript import count_words, prepare_product_page

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["orbit"]).read_text())
    draft = DemoModel("orbit").draft({"facts": fact_catalog(source)}).product
    introduction = "Compare the listed capacity with the amount of water you usually carry."
    sentences = ["Make a short list of the practical details you plan to verify before ordering."] * 38
    page = DraftPage(
        title=draft.title, body="## What to compare\n\n" + " ".join([introduction, *sentences]),
        meta_title=draft.meta_title, meta_description=draft.meta_description, faq=draft.faq,
    )
    compact = prepare_product_page(page, fact_catalog(source))
    assert 250 <= count_words(compact.markdown()) <= 400
    assert "Product type: reusable water bottle" in compact.markdown()
    assert introduction in compact.body and compact.body.endswith("before ordering.")
    assert len(compact.faq) == 3


def test_unresolved_citation_blocks_export_without_rewriting_the_draft():
    class MissingReferenceModel(DemoModel):
        def audit(self, data: dict) -> Audit:
            if data.get("review_candidates"):
                return Audit(claims=[])
            report = super().audit(data)
            report.claims = [claim for claim in report.claims if claim.quote != "100% linen"]
            report.claims.append(Claim(page="product", quote="100% linen", paths=["F999"],
                                      verdict="supported", reason="No valid source ID was returned."))
            return report

        def revise(self, data: dict) -> Draft:
            raise AssertionError("A malformed citation must not cause a rewrite.")

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    run = run_workflow(source, "normal", MissingReferenceModel("luma"), lambda *_: None, "demo", None)
    assert run["status"] == "blocked"
    result = run["result"]
    assert result["revisions"] == 0
    assert [issue["code"] for issue in result["issues"]] == ["citation"]
    checks = {check["id"]: check["passed"] for check in result["checks"]}
    assert checks["facts.supported"] and not checks["facts.sources"]
    assert "100% linen" in result["pages"]["product"]["markdown"]


def test_polish_failure_keeps_the_audited_draft_and_explains_the_actual_failure():
    class UnavailablePolishModel(DemoModel):
        def polish(self, data: dict) -> Polished:
            raise RuntimeError("润色模型不可用。")

    source = ProductInput.model_validate_json((DATA_DIR / DATASET_FILES["luma"]).read_text())
    run = run_workflow(source, "normal", UnavailablePolishModel("luma"), lambda *_: None, "demo", None)
    assert run["status"] == "blocked"
    result = run["result"]
    assert "100% linen" in result["pages"]["product"]["markdown"]
    assert [issue["code"] for issue in result["issues"]] == ["polish"]
    assert "润色模型不可用" in result["issues"][0]["message"]
    assert result["edits"] == []
