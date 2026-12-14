# Verification & Evaluation Reproduction Guide

All tests, coverage measurements, offline evaluations, and live runtime E2E checks can be reproduced locally from a clean virtual environment.

## 1. Environment Setup
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_db.py
cd frontend; npm ci; npm run build; cd ..
```

## 2. Run Automated Tests & Coverage
```powershell
# Exact Coverage JSON Generation (accurate statement & branch metrics)
python -m coverage run --branch --source=server,src,bridge,config -m pytest -v
python -m coverage json -o coverage_full.json
python -m coverage report --show-missing
```

## 3. Run Frontend Build & Lint Checks
```powershell
cd frontend
npm run build
npm run lint
```

## 4. Run 60-Case Offline Deterministic Evaluation
```powershell
python scripts/evaluate_agent.py --mode offline
```
Outputs are written to `evaluation/offline_pipeline_results.csv` and `evaluation/offline_pipeline_summary.json`.

## 5. Run Live End-to-End Runtime Verification
```powershell
python scripts/verify_e2e_runtime.py
```
Outputs are written to `evaluation/e2e_verification_results.json`.

## 6. Run Live LLM Evaluation (Optional — Requires API Key or Ollama)
Create a gitignored `.env` file (or export variables in shell):

**OpenAI example (leave `LLM_BASE_URL`/`LLM_MODEL` unset for provider defaults):**
```env
LLM_PROVIDER=openai
LLM_API_KEY=sk-your-key-here
```

**Anthropic example (defaults cleanly to `https://api.anthropic.com/v1` and `claude-sonnet-5-5`, replacing retired `claude-sonnet-4-20250514`):**
```env
LLM_PROVIDER=anthropic
LLM_API_KEY=sk-ant-your-key-here
```

**Local Ollama example (no API key needed):**
```env
LLM_PROVIDER=ollama
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen2.5:7b
```

Then execute:
```powershell
python scripts/evaluate_agent.py --mode live_ai
```
This writes real measured accuracy and latency metrics to `evaluation/live_llm_results.csv` and `evaluation/live_llm_summary.json`.
