import json
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException


def as_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)


class RunStore:
    def __init__(self, root: Path):
        self.root = root

    def save(self, job: dict) -> None:
        # 第一步，保存前补建目录，允许服务运行期间清理历史后继续提交。
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"{job['id']}.json"
        # 第二步，写入临时文件后原子替换，页面轮询始终读取完整快照。
        temporary = path.with_suffix(".tmp")
        temporary.write_text(as_json(job), encoding="utf-8")
        temporary.replace(path)

    def get(self, run_id: UUID) -> dict:
        path = self.root / f"{run_id}.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="这次运行不存在。")
        return json.loads(path.read_text(encoding="utf-8"))

    def all(self) -> list[dict]:
        jobs = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in self.root.glob("*.json")
        ]
        return sorted(jobs, key=lambda item: item["created_at"], reverse=True)
