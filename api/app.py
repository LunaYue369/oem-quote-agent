"""FastAPI app: creates the app and mounts the routers. One endpoint per file."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api import (
    create_organization,
    create_project,
    edit_draft,
    get_project,
    list_organizations,
    list_projects,
    rename_project,
    send_message,
    write_draft,
)

app = FastAPI(title="Acme Devices Quote")

app.include_router(list_organizations.router)
app.include_router(create_organization.router)
app.include_router(list_projects.router)
app.include_router(create_project.router)
app.include_router(get_project.router)
app.include_router(rename_project.router)
app.include_router(send_message.router)
app.include_router(write_draft.router)
app.include_router(edit_draft.router)

WEB = Path(__file__).resolve().parent.parent / "web"
app.mount("/web", StaticFiles(directory=WEB), name="web")


@app.get("/health", include_in_schema=False)
def health() -> dict:
    """Liveness probe. Does not touch the database or the model."""
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def list_page() -> FileResponse:
    """Serve the project list page (data is fetched by the page script)."""
    return FileResponse(WEB / "index.html")


@app.get("/projects/{project_id}", include_in_schema=False)
def project_page(project_id: str) -> FileResponse:
    """Serve the project page shell; the page script loads the project by id."""
    return FileResponse(WEB / "project.html")
