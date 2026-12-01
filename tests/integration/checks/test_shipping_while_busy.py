"""A shipped head is eventually checked if the previous head occupied its ticket slot."""

from pathlib import Path

from checks_support import write_config
from code_factory.checks.service import CheckService
from code_factory.delivery.ports import Candidate, DeliveryPorts
from code_factory.delivery.service import DeliveryService
from code_factory.delivery.service.neighbours import ChecksAdapter
from code_factory.platform.db import UnitOfWork
from code_factory.platform.services import Services
from code_factory.tickets.models import Ticket
from delivery_fakes import URL, Fakes, Places, ScriptedGh, pull_answer
from git_support import commit, git


async def test_delivery_recovers_a_check_displaced_by_an_older_commit(
    checks: CheckService, started: Ticket, root: Path, uow: UnitOfWork
) -> None:
    git(root, "switch", started.branch)
    older = git(root, "rev-parse", "HEAD")
    ticket = Candidate(
        id=started.id,
        repository=started.repository,
        title=started.title,
        branch=started.branch,
        column="build",
    )
    fake = Fakes(ticket=ticket, local_tip=older)
    services = Services()
    services.add(CheckService, checks)
    ports = DeliveryPorts(
        tickets=fake, git=fake, checks=ChecksAdapter(services), places=Places(fake), policy=fake
    )
    gh = ScriptedGh()
    gh.answer(("pr", "list"), [])
    gh.answer(("pr", "create"), URL)
    gh.answer(("pr", "view"), pull_answer(head=older))
    delivery = DeliveryService(uow, ports, gh)
    write_config(root, '[checks]\ncommand = "true"\n[agents]\nsandbox = false\n')
    assert (await delivery.ship(ticket.id)).shipped
    [first] = await checks.recent_runs(subject=ticket.id)
    newer = commit(root, "Advance ticket", **{"work.txt": "new\n"})
    git(root, "switch", "main")
    write_config(root, '[checks]\ncommand = "true"\n[agents]\nsandbox = false\n')
    fake.local_tip = newer
    gh.answer(("pr", "view"), pull_answer(head=newer))
    assert (await delivery.run_pass(("ship_added",))).steps == {"ship_added": "1 pushed"}
    assert [r.commit for r in await checks.recent_runs(subject=ticket.id)] == [older]
    await delivery.run_pass(("ship_added",))
    assert [r.commit for r in await checks.recent_runs(subject=ticket.id)] == [older]
    await checks.run_now(first.id)
    restarted = DeliveryService(uow, ports, gh)
    for _ in range(2):
        assert (await restarted.run_pass(("ship_added",))).steps == {"ship_added": "0 pushed"}
    runs = await checks.recent_runs(subject=ticket.id)
    assert [r.commit for r in runs] == [newer, older]
    await checks.run_now(runs[0].id)
    assert await checks.verdict(started.repository, ticket.id, newer) == "passed"
    await restarted.run_pass(("ship_added",))
    assert len(await checks.recent_runs(subject=ticket.id)) == 2
