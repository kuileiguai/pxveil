"""FastAPI entry point: wiring only.

Two audiences, two route modules:

  routes.stage     /v1/stage/{id}/...   a business process drives her
  routes.pages     /api/config, /ws, /ws/voice
  routes.admin     /admin/api/...       a human configures her
  routes.probe     /admin/api/providers/{id}/synth|transcribe|chat  test benches
  routes.training  /admin/api/dataset/...  training corpus generation

Shared state (store, hub, life engine, synthesis) lives in `runtime`, so this
file stays a table of contents: create the app, mount the routers, mount the
static pages.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .routes import admin, pages, probe, stage, training
from .runtime import ADMIN, ASSETS, WEB, lifespan

app = FastAPI(title="Avatar Stage", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(stage.router)
app.include_router(pages.router)
app.include_router(admin.router)
app.include_router(probe.router)
app.include_router(training.router)


@app.get("/admin")
async def admin_no_slash():
    """StaticFiles only answers /admin/, so /admin (what people type) must redirect.

    Registered before the mounts: the "/" mount would otherwise swallow it.
    """
    return RedirectResponse(url="/admin/", status_code=307)


app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")
app.mount("/admin", StaticFiles(directory=ADMIN, html=True), name="admin")
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
