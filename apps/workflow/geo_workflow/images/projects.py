import json
from collections.abc import Callable
from pathlib import Path
from threading import BoundedSemaphore, Lock
from uuid import UUID

from fastapi import HTTPException

from ..content.models import ProductInput
from .models import AI_LABEL


BUSY = {"queued", "running"}
VISUAL_FACTS = ("type", "material", "fit", "capacity", "lid", "shape", "pattern", "finish")


def write_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def finished(project: dict, version_id: str | None) -> dict | None:
    return next((item for item in project["versions"] if item["id"] == version_id and item["status"] == "completed"), None)


def comparison(project: dict, product: dict | None) -> tuple[dict, dict] | None:
    if not product:
        return None
    if before := finished(project, product["reference_id"]):
        return before, product
    for version in reversed(project["versions"]):
        if version["kind"] == "product" and version["status"] == "completed" and version["reference_id"] == product["id"]:
            return product, version
    return None


def public_project(project: dict) -> dict:
    product = finished(project, project["approved_product_id"])
    banner = finished(project, project["approved_banner_id"])
    return {
        **project,
        "can_export": bool(product and banner and banner["reference_id"] == product["id"] and comparison(project, product)),
    }


class ImageProjects:
    def __init__(self, root: Path):
        self.root = root
        self.lock = Lock()
        self.slots = BoundedSemaphore(2)

    def directory(self, run_id: UUID) -> Path:
        return self.root / str(run_id)

    def state_path(self, run_id: UUID) -> Path:
        return self.directory(run_id) / "state.json"

    def asset_path(self, run_id: UUID, version_id: str) -> Path:
        return self.directory(run_id) / f"{version_id}.png"

    def read(self, run_id: UUID, lookup_run: Callable[[UUID], dict]) -> dict:
        path = self.state_path(run_id)
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))

        run = lookup_run(run_id)
        if run["status"] != "completed" or not run.get("result"):
            raise HTTPException(status_code=409, detail="请先选择一条已通过质量检查的内容运行。")
        source = ProductInput.model_validate(run["input"])
        facts = source.product.facts
        colors = facts.get("colors") or facts.get("color")
        if isinstance(colors, str):
            colors = [colors]
        colors = list(dict.fromkeys(color for color in (colors if isinstance(colors, list) else []) if isinstance(color, str) and color))
        scenarios = source.product.target_scenarios
        scenes = [value for value in scenarios if any(word in value.lower() for word in ("commut", "work", "travel", "trip"))]
        pages = run["result"]["pages"]
        item = {
            "id": source.product.id, "name": source.product.name, "brand": source.brand.name,
            "category": source.product.category, "colors": colors,
            "scenes": scenes or scenarios or ["everyday use"],
            "visual_facts": {key: facts[key] for key in VISUAL_FACTS if facts.get(key)},
        }
        return {
            "run_id": str(run_id), "product": item, "source_mode": run["mode"],
            "titles": {name: pages[name]["markdown"].splitlines()[0].removeprefix("# ").strip() for name in ("blog", "product")},
            "headings": {
                name: [line.removeprefix("## ").strip() for line in pages[name]["markdown"].splitlines() if line.startswith("## ")][:15]
                for name in ("blog", "product")
            },
            "versions": [], "approved_product_id": None, "approved_banner_id": None, "ai_label": AI_LABEL,
        }

    def recover(self) -> None:
        for path in self.root.glob("*/state.json"):
            project = json.loads(path.read_text(encoding="utf-8"))
            pending = [version for version in project["versions"] if version["status"] in BUSY]
            for version in pending:
                version.update(status="failed", error="服务重启中断了生成，可重试此版本。", progress="生成中断")
            if pending:
                write_json(path, project)
