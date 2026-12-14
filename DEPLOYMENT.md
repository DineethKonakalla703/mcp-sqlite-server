# Deployment & Local Setup Guide
## "MCP Server Playground – AI Agent Tool Execution Platform"

This document provides instructions for local execution, development, containerization, and cloud deployment of the **MCP Server Playground**.

---

## 1. System Architecture Summary

```
Web Browser (React + TypeScript UI)
       |
       | HTTP REST / JSON (Port 8000)
       v
FastAPI Backend Bridge (Python 3.12)
       |
       | Official Python MCP Client (ClientSession)
       | OS Process Pipes: JSON-RPC 2.0 over stdio
       v
Original MCP Server (server.py)
       |
       | Parameterized SQL (PRAGMA foreign_keys = ON)
       v
SQLite Database (data/tasks.db)
```

---

## 2. Local Setup & Quick Start

### Prerequisites
* Python 3.12+
* Node.js 20+ and npm
* Git

### Step 1: Clone and Set Up Virtual Environment
```bash
# Navigate to project directory
cd mcp_server_project

# Create Python virtual environment
python -m venv .venv

# Activate virtual environment
# Windows (cmd):
.venv\Scripts\activate.bat
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# Linux/macOS:
source .venv/bin/activate

# Install backend dependencies
pip install -r requirements.txt
```

### Step 2: Build the Frontend Static Assets
```bash
cd frontend
npm install
npm run build
cd ..
```

### Step 3: Launch the Unified Web Application
```bash
python -m uvicorn bridge.main:app --host 127.0.0.1 --port 8000
```
Open your browser and navigate to:
👉 **`http://127.0.0.1:8000`**

---

## 3. Local Development Mode (Hot-Reloading)

To develop with hot-reloading for both backend and frontend:

### Terminal 1: Backend API Bridge
```bash
.venv\Scripts\python.exe -m uvicorn bridge.main:app --host 127.0.0.1 --port 8000 --reload
```

### Terminal 2: Vite React Frontend (Port 3000)
```bash
cd frontend
npm run dev
```
Open **`http://localhost:3000`** (requests to `/api/*` are automatically proxied to port 8000).

---

## 4. Running Automated Tests

To run the complete test suite (both original MCP server tests and bridge integration tests):
```bash
.venv\Scripts\python.exe -m pytest -v
```

To run with coverage:
```bash
.venv\Scripts\python.exe -m pytest -v --cov=src --cov=server --cov=bridge --cov=config --cov-branch --cov-report=term
```

---

## 5. Docker Deployment

### Run with Docker Compose
```bash
docker compose up --build -d
```
The application will be live at:
👉 **`http://localhost:8000`**

### Build and Run Standalone Docker Image
```bash
docker build -t mcp-playground .
docker run -p 127.0.0.1:8000:8000 -v $(pwd)/data:/app/data mcp-playground
```

---

## 6. Environment Variables Reference

| Variable | Default Value | Description |
| :--- | :--- | :--- |
| `HOST` | `127.0.0.1` (`0.0.0.0` inside Docker container with loopback host port `127.0.0.1:8000:8000`) | Web bind address |
| `PORT` | `8000` | Web port |
| `DB_PATH` | `data/tasks.db` | Path to persistent SQLite database |
| `DEFAULT_EXECUTION_MODE` | `offline` | Default mode: `offline` (rule-based) or `live_ai` |
| `MCP_ADMIN_TOKEN` | *(auto-generated ephemeral)* | Local admin token required for settings updates and DB reset |
| `ALLOW_DEMO_RESET` | `false` | Explicitly set `true` only for disposable demo environments |
| `ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | Allowed HTTP `Host` headers |
| `CORS_ORIGINS` | Local dev ports | Comma-separated allowed origins for browser access |
| `LLM_PROVIDER` | `openai` | LLM provider: `openai`, `anthropic`, `groq`, `ollama`, `custom` |
| `LLM_MODEL` | *(provider-specific default)* | OpenAI `gpt-4o-mini`, Anthropic `claude-sonnet-5-5` (live compatibility pending credentials), Groq `llama-3.3-70b-versatile`, Ollama `llama3.1` |
| `LLM_BASE_URL` | *(provider-specific default)* | Resolved cleanly per selected provider without vendor bleed |
| `LLM_API_KEY` | *(empty)* | Server-side API credential (never returned via API or exposed to frontend JS) |

---

## 7. Cloud Deployment (Render / Railway / Fly.io)

### Deploying to Render
1. Create a **New Web Service** connected to your GitHub repository.
2. Choose **Docker** as the environment.
3. Add a **Persistent Disk** mounted at `/app/data` (1 GB) to preserve the SQLite database.
4. Set Environment Variables:
   - `DEFAULT_EXECUTION_MODE=offline`
   - `PORT=8000`
5. Deploy.
