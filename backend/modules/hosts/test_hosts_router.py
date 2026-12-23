from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import HTTPException
from pytest_mock import MockerFixture
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from backend.modules.hosts.hosts_model import HostsModel
from backend.modules.hosts.hosts_router import create, update
from backend.modules.hosts.hosts_schemas import HostCreate, HostUpdate

module_path = "backend.modules.hosts.hosts_router"


def _fields(name: str) -> dict:
    return {
        "name": name,
        "enabled": False,
        "prune": False,
        "prune_all": False,
        "url": "http://example",
        "ssl": False,
        "timeout": 5,
        "container_hc_timeout": 60,
    }


@pytest_asyncio.fixture
async def session(tmp_path, mocker: MockerFixture):
    mocker.patch(f"{module_path}.validate_agent_url_against_ssrf", AsyncMock())
    mocker.patch(f"{module_path}.AgentClientManager.remove_client", AsyncMock())
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(HostsModel.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        session.add_all(
            [HostsModel(id=1, **_fields("one")), HostsModel(id=2, **_fields("two"))]
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_taken_host_name_is_rejected(session: AsyncSession):
    with pytest.raises(HTTPException) as created:
        await create(HostCreate(**_fields("one")), session)
    with pytest.raises(HTTPException) as renamed:
        await update(2, HostUpdate(**_fields("one")), session)

    for error in (created, renamed):
        assert error.value.status_code == 400
        assert error.value.detail == "Host name is already taken"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["two", "three"])
async def test_host_update_accepts_own_or_free_name(session: AsyncSession, name: str):
    result = await update(2, HostUpdate(**_fields(name)), session)

    assert result.name == name
