"""Configuration for MCP Server Playground FastAPI Bridge."""

import os
import sys
from pathlib import Path
from typing import List
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

BRIDGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BRIDGE_DIR.parent
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_PATH = DEFAULT_DB = DATA_DIR / "tasks.db"

# Server configuration
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
DEBUG = os.getenv("DEBUG", "false").lower() == "true"

# Configurable CORS allowed origins (no wildcard credentials)
_default_origins = (
    "http://localhost:3000,http://127.0.0.1:3000,"
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:8000,http://127.0.0.1:8000"
)


def parse_cors_origins(raw: str) -> List[str]:
    """Parse comma-separated CORS origins, rejecting wildcard '*' for safety."""
    origins = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or ["http://127.0.0.1:3000", "http://localhost:3000"]


CORS_ORIGINS = parse_cors_origins(os.getenv("CORS_ORIGINS", _default_origins))

# MCP Server Executable details
MCP_SERVER_SCRIPT = PROJECT_ROOT / "server.py"
MCP_PYTHON_EXE = os.getenv("MCP_PYTHON_EXE", sys.executable)
_env_db_path = os.getenv("DB_PATH")
if _env_db_path:
    _p = Path(_env_db_path)
    DB_PATH = _p if _p.is_absolute() else PROJECT_ROOT / _p
else:
    DB_PATH = DEFAULT_DB_PATH

# LLM Configuration (Mode 1: Live AI)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").lower()  # openai, groq, anthropic, custom
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")

# Execution & Security Limits
EXECUTION_HISTORY_LIMIT = int(os.getenv("EXECUTION_HISTORY_LIMIT", "200"))
DEFAULT_EXECUTION_MODE = os.getenv("DEFAULT_EXECUTION_MODE", "offline")  # "offline" or "live_ai"
MCP_INIT_TIMEOUT_SECONDS = float(os.getenv("MCP_INIT_TIMEOUT_SECONDS", "15.0"))
MCP_TOOL_TIMEOUT_SECONDS = float(os.getenv("MCP_TOOL_TIMEOUT_SECONDS", "15.0"))
AGENT_REQUEST_TIMEOUT_SECONDS = float(os.getenv("AGENT_REQUEST_TIMEOUT_SECONDS", "60.0"))
AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "6"))
APPROVAL_TTL_SECONDS = float(os.getenv("APPROVAL_TTL_SECONDS", "300.0"))
MAX_MESSAGE_LENGTH = int(os.getenv("MAX_MESSAGE_LENGTH", "4000"))
