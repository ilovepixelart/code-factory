"""A pasted Git token never becomes a command argument."""

from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr

from code_factory.agents.adapters import credentials
from code_factory.platform.errors import UnavailableError

ACCOUNT = "CF_GIT_PROVIDER_FIXTURE"


async def test_linux_credential_write_uses_only_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(credentials, "_MACOS", False)
    child = Mock(returncode=0, communicate=AsyncMock(), wait=AsyncMock())
    start = AsyncMock(return_value=child)
    monkeypatch.setattr(credentials.asyncio, "create_subprocess_exec", start)
    store = credentials.CredentialStore(program=Path("/fixture/secret-tool"))
    await store.store_pasted(ACCOUNT, SecretStr("fixture-only"))
    assert "fixture-only" not in str(start.call_args)
    child.communicate.assert_awaited_once_with(b"fixture-only")
    child.returncode = 1
    with pytest.raises(UnavailableError, match="credential store"):
        await store.store_pasted(ACCOUNT, SecretStr("fixture-only"))


async def test_keychain_uses_native_call_and_reports_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(credentials, "_MACOS", True)
    native = Mock(return_value=True)
    monkeypatch.setattr(credentials, "_keychain_add", native)
    store = credentials.CredentialStore()
    await store.store_pasted(ACCOUNT, SecretStr("fixture-only"))
    native.assert_called_once_with(ACCOUNT.encode(), b"fixture-only")
    native.return_value = False
    with pytest.raises(UnavailableError, match="credential store"):
        await store.store_pasted(ACCOUNT, SecretStr("fixture-only"))
