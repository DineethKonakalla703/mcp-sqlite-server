"""Configuration for MCP Server Playground FastAPI Bridge."""

import os
import secrets
import sys
from pathlib import Path
from typing import Dict, List
from urllib.parse import urlparse
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

BRIDGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BRIDGE_DIR.parent
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_PATH = DEFAULT_DB = DATA_DIR / "tasks.db"

# Server configuration (loopback default for local single-user security)
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

# Configurable CORS & Host allowlists
_default_origins = (
    "http://localhost:3000,http://127.0.0.1:3000,"
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://127.0.0.1:8000,http://localhost:8000"
)
_default_hosts = "127.0.0.1,localhost,[::1]"


def parse_cors_origins(raw: str) -> List[str]:
    """Parse comma-separated CORS origins, rejecting wildcard '*' for safety."""
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or ["http://127.0.0.1:8000", "http://localhost:8000"]


def parse_allowed_hosts(raw: str) -> List[str]:
    """Parse comma-separated allowed Host headers, rejecting '*'."""
    hosts = [h.strip().lower() for h in raw.split(",") if h.strip() and h.strip() != "*"]
    return hosts or ["127.0.0.1", "localhost", "[::1]"]


def parse_csv_hosts(raw: str) -> List[str]:
    """Parse comma-separated hostnames cleanly."""
    return [h.strip().lower() for h in raw.split(",") if h.strip()]


CORS_ORIGINS = parse_cors_origins(os.getenv("CORS_ORIGINS", _default_origins))
ALLOWED_HOSTS = parse_allowed_hosts(os.getenv("ALLOWED_HOSTS", _default_hosts))

# Local application security secrets & flags
APP_SESSION_SECRET = (
    os.getenv("APP_SESSION_SECRET", "").strip().encode("utf-8")
    or secrets.token_bytes(32)
)
# Ephemeral strong token generated if MCP_ADMIN_TOKEN is not explicitly set
MCP_ADMIN_TOKEN = os.getenv("MCP_ADMIN_TOKEN", "").strip() or secrets.token_urlsafe(24)
# Safe default: demo database reset disabled unless explicitly enabled
ALLOW_DEMO_RESET = os.getenv("ALLOW_DEMO_RESET", "false").lower() == "true"

# MCP Server Executable details
MCP_SERVER_SCRIPT = PROJECT_ROOT / "server.py"
MCP_PYTHON_EXE = os.getenv("MCP_PYTHON_EXE", sys.executable)
_env_db_path = os.getenv("DB_PATH")
if _env_db_path:
    _p = Path(_env_db_path)
    DB_PATH = _p if _p.is_absolute() else PROJECT_ROOT / _p
else:
    DB_PATH = DEFAULT_DB_PATH

# Provider-specific defaults (prevents cross-provider base_url/model bleed)
PROVIDER_DEFAULTS: Dict[str, Dict[str, object]] = {
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "requires_key": True,
        "allowed_hosts": ("api.openai.com",),
    },
    "anthropic": {
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-20250514",
        "requires_key": True,
        "allowed_hosts": ("api.anthropic.com",),
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "requires_key": True,
        "allowed_hosts": ("api.groq.com",),
    },
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.1",
        "requires_key": False,
        "allowed_hosts": ("localhost", "127.0.0.1", "::1"),
    },
    "custom": {
        "base_url": "",
        "model": "",
        "requires_key": False,
        "allowed_hosts": ("localhost", "127.0.0.1", "::1"),
    },
}

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").strip().lower()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_ALLOWED_CUSTOM_HOSTS = parse_csv_hosts(os.getenv("LLM_ALLOWED_CUSTOM_HOSTS", ""))


def extract_origin(url: str) -> str:
    """Return normalized scheme://netloc origin for destination comparison."""
    parsed = urlparse((url or "").strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


# Execution & Security Limits
EXECUTION_HISTORY_LIMIT = int(os.getenv("EXECUTION_HISTORY_LIMIT", "200"))
DEFAULT_EXECUTION_MODE = os.getenv("DEFAULT_EXECUTION_MODE", "offline").strip().lower()
MCP_INIT_TIMEOUT_SECONDS = float(os.getenv("MCP_INIT_TIMEOUT_SECONDS", "15.0"))
MCP_TOOL_TIMEOUT_SECONDS = float(os.getenv("MCP_TOOL_TIMEOUT_SECONDS", "15.0"))
MCP_PING_TIMEOUT_SECONDS = float(os.getenv("MCP_PING_TIMEOUT_SECONDS", "2.0"))
AGENT_REQUEST_TIMEOUT_SECONDS = float(os.getenv("AGENT_REQUEST_TIMEOUT_SECONDS", "60.0"))
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "6"))
AGENT_MAX_TOOL_CALLS_PER_RESPONSE = int(os.getenv("AGENT_MAX_TOOL_CALLS_PER_RESPONSE", "5"))
AGENT_MAX_TOTAL_TOOL_CALLS = int(os.getenv("AGENT_MAX_TOTAL_TOOL_CALLS", "10"))
APPROVAL_TTL_SECONDS = float(os.getenv("APPROVAL_TTL_SECONDS", "300.0"))
MAX_MESSAGE_LENGTH = int(os.getenv("MAX_MESSAGE_LENGTH", "4000"))
