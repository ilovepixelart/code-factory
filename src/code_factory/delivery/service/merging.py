"""The board merge: every guard on the same head, then `gh pr merge --match-head-commit`."""

import json

from code_factory.delivery.adapters.cloud_reviews import GitLabReviews, cloud_reviews
from code_factory.delivery.models import (
    LiveRead,
    Merged,
    MergeFacts,
    MergeRefusedError,
    MergeRequest,
    MergeVerdict,
    NotReadyError,
    PullReading,
    PullView,
)
from code_factory.delivery.repository import DeliveryRepository
from code_factory.delivery.rules import (
    attempts,
    merge_decision,
    merge_due,
    next_retry,
    recorded_merge_refusal,
)
from code_factory.delivery.rules.pulls import protection_detail
from code_factory.delivery.service.base import Collaborators, delivery_attempt, logger
from code_factory.platform.errors import (
    CodeFactoryError,
    ConflictError,
    DatabaseBusyError,
    DatabaseUnavailableError,
    NotFoundError,
    UnavailableError,
)
from code_factory.platform.text.git_host import GitHost

LIVE_FIELDS = (
    "state,baseRefName,headRefOid,mergeStateStatus,isDraft,reviewDecision,statusCheckRollup"
)
NO_TICKET = "no such ticket"


def _check_approved_head(pull: PullView | None, expected_head: str | None) -> None:
    if (
        expected_head is not None
        and pull is not None
        and (not expected_head or expected_head != pull.shipped_head)
    ):
        raise NotReadyError("The pull request changed. Refresh and approve its current commit.")


def _completion_reason(host: GitHost, current: PullReading) -> str:
    status = current.merge_state or "unknown"
    if host == GitHost.AZURE:
        return (
            "Complete this PR in Azure Repos. Automatic completion is disabled. "
            f"Policy status: {status}."
        )
    if status != "mergeable" or current.ci != "passed":
        return f"GitLab merge status: {status}. Pipeline for the reviewed commit: {current.ci}."
    return ""


