"""Shared Factory readiness and work ownership."""

from typing import Annotated

from fastapi import APIRouter, Depends

from code_factory.follower.service.groups import ProjectGroup, ProjectGroups
from code_factory.follower.service.swarm import Capability, Swarm, SwarmService
from code_factory.platform.web.dependencies import service_of

router = APIRouter(prefix="/api", tags=["follower"])


@router.get("/swarm")
async def swarm(service: Annotated[SwarmService, Depends(service_of(SwarmService))]) -> Swarm:
    """Show named installations, health, queue ownership and connection capacity."""
    return await service.dashboard()


@router.get("/project-health")
async def project_health(
    service: Annotated[SwarmService, Depends(service_of(SwarmService))],
) -> Capability:
    """Read local readiness on demand without publishing a machine report."""
    return await service.local_report()


GroupsDep = Annotated[ProjectGroups, Depends(service_of(ProjectGroups))]


@router.get("/project-groups")
async def project_groups(service: GroupsDep) -> list[ProjectGroup]:
    """List repository selections saved on this host."""
    return await service.all()


@router.post("/project-groups", status_code=201)
async def save_group(body: ProjectGroup, service: GroupsDep) -> dict[str, str]:
    """Save a group without creating any tickets."""
    await service.add(body)
    return {"notice": "Group saved"}


@router.delete("/project-groups")
async def forget_group(name: str, service: GroupsDep) -> dict[str, str]:
    """Remove the saved selection from the workspace."""
    await service.remove(name)
    return {"notice": "Group removed"}
