from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pytest_mock import MockerFixture
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from backend.app import app
from backend.modules.auth.auth_util import is_authorized_req
from backend.modules.settings.settings_constants import TEST_NOTIFICATION_RESULTS
from backend.modules.settings.settings_enum import ESettingKey
from backend.modules.settings.settings_model import SettingModel
from backend.modules.settings.settings_router import change_system_settings
from backend.modules.settings.settings_schemas import SettingsPatchRequestItem
from backend.modules.settings.settings_storage import SettingsStorage

base_module = "backend.modules.settings.settings_router"

client = TestClient(app)


async def override_is_authorized_req():
    return True


app.dependency_overrides[is_authorized_req] = override_is_authorized_req


def _body(urls: str = "https://example.com/hook") -> dict[str, str]:
    return {
        "title_template": "title",
        "body_template": "body",
        "urls": urls,
    }


@pytest.mark.parametrize("urls", ["", "  \n  "])
def test_test_notification_requires_urls(urls: str):
    response = client.post("/settings/test_notification", json=_body(urls))

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Failed to send notification. URLs is undefined."
    )


@pytest.mark.asyncio
async def test_test_notification_sends_sample_results(mocker: MockerFixture):
    send = mocker.patch(
        f"{base_module}.send_job_notification",
        new_callable=AsyncMock,
    )
    mocker.patch(
        f"{base_module}.validate_notification_urls_against_ssrf",
        new_callable=AsyncMock,
    )

    response = client.post("/settings/test_notification", json=_body())

    assert response.status_code == 200
    send.assert_awaited_once_with(
        TEST_NOTIFICATION_RESULTS,
        title_template="title",
        body_template="body",
        urls="https://example.com/hook",
    )


def test_settings_patch_health_monitor_cron_valid():
    item = SettingsPatchRequestItem(
        key=ESettingKey.HEALTH_MONITOR_CRON_EXPR,
        value="*/5 * * * *",
    )
    assert item.value == "*/5 * * * *"


def test_settings_patch_health_monitor_cron_invalid():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _ = SettingsPatchRequestItem(
            key=ESettingKey.HEALTH_MONITOR_CRON_EXPR,
            value="invalid-cron",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bad_item", "status_code"),
    [
        ({"key": "MISSING", "value": "x"}, 404),
        ({"key": "UPDATE_ONLY_RUNNING", "value": "x"}, 400),
    ],
)
async def test_rejected_change_applies_no_settings(
    tmp_path, mocker: MockerFixture, bad_item: dict[str, str], status_code: int
):
    """An early valid item must not reach the in-memory settings."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(SettingModel.metadata.create_all)
    mocker.patch.dict(
        SettingsStorage._VALUES, {ESettingKey.CHECK_CRONTAB_EXPR: "0 1 * * *"}
    )
    schedule_job = mocker.patch(f"{base_module}.CronManager.schedule_job")

    async with AsyncSession(engine) as session:
        session.add_all(
            [
                SettingModel(
                    key=ESettingKey.CHECK_CRONTAB_EXPR,
                    value="0 1 * * *",
                    value_type="str",
                ),
                SettingModel(
                    key=ESettingKey.UPDATE_ONLY_RUNNING,
                    value="True",
                    value_type="bool",
                ),
            ]
        )
        await session.commit()

        with pytest.raises(HTTPException) as error:
            await change_system_settings(
                [
                    SettingsPatchRequestItem(
                        key=ESettingKey.CHECK_CRONTAB_EXPR, value="0 2 * * *"
                    ),
                    SettingsPatchRequestItem.model_validate(bad_item),
                ],
                session,
            )

    await engine.dispose()
    assert error.value.status_code == status_code
    assert SettingsStorage.get(ESettingKey.CHECK_CRONTAB_EXPR) == "0 1 * * *"
    schedule_job.assert_not_called()
