"""Small shared primitives for local spaces. No dependency on either application."""
from datetime import datetime
import os
import tempfile


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def atomic(path, body):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def text_field(obj, key, *, optional=False):
    value = obj.get(key, "")
    require(isinstance(value, str) and "\x00" not in value and (optional or value.strip()),
            f"请检查 {key} 内容")
    return value.strip()
