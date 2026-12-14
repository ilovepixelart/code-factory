"""Taking a finished ticket branch to GitHub, and following its pull request."""

from datetime import timedelta

from code_factory.delivery.adapters.cloud_reviews import cloud_reviews
from code_factory.delivery.adapters.gh import GhTimeoutError
from code_factory.delivery.models import DeliveryEvent, PullView, ShipOutcome
from code_factory.delivery.ports import Candidate
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.rules import attempts, next_retry, open_match, pull_body, ship_due
from code_factory.delivery.service.base import Collaborators, delivery_attempt, logger
from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.text import screen_secrets

READ_EVERY = timedelta(seconds=60)
PUSH_READ_EVERY = timedelta(seconds=10)
PUSH_REFRESH_WINDOW = timedelta(seconds=60)
SHIP_COLUMNS = {"build", "review"}
LIST_FIELDS = "url,headRefName,headRefOid,baseRefName,isCrossRepository"


def _unrecorded(
    pull: dict[str, object], by_branch: dict[str, Candidate], known: set[str]
) -> tuple[Candidate, str] | None:
    """The ticket and url of an open same-repository pull request not recorded yet."""
    ticket = by_branch.get(str(pull.get("headRefName") or ""))
    url = str(pull.get("url") or "")
    if ticket is None or not url or url in known or pull.get("isCrossRepository"):
        return None
    return ticket, url


