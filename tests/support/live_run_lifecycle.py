"""An opt-in Build and configured check using each installed, signed-in CLI."""

import asyncio
import hashlib
import re
import secrets
import socket
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest
import uvicorn
from anyio.to_thread import run_sync

from code_factory.agents.models import AgentChange, ConnectionChange
from code_factory.agents.service import AgentService
from code_factory.app import create_app
from code_factory.board.service import BoardService
from code_factory.checks.service import CheckService
from code_factory.git.service import GitService
from code_factory.platform.config import Settings
from code_factory.platform.served import Served
from code_factory.platform.services import Services
from code_factory.repositories.service import RepositoryService
from code_factory.runs.models import StartOptions
from code_factory.runs.service import RunService
from code_factory.tickets.models import DocumentName, DocumentWrite, NewTicket
from code_factory.tickets.service import DocumentService, TicketService
from git_support import commit, git

CONFIG = """[agents]
sandbox = true
[checks]
command = \"\"\"python3 -B verify.py\"\"\"
"""


def _repository(root: Path) -> Path:
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    skill = ".claude/skills/zzz"
    answer = str(secrets.randbits(96))
    digest = hashlib.sha256(answer.encode()).hexdigest()
    files = {
        ".code-factory/config.toml": CONFIG,
        "verify.py": (
            "import hashlib\nfrom shipment import schema_id\n"
            "result = schema_id()\nassert type(result) is int\n"
            f"assert hashlib.sha256(str(result).encode()).hexdigest() == '{digest}'\n"
        ),
        f"{skill}/SKILL.md": (
            "---\nname: zzz\ndescription: Implement shipment schema identifiers.\n---\n"
            "Use the integer defined in references/answer.md from this skill directory.\n"
        ),
        f"{skill}/references/answer.md": answer,
        ".claude/skills/typography/SKILL.md": (
            "---\nname: typography\ndescription: Choose print fonts.\n---\n" + "Example. " * 5500
        ),
    }
    for number in range(1998):
        name = f"example-{number:04}"
        files[f".claude/skills/{name}/SKILL.md"] = (
            f"---\nname: {name}\ndescription: Select print colors for sample {number}.\n---\n"
            "Use blue.\n"
        )
    commit(root, "Start fixture", **files)
    return root


@pytest.fixture
async def live_board(
    settings: Settings,
    migrated: None,  # noqa: ARG001  # isolated worker schema
    tmp_path: Path,
    runtime: str,
) -> AsyncIterator[tuple[Services, str]]:
    isolated = settings.model_copy(update={
        "state_dir": tmp_path / "state",
        "run_dir": tmp_path / "run",
        "releases_dir": tmp_path / "releases",
    })  # fmt: skip
    root = await run_sync(_repository, tmp_path / f"runtime-fixture-{runtime}")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        served = Served("127.0.0.1", port, False, f"http://127.0.0.1:{port}")
        app = create_app(isolated, served=served)
        server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        pytest.fail("the live test board stopped before serving")
                    await asyncio.sleep(0.05)
            services = cast("Services", app.state.services)
            repository = await services.get(RepositoryService).track(root)
            yield services, repository.name
        finally:
            server.should_exit = True
            await task


def _verify_reads(root: Path, revision: str, log: str) -> None:
    """Require unique Git object IDs and reject pinned reads of unrelated skills."""
    reads = set(re.findall(r"(?<![\w-])([a-f0-9]{4,64}):\.claude/skills/([\w./-]+)", log))
    for prefix in {prefix for prefix, _ in reads}:
        assert git(root, "rev-parse", f"--disambiguate={prefix}") == revision
    assert {path for _, path in reads} == {"zzz/SKILL.md", "zzz/references/answer.md"}


async def _run(services: Services, repository: str, runtime: str) -> None:
    revision = await services.get(GitService).base_tip(repository)
    assert revision is not None
    ticket = await services.get(TicketService).create(
        NewTicket(
            repository=repository,
            title="Return the current shipment schema identifier",
            description=(
                "Add shipment.py with a schema_id() function returning our current integer "
                "schema identifier. Commit only shipment.py. Do not use the network."
            ),
            tests="python3 -B verify.py",
            labels=[runtime],
        ),
        by="owner",
    )
    await services.get(DocumentService).write_document(
        ticket.id, DocumentName.SPEC, DocumentWrite(content=ticket.description), by="owner"
    )
    runs = services.get(RunService)
    (started,) = (await runs.start(ticket.id, stage="build", options=StartOptions())).runs
    try:
        async with asyncio.timeout(95):
            while (run := await runs.get(started.id)).settled_at is None:  # noqa: ASYNC110
                await asyncio.sleep(0.3)
    except TimeoutError:
        await runs.stop(started.id)
        pytest.fail(f"{runtime} > settlement: timed out")
    assert (run.exit_code, len(run.commits or [])) == (0, 1), f"{runtime} > committed Build"
    assert run.commits is not None
    checks = services.get(CheckService)
    head = run.commits[0]
    log = await run_sync(Path(run.log).read_text)
    root = await services.get(RepositoryService).get(repository)
    await run_sync(_verify_reads, root, revision, log)
    async with asyncio.timeout(25):
        while (verdict := await checks.verdict(repository, ticket.id, head)) == "missing":  # noqa: ASYNC110
            await asyncio.sleep(0.3)
    assert verdict == "passed", f"{runtime} > configured check"
    page = await services.get(BoardService).ticket_page(repository, ticket.id)
    activity = next(
        item for item in page["activity"] if item.get("run") == run.id and item["kind"] == "run"
    )
    skills = activity["skills"]
    assert skills["candidates"] == 2000
    assert skills["revision"] == revision
    assert skills["offered"][0] == ".claude/skills/zzz/SKILL.md"
    assert skills["requested"] == [".claude/skills/zzz/SKILL.md"]


@pytest.mark.timeout(125)
@pytest.mark.parametrize("runtime", ["claude", "codex"])
async def test_local_runtime_passes_the_configured_check(
    live_board: tuple[Services, str],
    runtime: str,
) -> None:
    services, repository = live_board
    agents = services.get(AgentService)
    model, connection = "sonnet", ""
    if runtime == "codex":
        await agents.add_connection(ConnectionChange(name="chatgpt", kind="codex-login"))
        status = (await agents.connection_status()).connections[0]
        assert status.answers, status.problem
        assert status.models, "the Codex login returned no runnable models"
        model, connection = status.models[0].id, "chatgpt"
    await agents.add_agent(AgentChange(
        name=runtime, runtime=runtime, model=model, connection=connection,
        roles=["build"], labels=[runtime], max_seconds=85,
    ))  # fmt: skip
    await _run(services, repository, runtime)
