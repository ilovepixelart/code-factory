"""Collect the build clone before handing the final commit to checks."""

import logging
from pathlib import Path

from code_factory.platform.errors import CodeFactoryError
from code_factory.platform.text import masked
from code_factory.runs.models import BUILD_UNVERIFIED_CODE, Run
from code_factory.runs.ports import Tree
from code_factory.runs.service.reading import Reading

logger = logging.getLogger(__name__)


def tree_of(run: Run) -> Tree:
    """The recorded clone of this run."""
    path = Path(run.worktree)
    return Tree(name=path.name, path=path, branch=run.branch)


class BuildCollection(Reading):
    """Gather only verified commits, retaining an explanation for refused work."""

    async def _formatted_exit(self, run: Run, code: int, halted: str) -> tuple[int, str]:
        if code or halted or run.stage != "build" or run.attempt:
            return code, halted
        try:
            await self._ports.flow.format_build(
                run.repository, Path(run.worktree).name, run.branch, run.head
            )
        except (CodeFactoryError, OSError) as error:
            return BUILD_UNVERIFIED_CODE, masked(str(error))
        return code, halted

    async def _build_changed(self, run: Run, head: str) -> bool:
        trees = self._ports.trees
        try:
            before = await trees.tree_id(run.repository, run.head)
            after = await trees.tree_id(run.repository, head)
        except CodeFactoryError:
            logger.warning("the changes of build %s could not be verified", run.id, exc_info=True)
            return False
        return bool(before and after and before != after)

    async def _tree_facts(self, run: Run) -> tuple[list[str] | None, bool]:
        """The commits the run made and whether it left changes; unknown when git cannot say.

        The tree may be redirected, or hold commits the main checkout does not have yet: the run
        still ends, with its commits not recorded.
        """
        trees, tree = self._ports.trees, tree_of(run)
        try:
            head = await trees.head(tree) if run.head else ""
            commits = (
                []
                if head in {"", run.head}
                else await trees.commits(run.repository, run.head, head)
            )
            return commits, await trees.uncommitted(run.repository, tree)
        except CodeFactoryError:
            logger.warning("the tree of run %s could not be read when it ended", run.id)
            return None, False

    async def _fetched_back(self, run: Run) -> str:
        """Why the run's branch was not fetched back, empty when it was; repeating it is safe.

        A tree that cannot be read is told as a refusal: it must not keep the run from settling.
        """
        try:
            return await self._ports.trees.fetch_back(run.repository, tree_of(run))
        except CodeFactoryError as error:
            logger.warning("the branch of run %s could not be fetched back", run.id, exc_info=True)
            return str(error)
