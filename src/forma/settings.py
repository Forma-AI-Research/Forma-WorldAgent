"""Small, explicit configuration surface for controllers and workers."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
MODEL_VARS = {"FORMA_API_KEY", "FORMA_API_KEY_FILE", "FORMA_API_BASE", "FORMA_MODEL",
              "FORMA_RESPONSE_MODEL", "FORMA_API_AUTH", "FORMA_TLS_PORT"}
RENDER_VARS = {"FORMA_RENDER_HOST", "FORMA_RENDER_ROOT", "FORMA_RENDER_DEVICE",
               "FORMA_MIN_FREE_MIB", "FORMA_GPU_INDEX"}
ISAAC_VARS = {"FORMA_ISAAC_PYTHON", "FORMA_ISAAC_HOSTS", "FORMA_ISAAC_IMAGE",
              "FORMA_ISAAC_GPU", "FORMA_GPU_INDEX"}
SSH_ALIAS = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")


def load_env(names, root=ROOT):
    """Read literal values only. No shell expansion, command substitution or logging."""
    path = root / ".env"
    if not path.exists():
        return
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Expected a private .env file (chmod 600 .env)")
    for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or key not in MODEL_VARS | RENDER_VARS | ISAAC_VARS:
            raise ValueError(f"Unknown setting on .env line {i}")
        if key in names and value:
            os.environ.setdefault(key, value)


def model_settings():
    endpoint = urlsplit(os.getenv("FORMA_API_BASE", "https://api.openai.com/v1"))
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
            or endpoint.password is not None or endpoint.query or endpoint.fragment
            or not re.fullmatch(r"/[a-zA-Z0-9_/.-]+", endpoint.path)):
        raise ValueError("FORMA_API_BASE must be an HTTPS v1 base URL without credentials")
    model = os.getenv("FORMA_MODEL", "unconfigured")
    response = os.getenv("FORMA_RESPONSE_MODEL", model)
    if not all(re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", m) for m in (model, response)):
        raise ValueError("Invalid deployment or model identifier")
    auth = os.getenv("FORMA_API_AUTH", "bearer")
    if auth not in ("api-key", "bearer"):
        raise ValueError("Expected api-key or bearer authentication")
    return endpoint, model, response, auth


def credential():
    value = os.getenv("FORMA_API_KEY", "").strip()
    file = os.getenv("FORMA_API_KEY_FILE")
    if file:
        if value:
            raise ValueError("Set only one model credential source")
        path = Path(file).expanduser()
        if not path.is_absolute() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError("Use an absolute path to a private, single-line key file (mode 600)")
        value = path.read_text(encoding="utf-8-sig").strip()
    if not value or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value):
        raise ValueError("Set FORMA_API_KEY_FILE or FORMA_API_KEY")
    return value


def render_settings():
    host = os.getenv("FORMA_RENDER_HOST", "")
    remote_root = os.getenv("FORMA_RENDER_ROOT", "")
    if host and (not SSH_ALIAS.fullmatch(host) or not re.fullmatch(r"/[A-Za-z0-9_.\-/]+", remote_root)):
        raise ValueError("Set a render SSH alias and an absolute FORMA_RENDER_ROOT")
    if remote_root and not host:
        raise ValueError("Missing FORMA_RENDER_HOST")
    device = os.getenv("FORMA_RENDER_DEVICE", "cuda")
    gpu = os.getenv("FORMA_GPU_INDEX", "0")
    minimum = int(os.getenv("FORMA_MIN_FREE_MIB", "4096"))
    if device not in ("cuda", "cpu", "auto") or not re.fullmatch(r"[0-9]+", gpu) or minimum < 1:
        raise ValueError("Invalid Cycles configuration")
    return dict(backend="ssh" if host else "local", device=device, gpu=int(gpu), minimum=minimum)
