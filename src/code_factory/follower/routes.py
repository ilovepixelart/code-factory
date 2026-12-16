"""Shared Factory readiness and work ownership."""

from typing import Annotated

from fastapi import APIRouter, Depends

from code_factory.follower.service.swarm import Swarm, SwarmService
from code_factory.platform.web.dependencies import service_of

router = APIRouter(prefix="/api", tags=["follower"])


@router.get("/swarm")
async def swarm(service: Annotated[SwarmService, Depends(service_of(SwarmService))]) -> Swarm:
    """Show named installations, health, queue ownership and connection capacity."""
    return await service.dashboard()
