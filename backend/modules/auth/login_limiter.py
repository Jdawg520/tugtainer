from typing import Final

from cachetools import TTLCache
from fastapi import HTTPException, Request, status

from backend.const import LOGIN_LOCKOUT_SEC, LOGIN_MAX_FAILURES


class LoginLimiter:
    """
    Counts failed password logins per client address, in memory.

    A failure restarts the lockout period of its address. A rejected attempt
    does not, so an address is always released after the period.
    """

    def __init__(self) -> None:
        self._failures: Final[TTLCache[str, int]] = TTLCache(
            maxsize=4096, ttl=LOGIN_LOCKOUT_SEC
        )

    @staticmethod
    def _key(request: Request) -> str:
        # The bundled nginx overwrites X-Real-IP with the address of its peer.
        # X-Forwarded-For keeps values sent by the client, so it is not used.
        address = request.headers.get("x-real-ip")
        if address:
            return address
        return request.client.host if request.client else ""

    def raise_if_locked(self, request: Request) -> None:
        if self._failures.get(self._key(request), 0) >= LOGIN_MAX_FAILURES:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Too many failed attempts. Try again in {LOGIN_LOCKOUT_SEC} seconds.",
                headers={"Retry-After": str(LOGIN_LOCKOUT_SEC)},
            )

    def add_failure(self, request: Request) -> None:
        key = self._key(request)
        self._failures[key] = self._failures.get(key, 0) + 1

    def reset(self, request: Request) -> None:
        self._failures.pop(self._key(request), None)
