"""Atlassian preferences per local Factory profile."""

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from code_factory.delivery.tables import AtlassianSiteRow


async def atlassian_site(session: AsyncSession, profile: str) -> str:
    """Return the profile's site, or an empty hostname before setup."""
    row = await session.get(AtlassianSiteRow, profile)
    return row.hostname if row else ""


async def save_atlassian_site(session: AsyncSession, profile: str, hostname: str) -> None:
    """Replace this profile's site in one statement."""
    statement = pg_insert(AtlassianSiteRow).values(profile=profile, hostname=hostname)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[AtlassianSiteRow.profile], set_={"hostname": hostname}
        )
    )
