# Apex-Eng (`apex-eng`) — Multi-Phase Autonomous Engineering Harness for PLE

`apex-eng` is an open-source, competition-ready autonomous agent harness built for **Google – Agent Harness on Physical-Engineering's Last Exam (PLE)**.

It is engineered specifically to push the **Performance–Cost Pareto Frontier** on PLE's 85 real-world structural, civil, electrical, and mechanical engineering tasks by attacking the exact failure modes identified in the PLE benchmark (`arXiv:2610.30537`):

1. **Hard-Gate Collapse ($G = 0$)**: In $s = 0.4p + 0.6 G O'$, missing a single safety/code/clearance/packaging constraint caps the score at `0.4`. `apex-eng` isolates hard-gate extraction in Phase 1 and enforces a **Fresh-Context Adversarial PE Auditor** in Phase 4 to catch gate violations before grading.
2. **Missed Project Files & MCP Context**: Tasks average 60+ files plus local MCP apps (emails, spreadsheets, drawings, CAD). `apex-eng` runs a **zero-LLM-token Workspace Pre-Flight Inspector** and auto-discovers all MCP servers across every phase.
3. **Suboptimal Objectives ($O' \ll 1$)**: Rather than stopping at the first feasible design, the Engineer role explicitly runs a mathematical optimization pass (LP/MILP/SciPy/local search) while keeping $G = 1$ invariant.
4. **Pareto Cost Efficiency**: Uses **Adaptive Reasoning Effort** (`high` for Phase 1 reconnaissance, `xhigh`/`max` for engineering synthesis & adversarial auditing), **parallel read-only tool execution** (up to 6 concurrent container requests), **automatic prompt caching** (and explicit Claude `cache_control` breakpoints when running on Claude), and **two-tier context compaction**.

## Repository Structure

```text
ple-apex-harness/
├── submission.yaml      # PLE kit entry config (default: google-cloud/gemini-4-neon)
├── serve.py             # Multi-phase WebSocket harness orchestrator
├── llm_client.py        # Streaming SSE client, adaptive effort, compaction, retries
├── tools.py             # Container tools, MCP Streamable HTTP bridge, pre-flight, parallel reads
├── prompts.py           # PE-grade prompts for Recon, Engineer, Adversarial Auditor & Repair
├── taskbridge.py        # Official PLE serve protocol v1 client
├── requirements.txt     # Pinned dependencies (openai==3.26.1, websockets==15.0.1)
├── .gitattributes       # Enforces LF line endings for Linux container builds
├── README.md            # Setup, local validation, and dev-set evaluation guide
└── KAGGLE_WRITEUP.md    # Ready-to-publish Kaggle Competition Writeup
```

## Quick Start (Linux / WSL 2 with Docker)

> **Windows users:** Per `google-research/ple`, run `kit check` and `eval/run.py` inside **WSL 2** with Docker Desktop (allocate at least 6 CPUs and 16.25 GB RAM).

```bash
# 1. Initialize this folder as its own standalone Git repository (with LF line endings)
git init
git config core.autocrlf input
git add -A && git commit -m "Initial apex-eng harness"

# 2. Clone the official PLE evaluation kit alongside this repository
git clone https://github.com/google-research/ple.git ../ple
cd ../ple
uv tool install harbor==0.20.0 --with websockets

# 3. Start the local Google Cloud Vertex AI model proxy
gcloud auth application-default login
export VERTEXAI_PROJECT=<your-gcp-project>
export MODEL_PROXY_KEY=$(openssl rand -hex 24)
kit/model_proxy/start.sh &
export MODEL_PROXY_URL=http://localhost:4000
export HF_TOKEN=<your-huggingface-read-token>

# 4. Build, smoke-test, MCP-test, and cancel-test apex-eng
uv run python -m kit check ../ple-apex-harness --cancel-test

# 5. Run all 29 public dev tasks and export artifacts/
uv run python eval/run.py ../ple-apex-harness --trials 4

# 6. Commit artifacts/ and verify submission readiness ("ready to submit")
git -C ../ple-apex-harness add -A
git -C ../ple-apex-harness commit -m "Add dev-set artifacts"
uv run python -m kit check ../ple-apex-harness
```

## Model Switching (Zero Code Changes)

`apex-eng` defaults to `google-cloud/gemini-4-neon` (1M context, `xhigh` reasoning, automatic prompt caching). To test or submit with another approved Google-sponsored model (e.g., `google-cloud/claude-opus-5-5` or `google-cloud/gemini-4-carbon`), simply edit `model_api` in `submission.yaml` — `llm_client.py` automatically adapts reasoning effort levels (`xhigh` ↔ `max` ↔ `high`), Claude cache breakpoints, and Gemini thought signatures.
