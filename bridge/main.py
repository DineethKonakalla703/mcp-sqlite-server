"""FastAPI Bridge Application connecting Web Clients to the stdio MCP Server.

Trust boundary: Intended for single-user local execution. Application-level
CORS, input bounds, and write confirmation gates protect Web UI and REST routes.
"""

import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from bridge.config import CORS_ORIGINS, DEBUG, HOST, PORT, PROJECT_ROOT
from bridge.mcp_client import mcp_manager
from bridge.routes import approvals, chat, database, inspector, system, tools

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("mcp_bridge")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage the lifecycle of the stdio MCP Server child process."""
    logger.info("Initializing MCP Server Playground FastAPI Bridge...")
    try:
        await mcp_manager.start()
        logger.info("Connected to MCP Server subprocess over stdio.")
    except Exception as exc:
        logger.error(f"Failed to connect to MCP Server on startup: {exc}")

    yield

    logger.info("Shutting down MCP Server Playground Bridge...")
    await mcp_manager.stop()
    logger.info("MCP Server subprocess terminated cleanly.")


app = FastAPI(
    title="MCP Server Playground – AI Agent Tool Execution Platform",
    description="Bridge connecting Web UI clients to the Python stdio MCP Server.",
    version="1.1.0",
    lifespan=lifespan,
)

# Restrict CORS to explicit allowed origins (configurable via CORS_ORIGINS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Session-Id", "Authorization"],
)

# Register API Route Blueprints
app.include_router(tools.router)
app.include_router(chat.router)
app.include_router(approvals.router)
app.include_router(inspector.router)
app.include_router(database.router)
app.include_router(system.router)


# Serve built frontend static assets if available
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        # Guard against path traversal outside FRONTEND_DIST
        resolved = (FRONTEND_DIST / full_path).resolve()
        if resolved.is_file() and FRONTEND_DIST.resolve() in resolved.parents:
            return FileResponse(resolved)
        return FileResponse(FRONTEND_DIST / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("bridge.main:app", host=HOST, port=PORT, reload=DEBUG)
