import asyncio
import logging
from typing import cast

from cachetools import TTLCache
from cachetools_async import cached as cached_async
from fastapi import APIRouter, Depends, HTTPException, Request
from packaging import version
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import Config
from backend.core.agent_client import AgentClientManager
from backend.core.container_util.container_labels import exclude_hidden_containers
from backend.core.cron_manager import CronManager
from backend.db.session import get_async_session
from backend.enums.cron_jobs_enum import ECronJob
from backend.modules.auth.auth_util import is_authorized_req
from backend.modules.containers.containers_model import (
    ContainersModel,
)
from backend.modules.hosts.hosts_model import HostsModel
from backend.modules.hosts.hosts_schemas import HostSummary
from backend.modules.public.public_util import fetch_latest_release, get_host_summary
from backend.modules.services.services_util import get_host_services
from shared.schemas.container_schemas import (
    GetContainerListBodySchema,
)

from .public_schemas import (
    IsUpdateAvailableResponseBodySchema,
    TotalUpdateCountResponseBodySchema,
    VersionResponseBody,
)

public_router = APIRouter(tags=["public"], prefix="/public")


@public_router.get("/version", response_model=VersionResponseBody)
def get_version():
    try:
        with open("/app/version") as file:
            return {"image_version": file.readline().strip()}
    except FileNotFoundError as e:
        raise HTTPException(404, "Version file not found") from e


@public_router.get("/health")
async def health(session: AsyncSession = Depends(get_async_session)):
    try:
        await session.execute(text("SELECT 1"))
    except Exception as e:
        raise HTTPException(503, f"Database error {e}") from e
    cron_jobs = CronManager.get_jobs()
    jobs_keys = list(ECronJob)
    for job_key in jobs_keys:
        if job_key not in cron_jobs:
            raise HTTPException(500, f"Cron job '{job_key}' not running")
    return "OK"


@public_router.get(
    path="/summary",
    description="Get summary statistics for all hosts",
    response_model=list[HostSummary],
)
async def get_summary(
    request: Request,
    session: AsyncSession = Depends(get_async_session),
) -> list[HostSummary]:
    try:
        await is_authorized_req(request)
    except Exception:
        if not Config.ENABLE_PUBLIC_API:
            raise HTTPException(403, "Public api disabled") from None

    hosts = (await session.execute(select(HostsModel))).scalars().all()

    return await asyncio.gather(*(get_host_summary(host, session) for host in hosts))


@public_router.get(
    "/update_count",
    description="Get total number of containers and Swarm services with available updates",
    response_model=TotalUpdateCountResponseBodySchema,
)
async def get_update_count(
    request: Request,
    session: AsyncSession = Depends(get_async_session),
) -> TotalUpdateCountResponseBodySchema:
    try:
        await is_authorized_req(request)
    except Exception:
        if not Config.ENABLE_PUBLIC_API:
            raise HTTPException(403, "Public api disabled") from None

    stmt = select(HostsModel).where(HostsModel.enabled)
    result = await session.execute(stmt)
    hosts = result.scalars().all()

    total_updates = 0
    # Managers of one cluster report the same services
    services: set[tuple[str | int, str]] = set()
    for host in hosts:
        try:
            client = AgentClientManager.get_host_client(host)
            containers = exclude_hidden_containers(
                await client.container.list(GetContainerListBodySchema(all=True))
            )
        except Exception:
            logging.exception(f"Failed to get update count for host {host.id}")
            continue
        db_result = await session.execute(
            select(ContainersModel).where(ContainersModel.host_id == host.id)
        )
        containers_db = db_result.scalars().all()
        containers_db_map = {item.name: item for item in containers_db}

        for container in containers:
            db_item = containers_db_map.get(cast(str, container.name))
            if db_item and db_item.update_available:
                total_updates += 1

        if not host.is_swarm:
            continue
        try:
            active = {s.name for s in await client.service.list()}
        except Exception:
            logging.exception(f"Failed to get service update count for host {host.id}")
            continue
        services |= {
            (host.swarm_cluster_id or host.id, item.name)
            for item in await get_host_services(session, host.id)
            if item.update_available and item.name in active
        }

    total_updates += len(services)
    return TotalUpdateCountResponseBodySchema.model_validate(
        {"total_updates": total_updates}
    )


@public_router.get(
    "/is_update_available",
    description="Is update of the Tugtainer available",
    response_model=IsUpdateAvailableResponseBodySchema,
)
@cached_async(cache=TTLCache(maxsize=1, ttl=3600))
async def is_update_available():
    try:
        with open("/app/version") as file:
            local_version = file.readline().strip()
    except FileNotFoundError as e:
        raise HTTPException(404, "Version file not found") from e
    try:
        data = await fetch_latest_release()
        remote_version = data.get("tag_name", "")
        release_url = data.get("html_url", "")
    except Exception as e:
        message = "Failed to fetch latest release"
        logging.exception(message)
        raise HTTPException(500, message) from e
    try:
        is_available = version.parse(remote_version) > version.parse(local_version)
    except version.InvalidVersion as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    return {
        "is_available": is_available,
        "release_url": release_url,
    }
