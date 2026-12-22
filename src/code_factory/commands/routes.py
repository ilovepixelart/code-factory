"""Tracking a repository from the browser, the route beside `code-factory track`."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from code_factory.commands.models import TrackBody
from code_factory.commands.service import RepositoryTracker
from code_factory.commands.service.projects import (
    AccessReport,
    Connection,
    Editor,
    ProjectService,
    ProviderInput,
    Selection,
    Update,
    connection,
)
from code_factory.platform.web.dependencies import service_of

router = APIRouter(prefix="/api", tags=["repositories"])

TrackerDep = Annotated[RepositoryTracker, Depends(service_of(RepositoryTracker))]


@router.post("/repositories", summary="Track a repository", status_code=201)
async def track(body: TrackBody, tracker: TrackerDep) -> JSONResponse:
    """`path`: an absolute folder in a git repository; its main checkout is tracked.

    Tracking the same checkout again changes nothing; `Location` is the list it is now in.
    """
    record = await tracker.track(body.path)
    return JSONResponse(
        record.model_dump(), status_code=201, headers={"Location": "/api/repositories"}
    )


ProjectsDep = Annotated[ProjectService, Depends(service_of(ProjectService))]


@router.get("/git-providers")
async def providers(service: ProjectsDep) -> list[Connection]:
    """List configured Git providers on this Factory."""
    return [connection(item) for item in await service.store.providers()]


@router.post("/git-providers", status_code=201)
async def configure_provider(body: ProviderInput, service: ProjectsDep) -> Connection:
    """Verify and save a provider."""
    return await service.configure(body)


@router.get("/git-providers/{identity}/repositories")
async def choices(identity: str, service: ProjectsDep) -> list[str]:
    """List repositories on the selected provider."""
    return await service.options(identity)


@router.get("/git-providers/{identity}/access")
async def check_access(identity: str, service: ProjectsDep) -> AccessReport:
    """Check repository visibility without changing credentials or exposing catalog entries."""
    return await service.access(identity)


@router.get("/repository-sources")
async def repository_sources(service: ProjectsDep) -> dict[str, str | None]:
    """Provider IDs of tracked checkouts on this Factory. Local registrations have no ID."""
    return await service.sources()


@router.get("/project-options")
async def project_options(service: ProjectsDep) -> list[dict[str, str | bool]]:
    """The configuration schema for the editor."""
    return service.settings.options()


@router.get("/projects")
async def project_names(service: ProjectsDep) -> list[str]:
    """All registered repositories, including team peers but excluding historical tickets."""
    return sorted(await service.repositories.registered_names())


@router.post("/projects", status_code=201)
async def create_project(body: Selection, service: ProjectsDep) -> dict[str, str]:
    """Clone a repository from its canonical link."""
    return {"name": await service.create(body)}


@router.get("/projects/{name}/settings")
async def read_project(name: str, service: ProjectsDep) -> Editor:
    """Return current settings and revision."""
    return await service.edit(name)


@router.post("/projects/{name}/settings")
async def update_project(name: str, body: Update, service: ProjectsDep) -> Editor:
    """Validate and save settings without editing the checkout."""
    await service.settings.save_project(
        await service.repositories.get(name),
        body.config,
        body.revision,
        allow_override=body.allow_override,
    )
    return await service.edit(name)
