"""Named installations register their state folder before starting background work."""

from pathlib import Path

import pytest

from code_factory.platform.config import Settings
from code_factory.platform.db import UnitOfWork
from code_factory.platform.db.installations import check_installation
from code_factory.platform.errors import SettingsError


async def test_named_installation_requires_its_original_local_state(
    settings: Settings, uow: UnitOfWork, tmp_path: Path
) -> None:
    local = settings.model_copy(update={"state_dir": tmp_path / "alice"})
    alice = local.model_copy(update={"factory_id": "alice"})
    bob = alice.model_copy(update={"factory_id": "bob", "state_dir": tmp_path / "bob"})
    await check_installation(local, uow)
    assert not local.state_dir.exists()
    await check_installation(alice, uow)
    await check_installation(alice, uow)
    await check_installation(bob, uow)
    with pytest.raises(SettingsError, match="set CODE_FACTORY_FACTORY_ID"):
        await check_installation(local, uow)
    duplicate = bob.model_copy(update={"factory_id": "alice"})
    renamed = alice.model_copy(update={"factory_id": "renamed"})
    with pytest.raises(SettingsError, match="different state folder"):
        await check_installation(duplicate, uow)
    with pytest.raises(SettingsError, match="another Factory name"):
        await check_installation(renamed, uow)


async def test_damaged_identity_prevents_registration(
    settings: Settings, uow: UnitOfWork, tmp_path: Path
) -> None:
    factory = settings.model_copy(update={"factory_id": "alice", "state_dir": tmp_path})
    identity = tmp_path / "installation-id"
    identity.write_text("damaged", encoding="ascii")
    with pytest.raises(SettingsError, match="invalid Factory identity"):
        await check_installation(factory, uow)
    assert identity.read_text(encoding="ascii") == "damaged"
