# Copyright 2026 apex-eng authors. Licensed under Apache-2.0.
"""Container tool execution, MCP bridge, parallel read execution, and pre-flight inspector."""

from __future__ import annotations

import asyncio
import json
import posixpath
import re
from typing import Any

import taskbridge

TOOL_RESULT_CHARS = 4_000
DIRECT_MCP_CHARS = 40_000
MAX_TOOLS = 128
# Protocol allows up to 8 concurrent requests; cap at 6 to leave headroom for done/log/usage.
MAX_PARALLEL_READS = 6

PREFLIGHT_SCRIPT = r"""python3 - <<'PY'
import os, json, importlib.util

roots = []
for p in [os.getcwd(), "/app", "/filesystem"]:
    if os.path.isdir(p) and os.path.realpath(p) not in [os.path.realpath(r) for r in roots]:
        roots.append(p)

skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", ".cache"}
tree = {}
for root in roots:
    files = []
    total_count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        for fn in sorted(filenames):
            total_count += 1
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            if len(files) < 160:
                try:
                    sz = os.path.getsize(full)
                except OSError:
                    sz = -1
                files.append(f"{rel} ({sz}B)")
    tree[root] = {"total_files": total_count, "sample": files}

libs = [
    "numpy", "scipy", "pandas", "openpyxl", "docx", "pypdf", "fitz",
    "pdfplumber", "reportlab", "ifcopenshell", "ezdxf", "shapely",
    "ortools", "pulp", "cvxpy", "matplotlib", "PIL", "yaml", "lxml",
]
avail = [lib for lib in libs if importlib.util.find_spec(lib) is not None]
print(json.dumps({"cwd": os.getcwd(), "python_libs": avail, "files": tree}, ensure_ascii=False))
PY"""


def tool_spec(
    name: str, description: str, required: list[str], **properties: Any
) -> dict[str, Any]:
  """Builds an OpenAI function-tool definition dictionary."""
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": properties,
              "required": required,
          },
      },
  }


READ_ONLY_TOOLS = [
    tool_spec(
        "bash",
        "Run a bash command in the task container and return its exit code and"
        " output. Each call starts a fresh subshell in the working directory.",
        ["command"],
        command={"type": "string"},
        timeout_sec={
            "type": "integer",
            "description": "Timeout in seconds (default 120, max 600).",
        },
    ),
    tool_spec(
        "read_file",
        "Read a text file from the task container (up to 10 MB).",
        ["path"],
        path={"type": "string"},
    ),
]

