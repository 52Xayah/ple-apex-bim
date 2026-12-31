# Apex-Eng: Zero-Trust Multi-Phase PE Harness for Physical-Engineering's Last Exam

## 1. Executive Summary

Physical-Engineering's Last Exam (PLE) exposes a sharp gap between general-purpose coding agents and licensed professional engineering workflows: even frontier models achieve >90% compliance on isolated sub-requirements yet fail complete deliverables due to **hard-gate violations ($G = 0$)**, missed cross-file constraints across 60+ project files and MCP apps, suboptimal engineering designs ($O' \ll 1$), and sycophantic self-verification.

**Apex-Eng (`apex-eng`)** is a lightweight, model-agnostic, multi-phase autonomous engineering harness designed specifically for PLE's **Performance–Cost Pareto Frontier**. Rather than running a single monolithic agent loop, `apex-eng` mirrors the real-world **Principal PE → Lead Engineer → Independent Checker (QC/QA)** sign-off workflow inside PLE's containerized WebSocket protocol.

---

## 2. Architecture & Key Innovations

```text
Evaluator (WebSocket v1)
   │
   ▼
[Phase 0: Deterministic Pre-Flight]  (0 LLM tokens, <3s)
   │  • Full workspace inventory (/app, /filesystem, workdir)
   │  • Python engineering/doc library probe (scipy, openpyxl, ifcopenshell, ortools, ...)
   │  • Automatic MCP Streamable HTTP discovery (direct tools or mcp_find/mcp_call catalog)
   ▼
[Phase 1: Principal PE Recon & Plan]  (10% time budget | Read-Only | effort=high)
   │  • Exhaustive extraction of Deliverables Matrix, Hard-Gate Checklist (G),
   │    Optimization Objective (O), and cross-file/MCP errata
   ▼
[Phase 2 & 3: Lead PE Execution & Optimization]  (65% time budget | Full Tools + MCP | effort=xhigh)
   │  • Code-first computation (Python in /tmp/ — never pollutes deliverable dirs)
   │  • Feasibility-first (G = 1), followed by dedicated objective optimization (O' -> 1)
   │  • Programmatic self-verification script (/tmp/apex_verify.py)
   │  • Safe parallel read-only tool batching (up to 6 concurrent container requests)
   ▼
[Phase 4: Fresh-Context Adversarial PE Auditor]  (Up to 2 rounds | Read-Only | effort=xhigh)
   │  • Zero confirmation bias: fresh conversation inspecting ONLY actual files on disk
   │  • Independent recomputation of governing engineering calculations
   │  • Format/integrity audit (.zip structure, .xlsx formula errors, .docx/.pdf/.ifc/.py)
   │  • Emits PASS or severity-tagged findings ([CRITICAL-GATE], [CALC-ERROR], [FORMAT-BUG])
   ▼
[Phase 5: Targeted Repair & Graded Summary]
      • Fixes every finding in the Engineer's context, re-verifies, and outputs
        a structured, evidence-backed final_message.md for rubric judges.
```

### Why This Pushes the Pareto Frontier
1. **Eliminating Hard-Gate Collapse ($G = 0$)**: Separating the **Adversarial PE Auditor** into a fresh conversation eliminates confirmation bias. The auditor opens the actual generated `.zip`, `.xlsx`, `.docx`, `.pdf`, `.ifc`, and `.py` deliverables from disk and independently recomputes governing loads, clearances, voltage drops, and costs.
2. **Adaptive Reasoning Effort**: Burning maximum thinking tokens (`xhigh`/`max`) on initial file discovery wastes budget without improving accuracy. `apex-eng` uses `high` for Phase 1 reconnaissance and reserves `xhigh`/`max` for engineering synthesis, optimization, and adversarial auditing — reducing token spend while raising hard-gate pass rates.
3. **Zero-Token Pre-Flight + Parallel Read Batching**: Deterministically mapping the workspace and available Python libraries before Turn 1 saves 3–5 LLM round-trips per task. Parallelizing consecutive read-only tool calls (`read_file`, `mcp_find`) up to 6 concurrent slots speeds up multi-file ingestion without risking protocol slot starvation (cap 8).
4. **Protocol & Model Resilience**: Full SSE streaming (preventing 30-minute egress-proxy idle drops), Gemini thought-signature preservation (`extra_content`), Claude explicit `cache_control` breakpoints and `thinking_blocks` handling, two-tier context compaction, deadline-aware retries, and automatic Fast Single-Pass fallback for short smoke/check tasks.

---

## 3. Reproducibility & Dev-Set Results

- **Model**: `google-cloud/gemini-4-neon` (100% compatible with `google-cloud/claude-opus-5-5` and all 12 Google-sponsored models via `submission.yaml`)
- **Repository**: *(Insert your GitHub repository URL and commit SHA here)*
- **Validation**: Verified with `uv run python -m kit check <repo> --cancel-test` (`ready to submit`)
- **29-Task Public Dev Set Summary**: *(Run `uv run python eval/run.py <repo>` and paste the discipline breakdown table from `results.json` here before submitting on Kaggle)*

| Discipline | Tasks | Mean Dev Score | Avg Cost / Task |
|---|--:|--:|--:|
| Structural Engineering | 4 | *(fill after eval)* | *(fill)* |
| Civil Engineering | 9 | *(fill after eval)* | *(fill)* |
| Electrical Engineering | 9 | *(fill after eval)* | *(fill)* |
| Mechanical Engineering | 7 | *(fill after eval)* | *(fill)* |
| **Overall (29 Dev Tasks)** | **29** | ***(fill)*** | ***(fill)*** |
