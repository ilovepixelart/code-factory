"""The Memory page, consolidation suggestions and the owner's changes."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from code_factory.board.service import BoardService
from code_factory.memory.models import (
    EntryImage,
    MemoryEdit,
    MemoryEntry,
    MemoryFilter,
    MemoryKind,
    NewMemory,
)
from code_factory.memory.service import MemoryService
from code_factory.memory_extras.models import UNDO_KIND, History, Record, Restore
from code_factory.memory_extras.service import MemoryExtrasService
from code_factory.platform.errors import NotFoundError
from code_factory.platform.web.dependencies import service_of
from code_factory.undo.models import Changed
from code_factory.undo.service import UndoService

router = APIRouter(prefix="/api", tags=["memory"])

MemoryDep = Annotated[MemoryService, Depends(service_of(MemoryService))]
ExtrasDep = Annotated[MemoryExtrasService, Depends(service_of(MemoryExtrasService))]
UndoDep = Annotated[UndoService, Depends(service_of(UndoService))]
BoardDep = Annotated[BoardService, Depends(service_of(BoardService))]

OWNER = "owner:owner"
PAGE_MAX = 100


def _entry_json(row: Record | History) -> dict[str, Any]:
    """Keep the board's field order independent of the CLI representation."""
    fields = row.model_dump(mode="json")
    if isinstance(row, History):
        return {"repository": row.repository, **fields}
    for key in (
        "received_by",
        "cites",
        "expires",
        "stale_cites",
        "unused",
        "received_count",
        "last_received",
    ):
        fields[key] = fields.pop(key)
    return fields


def _found(entry: MemoryEntry) -> dict[str, str]:
    return {
        "repository": entry.repository,
        "path": f"memory/{entry.id}",
        "snippet": entry.statement,
        "open": f"#{entry.id}",
    }


async def _search(
    memory: MemoryService,
    extras: MemoryExtrasService,
    repository: str | None,
    query: str,
    *,
    limit: int,
) -> tuple[list[dict[str, str]], int]:
    if not query.strip():
        return [], 0
    entries = await memory.search(query, MemoryFilter(repository=repository))
    results = [_found(entry) for entry in entries[:limit]]
    matched = len(entries)
    for name in sorted(await extras.repositories()):
        if repository is None or name == repository:
            docs, count = await extras.knowledge(
                name, query, max(0, limit - len(results)), include_memory=False
            )
            results.extend(doc.model_dump() for doc in docs)
            matched += count
    return results, matched


