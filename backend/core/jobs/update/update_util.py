import logging

from sqlalchemy import select

from backend.core.agent_client import AgentClient
from backend.core.jobs.jobs_results import ContainerJobResult
from backend.db.session import async_session_maker
from backend.modules.containers.containers_model import (
    ContainersModel,
)
from backend.modules.hosts.hosts_model import HostsModel
from backend.util.now import now
from shared.runtime.runtime_models import (
    ContainerInspectResult,
)
from shared.schemas.network_schemas import NetworkDisconnectBodySchema

logger = logging.getLogger("update_util")


async def update_containers_data_after_execution(
    host_id: int,
    items: list[ContainerJobResult] | None,
) -> None:
    """Update containers in db after update process"""
    if not items:
        return
    valid_items = [item for item in items if item.result]
    if not valid_items:
        return
    _now = now()

    async with async_session_maker() as session:
        container_names = [item.container.name for item in valid_items]
        containers = await session.scalars(
            select(ContainersModel).where(
                ContainersModel.host_id == host_id,
                ContainersModel.name.in_(container_names),
            )
        )

        containers_map = {c.name: c for c in containers}

        for item in valid_items:
            if container := containers_map.get(str(item.container.name), None):
                if item.result == "updated":
                    container.update_available = False
                    container.updated_at = _now
                    container.local_digests = item.remote_digests
                    container.held_digests = None
                    # Keep the last stored identity when this update
                    # carried none, rather than dropping a usable pin.
                    if (
                        item.previous_image_digests
                        or item.previous_image_tags
                        or item.previous_image_version
                    ):
                        container.previous_image_digests = item.previous_image_digests
                        container.previous_image_tags = item.previous_image_tags
                        container.previous_image_version = item.previous_image_version

        await session.commit()


async def update_containers_data_after_rollback(
    host_id: int,
    items: list[ContainerJobResult],
) -> None:
    """
    Record successful manual rollbacks. The replaced image is held back from
    scheduled updates, and the used previous image is no longer offered.
    """
    replaced = {
        str(item.container.name): (item.local_image, item.remote_image)
        for item in items
        if item.result == "rolled_back"
    }
    if not replaced:
        return
    async with async_session_maker() as session:
        rows = await session.scalars(
            select(ContainersModel).where(
                ContainersModel.host_id == host_id,
                ContainersModel.name.in_(replaced),
            )
        )
        for row in rows:
            bad_image, image = replaced[row.name]
            row.held_digests = list((bad_image and bad_image.repo_digests) or [])
            row.local_digests = list((image and image.repo_digests) or [])
            # The tag still serves the newer image
            row.update_available = True
            row.updated_at = now()
            row.previous_image_digests = None
            row.previous_image_tags = None
            row.previous_image_version = None
        await session.commit()


def is_update_held(container: ContainersModel) -> bool:
    """Whether the available image is one that a rollback replaced."""
    if container.held_digests is None:
        return False
    held = {digest.split("@")[-1] for digest in container.held_digests}
    remote = {digest.split("@")[-1] for digest in container.remote_digests or []}
    # Without both sides the images cannot be told apart, so keep waiting
    return not held or not remote or bool(held & remote)


async def disconnect_all_networks(
    client: AgentClient,
    container: ContainerInspectResult,
    force: bool,
) -> None:
    """
    Explicitly disconnects a container from all its networks.
    Prevents 'endpoint already exists' errors during recreation.
    https://github.com/Quenary/tugtainer/issues/119
    """
    if (
        not container.name
        or not container.network_settings
        or not container.network_settings.networks
    ):
        return

    for network in container.network_settings.networks:
        try:
            logger.info(f"Disconnecting {container.name} from network {network}")
            await client.network.disconnect(
                NetworkDisconnectBodySchema(
                    network=network,
                    container=container.name,
                    force=force,
                )
            )
        except Exception as e:
            logger.warning(
                f"Failed to disconnect {container.name} from network {network}: {e}"
            )


def get_dependencies(container: ContainerInspectResult, label: str) -> set[str]:
    """Get list of dependencies from label"""
    labels: dict[str, str] = (
        container.config.labels if container.config and container.config.labels else {}
    )

    # E.g. "service1:condition:value,service2:condition:value"
    # Or "containername1, containername2" for custom label
    depends_on_label: str = labels.get(label, "")

    dependencies: set[str] = set()

    if not depends_on_label:
        return dependencies

    for dep in depends_on_label.split(","):
        parts = dep.strip().split(":")  # first part is service name
        if parts:
            name = parts[0].strip()
            if name:
                dependencies.add(name)

    return dependencies


def get_compose_id(c: ContainerInspectResult) -> str | None:
    """
    Combine labels to get unique id for a compose project
    """
    labels = c.config.labels if c.config and c.config.labels else {}
    proj = labels.get("com.docker.compose.project", "")
    fil = labels.get("com.docker.compose.project.config_files", "")
    if proj or fil:
        return f"{proj}:{fil}"
    return None


def get_container_healthcheck_timeout(
    host: HostsModel, container: ContainersModel | None
) -> int:
    """Get the effective healthcheck timeout for a container."""
    if container and container.healthcheck_timeout is not None:
        return container.healthcheck_timeout
    return host.container_hc_timeout
