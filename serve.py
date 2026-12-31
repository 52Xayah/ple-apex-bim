# Copyright 2026 apex-eng authors. Licensed under Apache-2.0.
"""Apex-Eng: Multi-phase autonomous engineering harness for PLE-Bench.

Architecture:
  0. Deterministic Workspace Pre-Flight (zero LLM tokens) + MCP auto-discovery
  1. Phase 1 — Principal PE Recon & Plan (read-only, adaptive effort)
  2. Phase 2 & 3 — Lead PE Execution & Objective Optimization (full tools + MCP)
  3. Phase 4 — Fresh-Context Adversarial PE Auditor (zero confirmation bias)
  4. Phase 5 — Targeted Repair Loop (up to MAX_AUDIT_ROUNDS) & Graded Summary

For short smoke/check tasks (< 15 min total budget), automatically switches to
Fast Single-Pass Mode so `kit check` (smoke, MCP, cancel) finishes rapidly.
"""

from __future__ import annotations

import os
import sys

import llm_client
import prompts
import taskbridge
import tools as tool_mod

MODEL = os.environ.get("MODEL_NAME", "")
RECON_EFFORT = os.environ.get("RECON_EFFORT", "high")
WORK_EFFORT = os.environ.get("WORK_EFFORT", "xhigh")
AUDIT_EFFORT = os.environ.get("AUDIT_EFFORT", "xhigh")
MAX_AUDIT_ROUNDS = int(os.environ.get("MAX_AUDIT_ROUNDS", "2"))
ENABLE_PREFLIGHT = os.environ.get("ENABLE_PREFLIGHT", "1") != "0"

# Time-allocation shares for long-horizon tasks (6h = 21600s)
SHORT_TASK_SEC = 900.0  # < 15 min => fast single-pass mode (smoke/MCP checks)
RECON_SHARE = 0.10      # 10% for Phase 1 Recon & Plan
AUDIT_RESERVE = 0.25    # Keep last 25% for Adversarial Audit + Repair Loop
MIN_STEP_SEC = 180.0    # Minimum time needed to justify launching an audit/fix step
FINAL_MARGIN_SEC = 180.0


def _is_pass(verdict: str) -> bool:
  """Returns True when the adversarial auditor reports zero remaining gaps."""
  cleaned = verdict.strip("*_`#. \r\n\t").upper()
  return cleaned in ("", "PASS")


