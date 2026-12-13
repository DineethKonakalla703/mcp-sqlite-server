"""FastAPI Bridge Application connecting Web Clients to the stdio MCP Server.

Trust boundary: Intended for single-user local execution bound to loopback.
Application-level signed session cookies, CSRF validation, admin token auth,
Host/Origin checks, input bounds, and write confirmation gates protect REST
and Web UI routes. Standalone stdio invocation of server.py delegates tool
confirmation to external MCP hosts.
"""

import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import bridge.config as bridge_config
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
    version="1.2.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def validate_host_header(request: Request, call_next):
    """Reject unexpected Host headers to mitigate DNS rebinding and spoofing attacks."""
    raw_host = (request.headers.get("host") or "").strip().lower()
    if raw_host:
        # Handle IPv6 brackets like [::1]:8000 or host:port
        if raw_host.startswith("["):
            host_only = raw_host.split("]", 1)[0] + "]"
        else:
            host_only = raw_host.split(":", 1)[0]

        allowed = set(bridge_config.ALLOWED_HOSTS)
        if os.getenv("PYTEST_CURRENT_TEST"):
            allowed.update({"test", "testserver"})

        if host_only not in allowed:
            return JSONResponse(
                status_code=400,
                content={"detail": f"Invalid Host header '{host_only}'."},
            )
    return await call_next(request)


# Restrict CORS strictly to explicit allowed local origins (never wildcard '*')
app.add_middleware(
    CORSMiddleware,
    allow_origins=bridge_config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "X-Admin-Token", "Authorization"],
)

# Register API Route Blueprints
app.include_router(tools.router)
app.include_router(chat.router)
app.include_router(approvals.router)
app.include_router(inspector.router)
app.include_router(database.router)
app.include_router(system.router)


# Serve built frontend static assets if available
FRONTEND_DIST = bridge_config.PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        resolved = (FRONTEND_DIST / full_path).resolve()
        if resolved.is_file() and FRONTEND_DIST.resolve() in resolved.parents:
            return FileResponse(resolved)
        return FileResponse(FRONTEND_DIST / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("bridge.main:app", host=bridge_config.HOST, port=bridge_config.PORT, reload=bridge_config.DEBUG)
