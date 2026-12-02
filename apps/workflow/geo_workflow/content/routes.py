import io
import json
import logging
import os
import zipfile
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Response
from pydantic import BaseModel, JsonValue, ValidationError, model_validator

from ..data import DATA_DIR, DATASET_FILES
from .demo import DemoModel
from .graph import run_workflow
from .models import Mode, ProductInput, Scenario
from .provider import LiveModel
from .store import RunStore, as_json


DEFAULT_MODEL = "deepseek-flash"
DEFAULT_MODEL_URL = "https://api.deepseek.com"
DEEPSEEK_MODELS = {
    DEFAULT_MODEL: "DeepSeek V4.1 Flash",
    "deepseek-v4-pro": "DeepSeek V4 Pro",
}


class RunRequest(BaseModel):
    dataset: Literal["luma", "orbit"] | None = None
    product_json: dict[str, JsonValue] | None = None
    scenario: Scenario = "normal"
    model: str | None = None

    @model_validator(mode="after")
    def one_source(self):
        if (self.dataset is None) == (self.product_json is None):
            raise ValueError("请选择内置数据或上传一份商品 JSON。")
        return self


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def public_run(job: dict) -> dict:
    return {name: value for name, value in job.items() if name != "input"}


def content_router(store: RunStore, image_config: dict) -> APIRouter:
    router = APIRouter()
    datasets = {
        key: json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
        for key, filename in DATASET_FILES.items()
    }
    model_name = os.getenv("AIGC_LLM_MODEL", "").strip() or DEFAULT_MODEL
    base_url = os.getenv("AIGC_LLM_BASE_URL", "").strip().rstrip("/") or DEFAULT_MODEL_URL
    site_url = os.getenv("AIGC_SITE_URL", "").rstrip("/") or None
    hostname = urlsplit(base_url).hostname
    deepseek = hostname == "api.deepseek.com"
    local_model = hostname in {"localhost", "127.0.0.1", "::1"}
    env_key = os.getenv("AIGC_LLM_API_KEY", "").strip()
    if not env_key and deepseek:
        env_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    credential_scope = sha256(base_url.encode()).hexdigest()
    mode: Mode = "demo" if os.getenv("AIGC_WORKFLOW_MODE") == "local" else "live"
    display_model = "本地内容库" if mode == "demo" else model_name
    model_options = DEEPSEEK_MODELS.copy() if mode == "live" and deepseek else {}
    if model_options:
        model_options.setdefault(model_name, model_name)

    def serve_run(job: dict, item: ProductInput, demo_dataset: str | None, run_key: str):
        job["status"] = "running"
        store.save(job)

        def emit(stage: str, message: str):
            job["progress"].append({"stage": stage, "message": message, "time": now()})
            store.save(job)

        try:
            model = DemoModel(demo_dataset) if demo_dataset is not None else LiveModel(job["model"], run_key or "local", base_url)
            final = run_workflow(item, job["scenario"], model, emit, mode, site_url)
            job.update(status=final["status"], result=final["result"])
        except RuntimeError as error:
            job.update(status="failed", error=str(error))
        except Exception:
            logging.getLogger(__name__).exception("Workflow failed")
            job.update(status="failed", error="工作流运行失败，请查看服务日志并重试。")
        store.save(job)

    @router.get("/api/config")
    def configuration():
        return {
            "mode": mode, "model": display_model, "ready": mode == "demo" or local_model or bool(env_key),
            "credential_scope": credential_scope, "model_options": model_options,
            "image": image_config,
        }

    @router.get("/api/datasets")
    def list_datasets():
        return [{"id": dataset, "input": content} for dataset, content in datasets.items()]

    @router.get("/api/runs")
    def list_runs():
        columns = ("id", "status", "created_at", "dataset", "scenario", "mode", "model")
        return [{column: job[column] for column in columns} for job in store.all()]

    @router.post("/api/runs", status_code=202)
    def start_run(
        body: RunRequest,
        tasks: BackgroundTasks,
        browser_key: Annotated[str | None, Header(alias="X-Model-API-Key")] = None,
        browser_scope: Annotated[str | None, Header(alias="X-Model-Credential-Scope")] = None,
    ):
        if body.model is not None and body.model not in model_options:
            raise HTTPException(status_code=422, detail="当前模型服务不支持所选模型。")
        preset = body.dataset
        raw = datasets[preset] if preset else body.product_json
        try:
            item = ProductInput.model_validate(raw)
        except ValidationError as error:
            raise HTTPException(
                status_code=422, detail=error.errors(include_context=False, include_input=False),
            ) from None
        # 当前网页的 Key 只交给本次后台任务，环境变量仍可为其他客户端提供凭据。
        supplied_key = browser_key.strip() if browser_key and mode == "live" else ""
        if supplied_key:
            if browser_scope != credential_scope:
                raise HTTPException(status_code=409, detail="模型服务已更换，请刷新页面后在设置中填写对应的 API Key。")
            if len(supplied_key) > 512 or any(not 33 <= ord(char) <= 126 for char in supplied_key):
                raise HTTPException(status_code=422, detail="请输入有效格式的 API Key。")
        run_key = supplied_key or env_key
        demo_dataset = None
        if mode == "demo":
            demo_dataset = preset or next(
                (name for name, value in datasets.items() if item == ProductInput.model_validate(value)), None
            )
            if demo_dataset is None:
                raise HTTPException(status_code=422, detail="自定义商品需要配置模型服务。当前本地模式支持 LUMA 与 ORBIT。")
        elif not run_key and not local_model:
            raise HTTPException(status_code=503, detail="请先在左侧栏的「设置」中填写模型 API Key。")

        job = {
            "id": str(uuid4()), "status": "queued", "created_at": now(),
            "dataset": item.product.name, "scenario": body.scenario, "mode": mode, "model": body.model or display_model,
            "progress": [], "result": None, "error": None, "input": raw,
        }
        store.save(job)
        tasks.add_task(serve_run, job, item, demo_dataset, run_key)
        return public_run(job)

    @router.get("/api/runs/{run_id}")
    def read_run(run_id: UUID):
        return public_run(store.get(run_id))

    @router.get("/api/runs/{run_id}/download")
    def download_run(run_id: UUID):
        job = store.get(run_id)
        result = job["result"]
        if job["status"] != "completed" or result is None:
            raise HTTPException(status_code=409, detail="通过最终核验的结果可以打包下载。")
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
            for name, page in result["pages"].items():
                output.writestr(f"{name}.md", page["markdown"])
                output.writestr(f"{name}.jsonld", as_json(page["json_ld"]))
                output.writestr(f"{name}.meta.json", as_json({
                    "title": page["meta_title"], "description": page["meta_description"], "path": page["path"],
                }))
            output.writestr("product-input.json", as_json(job["input"]))
            if job["scenario"] == "missing":
                applied = deepcopy(job["input"])
                for name in ("price", "care"):
                    applied["product"]["facts"].pop(name, None)
                output.writestr("effective-product-input.json", as_json(applied))
            output.writestr("quality.json", as_json({
                **{name: result[name] for name in ("checks", "claims", "edits", "trace", "missing", "revisions")},
                "scenario": job["scenario"], "mode": job["mode"], "model": job["model"],
            }))
            output.writestr("plan.json", as_json(result["plan"]))
        return Response(
            archive.getvalue(), media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="geo-{run_id}.zip"'},
        )

    return router
