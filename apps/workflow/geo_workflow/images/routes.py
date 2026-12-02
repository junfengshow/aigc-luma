import io
import json
import logging
import zipfile
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Response
from fastapi.responses import FileResponse

from .models import AI_LABEL, IMAGE_SIZES, Approval, ImageRequest
from .projects import BUSY, ImageProjects, comparison, finished, public_project, write_json
from .prompts import build_prompt
from .provider import ImageSettings, image_parameters
from .workflow import generate_image


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def image_router(projects: ImageProjects, lookup_run: Callable[[UUID], dict], settings: ImageSettings) -> APIRouter:
    router = APIRouter(prefix="/api/images")

    def worker(run_id: UUID, version_id: str, key: str, allow_fallback: bool):
        state_path = projects.state_path(run_id)
        with projects.slots:
            with projects.lock:
                project = projects.read(run_id, lookup_run)
                version = next(item for item in project["versions"] if item["id"] == version_id)

            def emit(progress: str) -> None:
                with projects.lock:
                    version.update(status="running", progress=progress)
                    write_json(state_path, project)

            try:
                reference = projects.asset_path(run_id, version["reference_id"]).read_bytes() if version["reference_id"] else None
                generated = generate_image(version, settings, key, reference, emit, allow_fallback)
                asset = projects.asset_path(run_id, version_id)
                temporary = asset.with_suffix(".tmp")
                temporary.write_bytes(generated["image"])
                temporary.replace(asset)
            except (RuntimeError, OSError) as error:
                message = str(error) if isinstance(error, RuntimeError) else "无法读取参考图或保存生成结果。"
                version.update(status="failed", error=message, progress="生成失败")
            except Exception:
                logging.getLogger(__name__).exception("Image workflow failed")
                version.update(status="failed", error="生成失败，请查看服务日志后重试。", progress="生成失败")
            else:
                version.update(
                    status="completed", progress="等待人工审核", provider_model=generated["provider_model"],
                    request_id=generated["request_id"], received_size=generated["received_size"],
                    parameters=generated["parameters"],
                )
            with projects.lock:
                write_json(state_path, project)

    @router.get("/{run_id}")
    def workspace(run_id: UUID):
        return public_project(projects.read(run_id, lookup_run))

    @router.post("/{run_id}/versions", status_code=202)
    def start_version(
        run_id: UUID, body: ImageRequest, tasks: BackgroundTasks,
        browser_key: Annotated[str | None, Header(alias="X-Image-API-Key")] = None,
        browser_scope: Annotated[str | None, Header(alias="X-Image-Credential-Scope")] = None,
    ):
        supplied = browser_key.strip() if browser_key else ""
        if supplied and browser_scope != settings.scope:
            raise HTTPException(status_code=409, detail="生图服务已变更，请刷新后检查 API Key 配置。")
        if supplied and (len(supplied) > 512 or any(not 33 <= ord(char) <= 126 for char in supplied)):
            raise HTTPException(status_code=422, detail="请输入有效格式的火山方舟 API Key。")
        key = supplied or settings.env_key
        if not key:
            raise HTTPException(status_code=503, detail="请先在「设置」中填写火山方舟 API Key。")

        with projects.lock:
            project = projects.read(run_id, lookup_run)
            if any(version["status"] in BUSY for version in project["versions"]):
                raise HTTPException(status_code=409, detail="已有图片在生成，请等待当前版本结束。")
            item = project["product"]
            kind = "banner" if body.action == "banner" else "product"
            reference = None
            color, scene = body.color, body.scene
            if body.action == "revise":
                reference = finished(project, str(body.reference_id))
                if not reference or reference["kind"] != "product" or not body.issue or not body.instruction:
                    raise HTTPException(status_code=422, detail="请选择已生成的详情图并填写问题和改法。")
                color, scene = reference["color"], None
            elif kind == "banner":
                reference = finished(project, project["approved_product_id"])
                if not reference:
                    raise HTTPException(status_code=409, detail="请先定稿详情图，再生成横幅。")
                if scene not in item["scenes"]:
                    raise HTTPException(status_code=422, detail="请选择商品资料中的使用场景。")

            if item["colors"] and color not in item["colors"]:
                raise HTTPException(status_code=422, detail="请选择商品 JSON 中已确认的颜色。")
            if not item["colors"] and color:
                raise HTTPException(status_code=422, detail="该商品未提供可用于指定的颜色。")
            if reference and not projects.asset_path(run_id, reference["id"]).is_file():
                raise HTTPException(status_code=409, detail="参考图文件缺失，请重新生成参考图。")

            width, height = IMAGE_SIZES[kind]
            model = body.model or (reference["parameters"]["model"] if reference else settings.model)
            description = f"{color.title()} {item['name']}" if color else item["name"]
            setting = "on a neutral studio background"
            if kind == "banner":
                setting = "in a commuting scene" if scene == "work and commute" else f"in a {scene} setting"
            version = {
                "id": str(uuid4()), "kind": kind, "action": body.action,
                "number": 1 + sum(image["kind"] == kind for image in project["versions"]),
                "status": "queued", "progress": "等待生成", "error": None, "created_at": timestamp(),
                "color": color, "scene": scene if kind == "banner" else None, "width": width, "height": height,
                "reference_id": reference["id"] if reference else None, "issue": body.issue, "instruction": body.instruction,
                "prompt": build_prompt(project, kind, color, scene, body),
                "parameters": image_parameters(model, f"{width}x{height}"),
                "caption": f"AI-generated illustration of the {description} {setting}.",
                "alt": f"{description} {setting}.",
                "approved_at": None,
            }
            project["versions"].append(version)
            projects.directory(run_id).mkdir(parents=True, exist_ok=True)
            write_json(projects.state_path(run_id), project)
            tasks.add_task(worker, run_id, version["id"], key, not body.model and not reference)
            return public_project(project)

    @router.post("/{run_id}/versions/{image_id}/approve")
    def approve(run_id: UUID, image_id: UUID, body: Approval):
        with projects.lock:
            project = projects.read(run_id, lookup_run)
            if any(version["status"] in BUSY for version in project["versions"]):
                raise HTTPException(status_code=409, detail="请等待当前图片生成完成后再定稿。")
            version = finished(project, str(image_id))
            if not version or not projects.asset_path(run_id, str(image_id)).is_file():
                raise HTTPException(status_code=404, detail="未找到可定稿的图片。")
            if version["kind"] == "product":
                if not comparison(project, version):
                    raise HTTPException(status_code=409, detail="请先完成一轮参考图优化。")
                if project["approved_product_id"] != version["id"]:
                    project["approved_banner_id"] = None
                project["approved_product_id"] = version["id"]
            else:
                if version["reference_id"] != project["approved_product_id"]:
                    raise HTTPException(status_code=409, detail="请使用当前详情图定稿重新生成横幅。")
                project["approved_banner_id"] = version["id"]
            version.update(caption=body.caption, alt=body.alt, approved_at=timestamp())
            write_json(projects.state_path(run_id), project)
            return public_project(project)

    @router.get("/{run_id}/versions/{image_id}/asset")
    def preview(run_id: UUID, image_id: UUID):
        project = projects.read(run_id, lookup_run)
        path = projects.asset_path(run_id, str(image_id))
        if not finished(project, str(image_id)) or not path.is_file():
            raise HTTPException(status_code=404, detail="未找到这张图片。")
        return FileResponse(path, media_type="image/png")

    @router.get("/{run_id}/download")
    def download(run_id: UUID):
        project = projects.read(run_id, lookup_run)
        product = finished(project, project["approved_product_id"])
        banner = finished(project, project["approved_banner_id"])
        pair = comparison(project, product)
        if not product or not banner or not pair or banner["reference_id"] != product["id"]:
            raise HTTPException(status_code=409, detail="请先定稿两张图片并完成优化对比。")
        before, after = pair
        files = {
            "product-detail.png": product, "blog-banner.png": banner,
            "comparison-before.png": before, "comparison-after.png": after,
        }
        manifest = {
            "source_run_id": str(run_id), "source_titles": project["titles"], "product": project["product"],
            "label": AI_LABEL, "images": {},
            "comparison": {"issue": after["issue"], "instruction": after["instruction"]},
        }
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for filename, version in files.items():
                path = projects.asset_path(run_id, version["id"])
                if not path.is_file():
                    raise HTTPException(status_code=409, detail="交付图片文件缺失，请检查生成记录。")
                archive.write(path, filename)
                manifest["images"][filename] = {
                    **version, "image_label": AI_LABEL,
                    "reference_file": next((name for name, item in files.items() if item["id"] == version["reference_id"]), None),
                }
            archive.writestr("image-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr("README.md", (
                f"# {project['product']['name']} 配图\n\n{AI_LABEL} / AI-generated illustration\n\n"
                f"- 产品详情图 — {product['caption']}\n- Alt text — {product['alt']}\n"
                f"- Blog 横幅 — {banner['caption']}\n- Alt text — {banner['alt']}\n\n"
                f"## 优化前后\n\n- 问题 — {after['issue']}\n- 改法 — {after['instruction']}\n"
            ))
        return Response(stream.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="geo-images-{run_id}.zip"'})

    return router