WRITE_TOOLS = [
    tool_spec(
        "write_file",
        "Create or overwrite a file in the task container; parent directories"
        " are created automatically.",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={
            "type": "boolean",
            "description": "Append to existing file instead of overwriting.",
        },
    ),
    tool_spec(
        "edit_file",
        "Replace exact text in a file. old_text must match uniquely unless"
        " replace_all is true.",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
]

ALL_BASE_TOOLS = READ_ONLY_TOOLS + WRITE_TOOLS

MCP_SEARCH_TOOLS = [
    tool_spec(
        "mcp_find",
        "Show the description and JSON parameter schema of task MCP tools"
        " matching a query.",
        ["query"],
        query={
            "type": "string",
            "description": "Tool name or keywords describing what you need.",
        },
    ),
    tool_spec(
        "mcp_call",
        "Invoke one of the task's local MCP tools.",
        ["tool", "arguments"],
        tool={"type": "string", "description": "Listed MCP tool name."},
        arguments={"type": "object"},
    ),
]


def clip(text: str, limit: int = TOOL_RESULT_CHARS) -> str:
  """Truncates `text` in the middle if it exceeds `limit` characters."""
  if len(text) <= limit:
    return text
  head = limit * 2 // 3
  return (
      f"{text[:head]}\n[... {len(text) - limit} characters cut ...]\n"
      f"{text[-(limit - head):]}"
  )


def unique_name(name: str, taken: Any) -> str:
  """Truncates `name` to 64 chars and appends `_2`, `_3`, ... if in `taken`."""
  candidate, n = name[:64], 1
  while candidate in taken:
    n += 1
    candidate = f"{name[:63 - len(str(n))]}_{n}"
  return candidate


class MCPServer(taskbridge.MCPClient):
  """Client wrapper for a single task MCP server and its discovered tools."""

  def __init__(self, session: taskbridge.Session, spec: dict[str, Any]):
    super().__init__(session, spec["url"], client="apex-eng")
    self.name = spec["name"]
    self.tools: list[dict[str, Any]] = []

  async def start(self) -> None:
    """Initializes the MCP session and fetches the server's tool list."""
    await self.initialize()
    self.tools = await self.list_tools()

  async def call(self, name: str, arguments: dict[str, Any]) -> str:
    """Calls tool `name` on the MCP server and formats the result as text."""
    result = await self.call_tool(name, arguments)
    parts = []
    content = (
        result.get("content") if isinstance(result.get("content"), list) else []
    )
    for item in content:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind == "resource":
        parts.append(json.dumps(item.get("resource"))[:TOOL_RESULT_CHARS])
      elif kind == "resource_link":
        parts.append(json.dumps(item)[:TOOL_RESULT_CHARS])
      else:
        parts.append(f"[{kind or 'unknown'} content not shown]")
    if not parts and result.get("structuredContent") is not None:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text


class ToolRegistry:
  """Manages built-in container tools, MCP servers, and safe parallel execution."""

  def __init__(self, session: taskbridge.Session):
    self.session = session
    self.mcp: dict[str, tuple[MCPServer, dict[str, Any]]] = {}
    self.mcp_direct_functions: list[dict[str, Any]] = []
    self.mcp_use_catalog = False
    self.mcp_prompt_section = ""
    self._read_sem = asyncio.Semaphore(MAX_PARALLEL_READS)

  async def connect_mcp(self, direct_note: str, catalog_note: str) -> str:
    """Connects to all task MCP servers once per session and builds tool specs."""
    for spec in self.session.mcp_servers:
      server = MCPServer(self.session, spec)
      try:
        await server.start()
      except (taskbridge.TaskError, RuntimeError, ValueError) as exc:
        await self.session.log(f"MCP server {server.name} unavailable: {exc}")
        continue
      for t in server.tools:
        name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{t['name']}")
        self.mcp[unique_name(name, self.mcp)] = (server, t)
      await self.session.log(
          f"MCP server {server.name}: {len(server.tools)} tools"
      )
    if not self.mcp:
      self.mcp_prompt_section = ""
      return ""
    functions = [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": (t.get("description") or t["name"])[:1024],
                "parameters": (
                    {
                        k: v
                        for k, v in (t.get("inputSchema") or {}).items()
                        if k != "$schema"
                    }
                    or {"type": "object", "properties": {}}
                ),
            },
        }
        for name, (_, t) in self.mcp.items()
    ]
    if (
        len(json.dumps(functions)) <= DIRECT_MCP_CHARS
        and len(ALL_BASE_TOOLS) + len(functions) <= MAX_TOOLS
    ):
      self.mcp_direct_functions = functions
      self.mcp_use_catalog = False
      self.mcp_prompt_section = direct_note
    else:
      self.mcp_direct_functions = []
      self.mcp_use_catalog = True
      servers: dict[str, list[str]] = {}
      for name, (server, _) in self.mcp.items():
        servers.setdefault(server.name, []).append(name)
      catalog = "\n".join(
          f"- {s}: {', '.join(names)}" for s, names in servers.items()
      )
      self.mcp_prompt_section = catalog_note.format(catalog=catalog)
    return self.mcp_prompt_section

  def tools_for_role(self, read_only: bool = False) -> list[dict[str, Any]]:
    """Returns the OpenAI tool list for a read-only or full-access role."""
    base = list(READ_ONLY_TOOLS if read_only else ALL_BASE_TOOLS)
    if not self.mcp:
      return base
    if self.mcp_use_catalog:
      return base + list(MCP_SEARCH_TOOLS)
    return base + list(self.mcp_direct_functions)

  async def preflight_inspect(self) -> str:
    """Runs a fast, zero-LLM-cost workspace inventory inside the task container."""
    try:
      result = await self.session.exec(PREFLIGHT_SCRIPT, timeout_sec=25)
    except (taskbridge.TaskError, Exception) as exc:  # pylint: disable=broad-exception-caught
      await self.session.log(f"preflight skipped: {exc}")
      return ""
    if result.get("exit_code") != 0 or not result.get("output"):
      return ""
    raw = result["output"].strip()
    try:
      info = json.loads(raw.splitlines()[-1])
    except (ValueError, IndexError):
      return clip(raw, 4000)
    lines = [
        f"Working directory: `{info.get('cwd', self.session.workdir)}`",
        "Installed Python engineering/doc libraries: "
        + (", ".join(info.get("python_libs") or []) or "(none detected)"),
    ]
    for root, meta in (info.get("files") or {}).items():
      total = meta.get("total_files", 0)
      sample = meta.get("sample") or []
      if total == 0:
        continue
      lines.append(f"\nDirectory `{root}` ({total} files):")
      for entry in sample:
        lines.append(f"  - {entry}")
      if total > len(sample):
        lines.append(f"  ... ({total - len(sample)} more files not listed)")
    if self.mcp:
      lines.append(
          f"\nConnected MCP tools: {len(self.mcp)} tool(s) across"
          f" {len(self.session.mcp_servers)} server(s)."
      )
    return clip("\n".join(lines), 12_000)

  def _is_parallel_safe(self, name: str) -> bool:
    """Only strictly read-only, side-effect-free calls run in parallel."""
    return name in ("read_file", "mcp_find")

  async def execute_batch(
      self,
      calls: list[tuple[dict[str, Any], dict[str, Any] | str]],
      finish_margin: float,
      read_only: bool = False,
  ) -> list[tuple[dict[str, Any], str]]:
    """Executes tool calls, parallelizing consecutive read-only calls safely."""
    results: list[tuple[dict[str, Any], str]] = [None] * len(calls)  # type: ignore[list-item]
    i = 0
    while i < len(calls):
      call, args = calls[i]
      if isinstance(args, str):
        results[i] = (call, args)
        i += 1
        continue
      if self._is_parallel_safe(call["name"]):
        j = i
        while (
            j < len(calls)
            and isinstance(calls[j][1], dict)
            and self._is_parallel_safe(calls[j][0]["name"])
        ):
          j += 1
        if j - i > 1:
          batch = calls[i:j]

          async def _run_one(c, a):
            async with self._read_sem:
              return c, await self.run_tool(
                  c["name"], a, finish_margin, read_only=read_only
              )

          done = await asyncio.gather(*(_run_one(c, a) for c, a in batch))
          for offset, pair in enumerate(done):
            results[i + offset] = pair
          i = j
          continue
      res = await self.run_tool(
          call["name"], args, finish_margin, read_only=read_only
      )
      results[i] = (call, res)
      i += 1
    return results

  async def run_tool(
      self,
      name: str,
      args: dict[str, Any],
      finish_margin: float,
      read_only: bool = False,
  ) -> str:
    """Dispatches a single tool call and returns its clipped output."""
    await self.session.log(f"{name} {json.dumps(args, ensure_ascii=False)[:400]}")
    try:
      if read_only and name in ("write_file", "edit_file"):
        return f"error: {name} is disabled in read-only mode"
      if name == "mcp_call":
        target = str(args.get("tool", ""))
        mcp_args = args.get("arguments") or {}
        if isinstance(mcp_args, str):
          mcp_args = json.loads(mcp_args)
        if target not in self.mcp:
          return f"error: no MCP tool named {target!r}; use mcp_find"
        server, t = self.mcp[target]
        return clip(await server.call(t["name"], mcp_args))
      if name in self.mcp:
        server, t = self.mcp[name]
        return clip(await server.call(t["name"], args))
      if name == "mcp_find":
        return self.find_mcp(str(args.get("query", "")))
      if name == "bash":
        return clip(await self.bash(args["command"], args.get("timeout_sec", 120), finish_margin))
      if name == "read_file":
        return clip(await self.read_file(args["path"]))
      if name == "write_file":
        return clip(
            await self.write_file(
                args["path"], args["content"], args.get("append", False)
            )
        )
      if name == "edit_file":
        return clip(
            await self.edit_file(
                args["path"],
                args["old_text"],
                args["new_text"],
                args.get("replace_all", False),
            )
        )
      return f"error: unknown tool {name!r}"
    except taskbridge.TaskError as exc:
      return f"error: {exc}"
    except (
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
    ) as exc:
      return f"error: {type(exc).__name__}: {exc}"

  def find_mcp(self, query: str) -> str:
    """Finds MCP tools matching `query` and formats their schemas."""
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

    def score(item):
      name, (_, t) = item
      text = f"{name} {t.get('description') or ''}".lower()
      return (
          (query == name) * 100
          + sum(w in name.lower() for w in words) * 3
          + sum(w in text for w in words)
      )

    best = [
        item
        for item in sorted(self.mcp.items(), key=score, reverse=True)[:8]
        if score(item) > 0
    ]
    if not best:
      return (
          f"no tool matches {query!r}; check the MCP tool list in the system"
          " prompt"
      )
    found = [
        f"{name}: {(t.get('description') or '')[:400]}\nparameters:"
        f" {json.dumps(t.get('inputSchema') or {})}"
        for name, (_, t) in best
    ]
    while len(found) > 1 and len("\n\n".join(found)) > TOOL_RESULT_CHARS:
      found.pop()
    return "\n\n".join(found)

  def resolve_path(self, path: str) -> str:
    """Resolves `path` relative to `self.session.workdir` if not absolute."""
    return (
        path
        if path.startswith("/")
        else posixpath.join(self.session.workdir, path)
    )

  async def bash(
      self, command: str, timeout_sec: int = 120, finish_margin: float = 180
  ) -> str:
    """Executes `command` with bash in the task container."""
    cap = int(self.session.limits.get("exec_timeout_sec") or 600)
    left = self.session.time_left()
    if left is not None:
      cap = min(cap, max(1, int(left - finish_margin)))
    result = await self.session.exec(
        command, taskbridge.positive_int(timeout_sec, 120, cap)
    )
    note = " (timed out)" if result.get("timed_out") else ""
    return (
        f"exit code {result['exit_code']}{note}\n"
        f"{result['output'] or '(no output)'}"
    )

  async def read_file(self, path: str) -> str:
    """Reads a UTF-8 text file from `path` in the task container."""
    data = await self.session.read_file(self.resolve_path(path))
    if b"\0" in data[:8192]:
      return (
          f"{path} is a binary file ({len(data)} bytes); inspect it with bash"
          " (python3, unzip -l, openpyxl, pypdf, ifcopenshell, ...)"
      )
    return data.decode("utf-8", "replace") or "(empty file)"

  async def write_file(
      self, path: str, content: str, append: bool = False
  ) -> str:
    """Writes or appends `content` to `path` in the task container."""
    size = await self.session.write_file(
        self.resolve_path(path), content, append=bool(append)
    )
    return f"{path} now holds {size} bytes"

  async def edit_file(
      self, path: str, old_text: str, new_text: str, replace_all: bool = False
  ) -> str:
    """Replaces exact text in `path` inside the task container."""
    resolved = self.resolve_path(path)
    text = (await self.session.read_file(resolved)).decode("utf-8")
    count = text.count(old_text) if old_text else 0
    if count == 0:
      return f"error: old_text was not found in {path}"
    if count > 1 and not replace_all:
      return (
          f"error: old_text occurs {count} times in {path}; add surrounding"
          " context to make it unique, or set replace_all=true"
      )
    await self.session.write_file(
        resolved, text.replace(old_text, new_text, -1 if replace_all else 1)
    )
    return f"replaced {count if replace_all else 1} occurrence(s) in {path}"
