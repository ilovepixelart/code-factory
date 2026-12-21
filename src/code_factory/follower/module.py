"""The `follower` module as the platform sees it."""

import os

from code_factory.board.service import CardQueue
from code_factory.checks.service import CheckService
from code_factory.follower import tables  # noqa: F401  # puts the tables on Base.metadata
from code_factory.follower.cli import follower_command
from code_factory.follower.ports import FollowerPorts
from code_factory.follower.routes import router
from code_factory.follower.service import FollowerService, Leader, QueueService
from code_factory.follower.service.card_queue import QueueAdapter
from code_factory.follower.service.groups import ProjectGroups
from code_factory.follower.service.neighbours import (
    BoardAdapter,
    FilingAdapter,
    WorkAdapter,
)
from code_factory.follower.service.swarm import SwarmService
from code_factory.platform.background import BackgroundTasks
from code_factory.platform.db import create_engine
from code_factory.platform.module import Module, Resources
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.service import RunService

PASS_S = float(os.environ.get("CODE_FACTORY_FOLLOWER_SECONDS", "5"))


def _provide(services: Services, resources: Resources) -> None:
    factory_id = resources.settings.factory_id
    swarm = SwarmService(services, resources.uow, resources.settings)
    services.add(SwarmService, swarm)
    services.add(
        ProjectGroups, ProjectGroups(resources.settings.state_dir, services.get(RepositoryService))
    )
    if factory_id:
        services.get(CheckService).bind_readiness(swarm.check_ready)
    queue = QueueService(resources.uow, factory_id)
    ports = FollowerPorts(
        board=BoardAdapter(services), work=WorkAdapter(services), filing=FilingAdapter(services)
    )
    services.add(QueueService, queue)
    services.add(CardQueue, QueueAdapter(services, queue))
    services.add(
        FollowerService,
        FollowerService(
            resources.uow,
            ports,
            queue,
            factory_id=factory_id,
            on_hold=services.get(RunService).record_startup,
            readiness=swarm.blockers if factory_id else None,
            preflight=None if factory_id else swarm.local_preflight,
        ),
    )
    # Named installations keep their session lock off the service pool. Use a
    # normal SQLAlchemy connection so invalidation reliably closes the session.
    engine = resources.engine
    if factory_id:
        engine = create_engine(
            resources.settings.model_copy(update={"db_pool_size": 1, "db_max_overflow": 0})
        )
    leader = Leader(engine, factory_id)
    services.add(Leader, leader)
    resources.on_stop.append(leader.let_go)
    if factory_id:
        resources.on_stop.append(engine.dispose)


def _background(services: Services, tasks: BackgroundTasks) -> None:
    follower, leader = services.get(FollowerService), services.get(Leader)
    tasks.start("swarm", services.get(SwarmService).monitor)
    report = tasks.report("follower")
    tasks.start("follower", lambda: follower.run(PASS_S, leader.lead, report=report))


module = Module(
    name="follower",
    router=router,
    provide=_provide,
    commands=(follower_command,),
    background=_background,
)
