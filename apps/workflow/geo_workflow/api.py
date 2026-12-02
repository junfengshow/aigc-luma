import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from .content.routes import content_router
from .content.store import RunStore
from .images.projects import ImageProjects
from .images.provider import ImageSettings
from .images.routes import image_router


def create_app(run_dir: Path | None = None) -> FastAPI:
    store = RunStore(run_dir if run_dir is not None else Path(os.getenv("AIGC_RUN_DIR", ".runs")))
    images = ImageProjects(store.root / "images")
    image_settings = ImageSettings.from_env()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        store.root.mkdir(parents=True, exist_ok=True)
        images.recover()
        for job in store.all():
            if job["status"] in {"queued", "running"}:
                job.update(status="failed", error="服务重启中断了这次运行，可以重新运行。")
                store.save(job)
        yield

    app = FastAPI(title="GEO Workflow", lifespan=lifespan)
    app.include_router(image_router(images, store.get, image_settings))
    app.include_router(content_router(store, image_settings.public()))
    return app


app = create_app()