class MergingMixin(Collaborators):
    """Merging a ticket's pull request."""

    async def _live(self, repository: str, url: str) -> LiveRead:
        if remote := await self._cloud_repo(repository):
            current = await self._cloud_reading(remote, url)
            if current is None:
                raise NotReadyError("the tracked repository does not own this review")
            reason = _completion_reason(remote.host, current)
            return LiveRead(
                state=current.state,
                head=current.head,
                base=current.base,
                draft=current.draft,
                merge_state="BLOCKED" if reason else "CLEAN",
                completion_reason=reason,
            )
        answer = await self._gh_in(repository, ["pr", "view", url, "--json", LIVE_FIELDS])
        if not answer.ok:
            return LiveRead(state="", base="", head="", merge_state="", base_error=answer.reason)
        data = json.loads(answer.stdout or "{}")
        return LiveRead(
            state=str(data.get("state") or ""),
            base=str(data.get("baseRefName") or ""),
            head=str(data.get("headRefOid") or ""),
            merge_state=str(data.get("mergeStateStatus") or ""),
            protection_detail=protection_detail(data),
            draft=data.get("isDraft") is True,
        )

    async def _facts(self, ticket_id: str) -> tuple[str, MergeFacts]:
        """The ticket's repository and the recorded evidence used by every merge guard."""
        ticket = await self._ports.tickets.get(ticket_id)
        repository = ticket.repository
        pull = await self._pull_of(ticket_id)
        configured = await self._ports.checks.configured(repository, ticket_id)
        checked = "missing"
        if pull is not None and pull.head:
            checked = await self._ports.checks.verdict(repository, ticket_id, pull.head)
        return repository, MergeFacts(
            pull=pull,
            default_branch=await self._ports.git.default_branch(repository),
            checks_configured=configured,
            checked=checked if checked in {"passed", "failed"} else "missing",
            events=tuple(await self._events_of(ticket_id)),
        )

    async def _with_live(self, repository: str, facts: MergeFacts) -> MergeFacts:
        pull = facts.pull
        if pull is None or not pull.url:
            return facts
        return facts.model_copy(update={"live": await self._live(repository, pull.url)})

    async def why(self, ticket_id: str) -> MergeVerdict:
        """The merge rule's verdict now, with a live read of the pull request."""
        repository, facts = await self._facts(ticket_id)
        return merge_decision(await self._with_live(repository, facts))

    def owner_hold(self, ticket_id: str, head: str) -> str:
        """The last unattended merge check's owner hold, for this exact head."""
        held_head, reason = self._owner_holds.get(ticket_id, ("", ""))
        return reason if held_head == head else ""

    async def _check_automatic_policy(self, ticket_id: str, head: str) -> None:
        hold = await self._ports.policy.automatic_hold(ticket_id, head)
        if hold is not None and hold.owner:
            self._owner_holds[ticket_id] = (head, hold.reason)
        else:
            self._owner_holds.pop(ticket_id, None)
        if hold is not None:
            raise NotReadyError(hold.reason)

    async def merge(
        self, ticket_id: str, by: str = "", *, expected_head: str | None = None
    ) -> Merged:
        """Merge the ticket's pull request when every guard holds; `NotReadyError` otherwise.

        An owner call (`by` set) can resolve an unattended hold and skips the retry wait.
        """
        async with self._exclusive(f"ticket/{ticket_id}"):
            return await self._merge(ticket_id, by, expected_head=expected_head)

    async def land(self, ticket_id: str, url: str, head: str) -> Merged:
        """Merge the exact pull and commit pushed by the owner's land command."""
        async with self._exclusive(f"ticket/{ticket_id}"):
            ticket = await self._ports.tickets.get(ticket_id)
            pull = await self._read_pull(ticket_id, ticket.repository, url, shipped_head=head)
            if pull is None:
                raise NotReadyError("the pull request no longer holds the commit being landed")
            return await self._merge(ticket_id, "owner:owner", landing=(url, head))

    async def _refused_merge(
        self, ticket_id: str, facts: MergeFacts, pull: PullView, verdict: MergeVerdict
    ) -> Merged:
        if await self._recover_live_merge(facts, pull):
            return Merged(url=pull.url, head=pull.shipped_head)
        self._owner_holds.pop(ticket_id, None)
        if verdict.record_base_unread:
            await self._record(
                self._event(
                    ticket_id,
                    "merge_base_unread",
                    url=pull.url,
                    head=pull.head,
                    reason=verdict.reason,
                )
            )
        raise NotReadyError(verdict.reason)

    async def _merge(
        self,
        ticket_id: str,
        by: str,
        *,
        landing: tuple[str, str] | None = None,
        expected_head: str | None = None,
    ) -> Merged:
        repository, facts = await self._facts(ticket_id)
        _check_approved_head(facts.pull, expected_head)
        if by:
            facts = await self._with_live(repository, facts)
        pull = facts.pull
        if pull is None:
            raise NotReadyError(merge_decision(facts).reason or NO_TICKET)
        if landing is not None and (pull.url, pull.shipped_head) != landing:
            raise NotReadyError("the recorded pull request changed during landing")
        if not by and not merge_due(facts, self._clock()):
            raise NotReadyError("a failed merge of this head waits before it is tried again")
        verdict = recorded_merge_refusal(facts) if not by else None
        if verdict is None:
            if not by:
                facts = await self._with_live(repository, facts)
            verdict = merge_decision(facts)
        if not verdict.ready:
            return await self._refused_merge(ticket_id, facts, pull, verdict)
        if not by:
            await self._check_automatic_policy(ticket_id, pull.shipped_head)
        return await self._submit_merge(pull, facts, verdict, by)

    async def _complete(self, request: MergeRequest) -> tuple[str, str | None]:
        """Return the host name and any refusal that requires reconciliation."""
        remote = await self._cloud_repo(request.repository)
        if remote is None:
            root = await self._ports.places.root(request.repository)
            try:
                answer = await self._gh.complete(root, request)
            except UnavailableError as error:
                return "GitHub", str(error)
            if not answer.ok or "was already merged" in answer.stderr.lower():
                return "GitHub", answer.reason
            return "GitHub", None
        number = remote.review_number(request.url)
        if number is None or remote.host != GitHost.GITLAB:
            raise NotReadyError("exact-head completion is unavailable for this review")
        async with cloud_reviews(remote) as reviews:
            if not isinstance(reviews, GitLabReviews):
                raise NotReadyError("the repository provider changed before completion")
            try:
                result = (await reviews.merge_review(number, request.head)).reading
            except (UnavailableError, ConflictError) as error:
                return "GitLab", str(error)
        if (result.state, result.head, result.base) != ("merged", request.head, request.target):
            return "GitLab", "merge is awaiting confirmation"
        return "GitLab", None

    async def _submit_merge(
        self, pull: PullView, facts: MergeFacts, verdict: MergeVerdict, by: str
    ) -> Merged:
        ticket_id = pull.ticket_id
        await self._record(
            self._event(
                ticket_id,
                "merge_started",
                url=pull.url,
                head=pull.shipped_head,
                to_base=facts.default_branch,
                by=by,
            )
        )
        assert verdict.request is not None  # noqa: S101  # the ready verdict carries the approved head
        host, reason = await self._complete(verdict.request)
        if reason is not None:
            try:
                confirmed = await self._merged_meanwhile(pull, facts.default_branch)
            except DatabaseBusyError, DatabaseUnavailableError:
                raise
            except UnavailableError:
                confirmed = False
            if confirmed:
                return Merged(url=pull.url, head=pull.shipped_head)
            count = attempts(facts.events, "merge_failed", pull.shipped_head, url=pull.url)
            await self._record(
                self._event(
                    ticket_id,
                    "merge_failed",
                    url=pull.url,
                    head=pull.shipped_head,
                    reason=reason,
                    by=by,
                    to_base=facts.default_branch,
                    retry_at=next_retry(count, reason, self._clock()),
                )
            )
            raise MergeRefusedError(f"{host} refused the merge: {reason}")
        return await self._done(ticket_id, pull, by)

    async def _recover_live_merge(self, facts: MergeFacts, pull: PullView) -> bool:
        """A fresh terminal result can reconcile an attempt before its next scheduled refresh."""
        if facts.live is None or facts.live.state.lower() != "merged":
            return False
        if not any(
            (event.kind, event.url, event.head, event.to_base)
            == ("merge_started", pull.url, pull.shipped_head, facts.default_branch)
            for event in facts.events
        ):
            return False
        return await self._merged_meanwhile(pull, facts.default_branch)

    async def _merged_meanwhile(self, pull: PullView, base: str) -> bool:
        read = await self._read_pull(pull.ticket_id, pull.repository, pull.url)
        if read is None or (read.state, read.head, read.base) != (
            "merged",
            pull.shipped_head,
            base,
        ):
            return False
        if not any(
            (e.kind, e.url, e.head) == ("merged_pull_request", pull.url, pull.shipped_head)
            for e in await self._events_of(pull.ticket_id)
        ):
            return False
        await self._finish_merged(read)
        return True

    async def _done(self, ticket_id: str, pull: PullView, by: str) -> Merged:
        url, head = pull.url, pull.shipped_head
        await self._record(self._event(ticket_id, "merged_pull_request", url=url, head=head, by=by))
        await self._finish_merged(pull)
        return Merged(url=url, head=head)

    async def _finish_merged(self, pull: PullView) -> None:
        """Replay idempotent ticket and checkout effects of a confirmed merge."""
        ticket_id = pull.ticket_id
        self._owner_holds.pop(ticket_id, None)
        try:
            await self._ports.tickets.record_pull(ticket_id, pull.url, "merged")
            await self._ports.tickets.record_merged(ticket_id)
            await self._ports.git.catch_up(pull.repository)
        except (CodeFactoryError, OSError) as error:
            logger.warning(
                "delivery: local effects of %s's merge remain pending: %s", ticket_id, error
            )
            return
        async with self._uow() as session:
            await DeliveryRepository(session).finalize_merge(pull)

    async def _finish_pending_merges(self) -> None:
        async with self._uow() as session:
            pulls = await DeliveryRepository(session).pending_merges()
        for pull in pulls:
            with delivery_attempt("finalize", pull.repository, pull.ticket_id):
                await self._finalize_pending(pull)

    async def _finalize_pending(self, pull: PullView) -> None:
        async with self._exclusive(f"ticket/{pull.ticket_id}"):
            async with self._uow() as session:
                claimed = await DeliveryRepository(session).claim_poll(
                    f"merge-finalize:{pull.ticket_id}:{pull.url}", self._clock()
                )
            if claimed:
                await self._finish_merged(pull)

    async def merge_finished(self) -> list[str]:
        """Merge every open pull request whose repository does not wait for the owner."""
        await self._finish_pending_merges()
        merged: list[str] = []
        pulls = await self._open_pulls()
        open_ids = {pull.ticket_id for pull in pulls}
        self._owner_holds = {i: held for i, held in self._owner_holds.items() if i in open_ids}
        for pull in pulls:
            try:
                with delivery_attempt("merge", pull.repository, pull.ticket_id):
                    switches = await self._ports.places.switches(pull.repository)
                    if switches.merge_waits or not pull.shipped_head:
                        continue
                    await self.merge(pull.ticket_id)
                    merged.append(pull.ticket_id)
            except (NotReadyError, MergeRefusedError, NotFoundError) as refused:
                logger.debug("delivery: %s not merged: %s", pull.ticket_id, refused)
        return merged