def _window(total: int, page: int, size: int) -> slice:
    last = max((total + size - 1) // size, 1)
    start = (min(max(page, 1), last) - 1) * size
    return slice(start, start + size)


@router.get("/memory", summary="The Memory page")
async def page(  # noqa: PLR0913, PLR0917  # three services and search pagination
    memory: MemoryDep,
    board: BoardDep,
    extras: ExtrasDep,
    q: str = "",
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 25,
    repository: str | None = None,
) -> JSONResponse:
    """Entries by where they load, the history, and search results for `q`."""
    entries = await memory.list_entries(repository, include_retired=True)
    repositories = sorted({*await board.repositories(), *(e.repository for e in entries)})
    found, matched = await _search(memory, extras, repository, q, limit=page * size)
    window = _window(matched, page, size)
    shown = int(window.start // size) + 1
    details = await extras.details_for(entries, repositories)
    return JSONResponse(
        {
            "repositories": repositories,
            "proposals": [item.model_dump(mode="json") for item in details.proposals],
            "unreviewed": [_entry_json(row) for row in details.unreviewed],
            "rules": [_entry_json(row) for row in details.rules],
            "decisions": [_entry_json(row) for row in details.decisions],
            "lessons": [_entry_json(row) for row in details.lessons],
            "retired": [_entry_json(row) for row in details.retired],
            "loaded_chars": details.loaded_chars,
            "ceiling": details.ceiling,
            "rules_over": details.rules_over,
            "left_out": [item.model_dump(mode="json") for item in details.left_out],
            "pairs": [item.model_dump(mode="json") for item in details.pairs],
            "review_queue": [_entry_json(row) for row in details.review_queue],
            "results": found[window],
            "matched": matched,
            "page": shown,
            "size": size,
        }
    )


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Texts(_Strict):
    why: str = ""
    source: str = ""
    guard: str = ""
    scope: str = ""


class EditBody(_Texts):
    """The fields to change; `{}` marks the entry reviewed and changes nothing else."""

    kind: MemoryKind | None = None
    statement: str | None = None
    expires: str | None = None


class AddBody(_Texts):
    """A new entry; `supersedes` and `cites` are entry ids separated by commas."""

    repository: str
    kind: MemoryKind
    statement: str
    supersedes: str = ""
    cites: str = ""
    expires: str = ""
    until: str = ""


class MergeBody(_Strict):
    """`into`: the id of the entry that keeps it."""

    into: str


class RetireBody(_Strict):
    """`reason`: one line saying why it no longer applies."""

    reason: str


class SupersedeBody(_Strict):
    """The entry the replacement retires."""

    older: str


def _words(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _changed(notice: str = "") -> dict[str, Any]:
    return {"notice": notice, "undo": None}


@router.post("/memory", summary="Record an entry", status_code=201)
async def add(body: AddBody, memory: MemoryDep) -> JSONResponse:
    """`repository`, `kind`, `statement` and the optional text fields; `Location` reads it back."""
    fields = body.model_dump(exclude_unset=True)
    for name in ("supersedes", "cites"):
        if name in fields:
            fields[name] = _words(fields[name])
    entry = await memory.add(NewMemory.model_validate(fields), by=OWNER)
    location = f"/api/memory/{entry.repository}/{entry.id}"
    return JSONResponse(
        {**_changed(), "id": entry.id}, status_code=201, headers={"Location": location}
    )


@router.get("/memory/{repository}/{name}", summary="One entry")
async def entry(repository: str, name: str, memory: MemoryDep, extras: ExtrasDep) -> dict[str, Any]:
    """Read the same selection history and budget status as the list."""
    entries = await memory.list_entries(repository, include_retired=True)
    page = await extras.details_for(entries, [repository])
    for group in (page.unreviewed, page.rules, page.decisions, page.lessons, page.retired):
        for row in group:
            if row.id == name:
                return _entry_json(row)
    raise NotFoundError(f"{repository} has no memory entry {name}")


@router.patch("/memory/{repository}/{name}", summary="Edit an entry; it counts as reviewed")
async def edit(repository: str, name: str, body: EditBody, memory: MemoryDep) -> dict[str, Any]:
    """Any of kind, statement, why, source, guard, scope, expires; `{}` marks it reviewed."""
    await memory.edit(repository, name, MemoryEdit(**body.model_dump(exclude_unset=True)))
    return _changed()


@router.post("/memory/{repository}/{name}/approve", summary="Approve a proposal")
async def approve(repository: str, name: str, memory: MemoryDep) -> dict[str, Any]:
    """Sessions load it from now on."""
    await memory.approve(repository, name)
    return _changed()


@router.post("/memory/{repository}/{name}/dismiss", summary="Dismiss a proposal")
async def dismiss(repository: str, name: str, memory: MemoryDep) -> dict[str, Any]:
    """It moves to history as dismissed."""
    await memory.dismiss(repository, name)
    return _changed()


async def _offer(undo: UndoService, notice: str, *images: EntryImage) -> Changed:
    return await undo.offer(UNDO_KIND, Restore(images=images).model_dump(mode="json"), notice)


@router.post("/memory/{repository}/{name}/merge", summary="Merge an entry into another")
async def merge(
    repository: str, name: str, body: MergeBody, memory: MemoryDep, undo: UndoDep
) -> Changed:
    """`into`: the id of the entry that keeps it."""
    folded, target, images = await memory.merge_with_images(repository, name, body.into)
    return await _offer(undo, f'Merged "{folded.statement}" into "{target.statement}"', *images)


@router.post("/memory/{repository}/{name}/retire", summary="Retire an entry")
async def retire(
    repository: str, name: str, body: RetireBody, memory: MemoryDep, undo: UndoDep
) -> Changed:
    """`reason`: one line saying why it no longer applies."""
    entry, image = await memory.retire_with_image(repository, name, body.reason)
    return await _offer(undo, f'Retired "{entry.statement}"', image)


@router.post("/memory/{repository}/{name}/supersede", summary="Supersede an entry")
async def supersede(
    repository: str, name: str, body: SupersedeBody, memory: MemoryDep, undo: UndoDep
) -> Changed:
    """Retire the older entry while keeping the replacement's existing links."""
    replacement, older, images = await memory.supersede(repository, name, body.older)
    return await _offer(undo, f'"{replacement.statement}" superseded "{older.statement}"', *images)
