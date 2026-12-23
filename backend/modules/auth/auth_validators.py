import re
from typing import Final

# bcrypt does not accept longer input
PASSWORD_MAX_BYTES: Final = 72


def password_validator(value: str) -> str:
    """Validate password string"""
    if not re.search(r"[A-Z]", value):
        raise ValueError("The password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", value):
        raise ValueError("The password must contain at least one lowercase letter.")
    if not re.search(r"\d", value):
        raise ValueError("The password must contain at least one number.")
    if len(value.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(
            f"The password must not be longer than {PASSWORD_MAX_BYTES} bytes."
        )
    return value