class ShippingMixin(Collaborators):
    """Ship, ship added commits, refresh and record pull requests opened by hand."""

    async def ship(
        self, ticket_id: str, *, retry: bool = False, automatic: bool = False
    ) -> ShipOutcome:
        """Push the branch tip by id and open (or recognise) its pull request.

        `retry` is the owner asking again: a recorded failure of the head no longer holds it.
        """
        ticket = await self._ports.tickets.get(ticket_id)
        async with self._exclusive(f"branch/{ticket.repository}/{ticket.branch}"):
            pull = await self._pull_of(ticket_id)
            if pull is not None and pull.url and pull.head:
                return ShipOutcome(
                    ticket_id=ticket_id, shipped=False, url=pull.url, reason="shipped"
                )
            return await self._first_ship(ticket, retry=retry, automatic=automatic)

    async def _first_ship(  # noqa: PLR0911
        self, ticket: Candidate, *, retry: bool = False, automatic: bool = False
    ) -> ShipOutcome:
        git, repository = self._ports.git, ticket.repository
        default = await git.default_branch(repository)
        tip, _ = await git.tip(repository, ticket.branch)
        if not tip or not ticket.branch:
            return self._not(ticket, "the branch has no commit")
        if not await git.holds_code(repository, default, tip):
            return self._not(ticket, "the branch holds no code of its own")
        if await self._ports.tickets.is_incomplete_head(ticket.id, tip):
            return self._not(ticket, "waiting for a completed Build commit")
        if automatic and (hold := await self._check_hold(ticket, tip)):
            return self._not(ticket, hold)
        events = await self._events_of(ticket.id)
        if not retry and not ship_due(events, tip, self._clock()):
            return self._not(ticket, "a failed ship of this head waits")
        held = await self._screen(repository, ticket.branch, default, tip)
        if held is not None:
            await self._record(self._event(ticket.id, "ship_failed", head=tip, reason=held))
            return self._not(ticket, held)
        await self._record(self._event(ticket.id, "ship_started", head=tip))
        found = await self._find_review(ticket, default)
        if found is not None:
            return await self._adopt(ticket, found, tip)
        return await self._push_and_open(ticket, default, tip, events)

    async def _find_review(self, ticket: Candidate, default: str) -> tuple[str, str] | None:
        repository = ticket.repository
        if remote := await self._cloud_repo(repository):
            async with cloud_reviews(remote) as reviews:
                review = await reviews.find(ticket.branch, default)
            return (review.url, review.reading.head) if review else None
        listed = await self._gh_json(
            repository,
            [
                "pr",
                "list",
                "--head",
                ticket.branch,
                "--base",
                default,
                "--state",
                "open",
                "--json",
                LIST_FIELDS,
            ],
        )
        return open_match(listed, default)

    async def _check_hold(self, ticket: Candidate, head: str) -> str:
        """Queue a missing required check before automatically publishing this commit."""
        checks = self._ports.checks
        if not await checks.configured(ticket.repository, ticket.id):
            return ""
        verdict = await checks.verdict(ticket.repository, ticket.id, head)
        if verdict == "missing":
            await checks.queue(ticket.id, head)
            return f"waiting for required checks on {head}"
        return "" if verdict == "passed" else f"required checks failed on {head}"

    async def _adopt(self, ticket: Candidate, found: tuple[str, str], tip: str) -> ShipOutcome:
        url, head = found
        if head != tip:
            reason = f"an open pull request {url} holds another head"
            await self._record(self._event(ticket.id, "ship_failed", head=tip, reason=reason))
            return self._not(ticket, reason)
        await self._opened(ticket, url, tip)
        return ShipOutcome(ticket_id=ticket.id, shipped=True, url=url)

    async def _push_and_open(
        self, ticket: Candidate, default: str, tip: str, events: list[DeliveryEvent]
    ) -> ShipOutcome:
        repository = ticket.repository
        try:
            await self._ports.git.push(repository, tip, ticket.branch)
        except CodeFactoryError as error:
            return await self._failed(ticket, tip, str(error), events)
        await self._record(self._event(ticket.id, "ship_pushed", head=tip))
        title = f"{ticket.id}: {ticket.title}"
        body = pull_body(
            ticket.title, [], default, tip, await self._ports.tickets.behaviour(ticket.id)
        )
        draft = (await self._ports.places.switches(repository)).draft
        if remote := await self._cloud_repo(repository):
            try:
                async with cloud_reviews(remote) as reviews:
                    review = await reviews.create(ticket.branch, default, title, body, draft=draft)
            except CodeFactoryError as error:
                return await self._failed(ticket, tip, str(error), events)
            if (review.branch, review.reading.base, review.reading.head) != (
                ticket.branch,
                default,
                tip,
            ):
                return await self._failed(
                    ticket, tip, "the hosted review does not match the shipped revision", events
                )
            url = review.url
        else:
            try:
                answer = await self._gh_in(
                    repository,
                    [
                        "pr",
                        "create",
                        *(["--draft"] if draft else []),
                        "--head",
                        ticket.branch,
                        "--base",
                        default,
                        "--title",
                        title,
                        "--body",
                        body,
                    ],
                )
            except GhTimeoutError as error:
                return await self._failed(ticket, tip, str(error), events)
            if not answer.ok:
                return await self._failed(ticket, tip, answer.reason, events)
            url = answer.stdout.strip().splitlines()[-1] if answer.stdout.strip() else ""
        await self._opened(ticket, url, tip)
        return ShipOutcome(ticket_id=ticket.id, shipped=True, url=url)

    async def _failed(
        self, ticket: Candidate, tip: str, reason: str, events: list[DeliveryEvent]
    ) -> ShipOutcome:
        retry = next_retry(attempts(events, "ship_failed", tip), reason, self._clock())
        await self._record(
            self._event(ticket.id, "ship_failed", head=tip, reason=reason, retry_at=retry)
        )
        return self._not(ticket, reason)

    async def _opened(self, ticket: Candidate, url: str, tip: str) -> None:
        await self._record(self._event(ticket.id, "pull_request", url=url, head=tip))
        await self._read_pull(ticket.id, ticket.repository, url)
        async with self._uow() as session:
            await DeliveryRepository(session).set_shipped(ticket.id, tip)
        await self._ports.checks.queue(ticket.id, tip)

    async def _screen(self, repository: str, branch: str, base: str, tip: str) -> str | None:
        """Why what the push sends is held: a secret in the branch, a message or a path."""
        git = self._ports.git
        places = {"the branch name": branch}
        for number, message in enumerate(await git.messages(repository, base, tip), 1):
            places[f"commit message {number}"] = message
        places["the changed paths"] = "\n".join(await git.paths(repository, base, tip))
        for place, text in places.items():
            found = screen_secrets(text)
            if found:
                return f"the screen held the push: a secret in {place}, line {found[0].line}"
        return None

    def _not(self, ticket: Candidate, reason: str) -> ShipOutcome:
        return ShipOutcome(ticket_id=ticket.id, shipped=False, reason=reason)

    async def ship_added(self, pull: PullView, ticket: Candidate) -> bool:
        """Ship new repair commits, including a push recovered from an earlier attempt."""
        async with self._exclusive(f"branch/{ticket.repository}/{ticket.branch}"):
            current = await self._pull_of(ticket.id)
            if current is None or current.url != pull.url:
                return False
            return await self._ship_added(current, ticket)

    async def _ship_added(self, pull: PullView, ticket: Candidate) -> bool:
        git, repository = self._ports.git, pull.repository
        tip, origin = await git.tip(repository, ticket.branch)
        if pull.state != "open" or not pull.shipped_head or not tip:
            return False
        if tip == pull.shipped_head == pull.head:
            await self._ports.checks.recover_shipped_check(repository, ticket.id, tip)
        if tip == pull.shipped_head or await self._ports.tickets.is_incomplete_head(ticket.id, tip):
            return False
        if not await git.descends(repository, pull.shipped_head, tip) or (
            origin and not await git.descends(repository, origin, tip)
        ):
            return False
        default = await git.default_branch(repository)
        held = await self._screen(repository, ticket.branch, default, tip)
        if held is not None:
            logger.warning("delivery: %s not pushed: %s", ticket.id, held)
            return False
        reason = await self._repair_push(pull, ticket.branch, tip, origin)
        if reason is None:
            return False
        await self._record(
            self._event(ticket.id, "branch_pushed", url=pull.url, head=tip, reason=reason)
        )
        async with self._uow() as session:
            repo = DeliveryRepository(session)
            await repo.set_shipped(ticket.id, tip)
            await repo.claim_poll(f"pull-refresh:{ticket.id}", self._clock(), timedelta())
        await self._read_pull(ticket.id, repository, pull.url, expected_head=tip)
        await self._ports.checks.queue(ticket.id, tip)
        return True

    async def _repair_push(
        self, pull: PullView, branch: str, head: str, tracked_head: str
    ) -> str | None:
        """Push once, or reconcile a persisted attempt against the actual remote branch."""
        git = self._ports.git
        started = any(
            (event.kind, event.url, event.head) == ("ship_started", pull.url, head)
            for event in await self._events_of(pull.ticket_id)
        )
        if started:
            upstream = await git.remote_tip(pull.repository, branch)
            if upstream == head:
                return "Recovered accepted repair push confirmed by origin"
            if upstream != pull.shipped_head:
                return None  # wait if origin cannot be confirmed or somebody else advanced it
        elif tracked_head == head:
            return ""
        else:
            await self._record(self._event(pull.ticket_id, "ship_started", url=pull.url, head=head))
        await git.push(pull.repository, head, branch)
        return ""

    async def refresh_pulls(self) -> int:
        """Refresh unresolved recent pushes promptly and other open pulls once a minute."""
        async with self._uow() as session:
            pulls = await DeliveryRepository(session).refresh_candidates(
                self._clock() - PUSH_REFRESH_WINDOW
            )
        count = 0
        for pull, pushed_at in pulls:
            now = self._clock()
            recent = pushed_at is not None and now - PUSH_REFRESH_WINDOW < pushed_at <= now
            unresolved = pull.head != pull.shipped_head or pull.ci in {"none", "pending"}
            interval = PUSH_READ_EVERY if recent and unresolved else READ_EVERY
            if now - pull.read_at < interval:
                continue
            async with self._uow() as session:
                claimed = await DeliveryRepository(session).claim_poll(
                    f"pull-refresh:{pull.ticket_id}", now, interval
                )
            if not claimed:
                continue
            expected = pull.shipped_head if recent else ""
            logger.info(
                "delivery.pull_refresh",
                extra={
                    "ticket_id": pull.ticket_id,
                    "head": expected or pull.head,
                    "shipped_head": pull.shipped_head,
                    "interval_s": int(interval.total_seconds()),
                },
            )
            with delivery_attempt("refresh", pull.repository, pull.ticket_id):
                await self._read_pull(
                    pull.ticket_id,
                    pull.repository,
                    pull.url,
                    expected_head=pull.shipped_head,
                    require_host_head=recent,
                )
                count += 1
        return count

    async def record_opened(self, candidates: list[Candidate]) -> int:
        """Record pull requests opened by hand for ticket branches, once a minute per repository."""
        branches: dict[str, dict[str, Candidate]] = {}
        for ticket in candidates:
            branches.setdefault(ticket.repository, {})[ticket.branch] = ticket
        recorded = 0
        for repository, by_branch in branches.items():
            with delivery_attempt("discovery", repository):
                recorded += await self._discover_pulls(repository, by_branch)
        return recorded

    async def _discover_pulls(self, repository: str, by_branch: dict[str, Candidate]) -> int:
        async with self._uow() as session:
            repo = DeliveryRepository(session)
            if not await repo.claim_poll(f"pulls:{repository}", self._clock()):
                return 0
            known = await repo.known_urls(repository)
        if remote := await self._cloud_repo(repository):
            async with cloud_reviews(remote) as reviews:
                candidates = [
                    (by_branch[r.branch], r.url)
                    async for r in reviews.opened()
                    if r.branch in by_branch and r.url not in known
                ]
        else:
            listed = await self._gh_json(
                repository, ["pr", "list", "--state", "open", "--json", LIST_FIELDS]
            )
            candidates = (
                [match for pull in listed if (match := _unrecorded(pull, by_branch, known))]
                if isinstance(listed, list)
                else []
            )
        recorded = 0
        for ticket, url in candidates:
            if await self._pull_of(ticket.id) is not None:
                continue
            with delivery_attempt("discovery", repository, ticket.id):
                if await self._read_pull(ticket.id, repository, url) is not None:
                    recorded += 1
        return recorded