async def solve(session: taskbridge.Session) -> str:
  """Executes the Apex-Eng multi-phase engineering pipeline for `session`."""
  model = os.environ.get("MODEL_NAME", MODEL)
  client = llm_client.make_client()
  registry = tool_mod.ToolRegistry(session)

  print(
      f"apex-eng: workdir={session.workdir}, model={model},"
      f" mcp_servers={len(session.mcp_servers)}",
      file=sys.stderr,
      flush=True,
  )

  mcp_note = await registry.connect_mcp(
      prompts.MCP_DIRECT_NOTE, prompts.MCP_CATALOG_NOTE
  )
  preflight = await registry.preflight_inspect() if ENABLE_PREFLIGHT else ""

  total = session.time_left()
  is_short = total is not None and total < SHORT_TASK_SEC

  def reserve(share: float) -> float:
    return 0.0 if total is None else total * share

  def has_time(reserve_sec: float) -> bool:
    left = session.time_left()
    return left is None or (left - reserve_sec) >= MIN_STEP_SEC

  if "IFC4" in session.instruction:
    import bim_agent
    try:
      outcome = await bim_agent.solve(session, client, model)
    except Exception as exc:
      await session.log("BIM tool failed, resuming general workflow: " + type(exc).__name__)
      outcome = None
    if outcome: return outcome
  task_block = session.instruction
  if preflight:
    task_block = (
        f"{session.instruction}\n\n"
        f"## Automated Workspace Pre-Flight Inventory\n{preflight}"
    )

  # Fast Single-Pass Mode for short tasks (smoke / MCP / cancel checks)
  if is_short or model == "ple-qwen4b:16k":
    margin = min(FINAL_MARGIN_SEC, max(total, 0.0) / 4.0) if total else FINAL_MARGIN_SEC
    minutes = int((total or 0) / 60) if total else "unlimited"
    messages = [
        {
            "role": "system",
            "content": prompts.ENGINEER_SYSTEM.format(
                workdir=session.workdir, mcp=mcp_note, minutes=minutes
            ),
        },
        {"role": "user", "content": task_block},
    ]
    if not is_short:
      import base64, io
      from PIL import Image
      messages[0]["content"] += (" You have at most 22 model turns. Inspect only relevant inputs."
          " Use tools to write an initial deliverable early, then test it. Keep shell output short."
          " Prefer a working partial solution over an explanation. Never claim unsupported results.")
      listing = await session.exec("find . -maxdepth 3 -type f -iname '*.png' -size -8M | sort | head -8")
      parts = [{"type":"text","text":task_block}]
      for path in listing.get("output","").splitlines():
        if not path.startswith("./") or not path.lower().endswith(".png"): continue
        try:
          data = await session.read_file(os.path.join(session.workdir,path))
          with Image.open(io.BytesIO(data)) as im:
            im.thumbnail((1050,1050))
            buf=io.BytesIO()
            im.save(buf,format="PNG")
          url="data:image/png;base64,"+base64.b64encode(buf.getvalue()).decode()
          parts.extend([{"type":"text","text":path},{"type":"image_url","image_url":{"url":url}}])
        except (OSError,ValueError,taskbridge.TaskError):
          await session.log("Could not load image "+path)
      if len(parts)>1:
        messages[1]["content"]=parts
        await session.log(f"Loaded {len(parts)//2} drawing previews")
    runner = llm_client.RoleRunner(
        session=session,
        registry=registry,
        client=client,
        model=model,
        tools=registry.tools_for_role(read_only=False),
        messages=messages,
        effort=WORK_EFFORT,
        read_only=False,
        checkpoint_final=True,
    )
    return await runner.run(reserve_sec=margin)

  # --- Phase 1: Principal PE Recon & Plan (read-only, adaptive effort) ---
  recon_reserve = reserve(1.0 - RECON_SHARE)
  recon_minutes = int((total * RECON_SHARE) / 60) if total else "unlimited"
  await session.log("apex-eng: starting Phase 1 (Principal PE Recon & Plan)")
  recon_messages = [
      {
          "role": "system",
          "content": prompts.RECON_SYSTEM.format(
              workdir=session.workdir, mcp=mcp_note, minutes=recon_minutes
          ),
      },
      {"role": "user", "content": task_block},
  ]
  recon_runner = llm_client.RoleRunner(
      session=session,
      registry=registry,
      client=client,
      model=model,
      tools=registry.tools_for_role(read_only=True),
      messages=recon_messages,
      effort=RECON_EFFORT,
      read_only=True,
      checkpoint_final=False,
  )
  plan = await recon_runner.run(reserve_sec=recon_reserve, max_turns=60)
  await session.log(f"apex-eng: Phase 1 plan ({len(plan)} chars): {plan[:800]}")

  # --- Phase 2 & 3: Lead PE Execution & Objective Optimization ---
  work_reserve = reserve(AUDIT_RESERVE)
  left = session.time_left()
  work_minutes = (
      max(1, int((left - work_reserve) / 60)) if left is not None else "unlimited"
  )
  await session.log("apex-eng: starting Phase 2/3 (Lead PE Execution & Optimization)")
  work_prompt = f"{task_block}\n\n## Phase 1 Engineering Execution Plan\n{plan}"
  work_messages = [
      {
          "role": "system",
          "content": prompts.ENGINEER_SYSTEM.format(
              workdir=session.workdir, mcp=mcp_note, minutes=work_minutes
          ),
      },
      {"role": "user", "content": work_prompt},
  ]
  engineer = llm_client.RoleRunner(
      session=session,
      registry=registry,
      client=client,
      model=model,
      tools=registry.tools_for_role(read_only=False),
      messages=work_messages,
      effort=WORK_EFFORT,
      read_only=False,
      checkpoint_final=True,
  )
  summary = await engineer.run(reserve_sec=work_reserve, max_turns=180)

  # --- Phase 4 & 5: Fresh-Context Adversarial PE Auditor & Repair Loop ---
  for round_idx in range(1, MAX_AUDIT_ROUNDS + 1):
    audit_reserve = reserve(AUDIT_RESERVE / 2.0) if round_idx == 1 else FINAL_MARGIN_SEC * 2
    if not has_time(audit_reserve):
      await session.log("apex-eng: skipping further audit rounds (low time)")
      break
    left = session.time_left()
    audit_minutes = (
        max(1, int((left - audit_reserve) / 60)) if left is not None else "unlimited"
    )
    await session.log(f"apex-eng: starting Phase 4 Adversarial Audit (round {round_idx})")
    audit_prompt = (
        f"## Task Instruction\n{session.instruction}\n\n"
        f"## Phase 1 Plan & Hard-Gate Checklist\n{plan}\n\n"
        f"## Engineer's Deliverable Summary\n{summary}"
    )
    auditor = llm_client.RoleRunner(
        session=session,
        registry=registry,
        client=client,
        model=model,
        tools=registry.tools_for_role(read_only=True),
        messages=[
            {
                "role": "system",
                "content": prompts.AUDITOR_SYSTEM.format(
                    workdir=session.workdir, mcp=mcp_note, minutes=audit_minutes
                ),
            },
            {"role": "user", "content": audit_prompt},
        ],
        effort=AUDIT_EFFORT,
        read_only=True,
        checkpoint_final=False,
    )
    verdict = await auditor.run(reserve_sec=audit_reserve, max_turns=60)
    await session.log(f"apex-eng: audit round {round_idx} verdict: {verdict[:800]}")
    if _is_pass(verdict):
      await session.log(f"apex-eng: audit round {round_idx} PASSED!")
      break
    if not has_time(FINAL_MARGIN_SEC):
      await session.log("apex-eng: insufficient time for repair round; finishing")
      break
    await session.log(f"apex-eng: starting Phase 5 Repair (round {round_idx})")
    work_messages.append({
        "role": "user",
        "content": prompts.FIX_USER_PROMPT.format(verdict=verdict),
    })
    updated = await engineer.run(reserve_sec=FINAL_MARGIN_SEC, max_turns=80)
    if updated:
      summary = updated

  return summary or session.final_message


if __name__ == "__main__":
  taskbridge.run(solve)
