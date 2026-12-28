#!/usr/bin/env python3
"""Read-only MCP transport for the shared knowledge-base CLI."""
import argparse
import asyncio
import json
import os
from pathlib import Path, PurePosixPath
import signal
import sys

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

MAX_OUTPUT = 128 * 1024
ERRORS = {
    "DENIED_BY_VISIBILITY", "DOCUMENT_NOT_PUBLISHED", "INVALID_LOCATOR",
    "KB_UNAVAILABLE", "LOCATOR_OUT_OF_RANGE", "LOCATOR_UNRESOLVED", "PARSER_ERROR",
    "SOURCE_MAPPING_UNAVAILABLE", "SOURCE_VERSION_UNVERIFIED", "STALE_CONTENT",
}


def text(max_length):
    return {"type": "string", "minLength": 1, "maxLength": max_length, "pattern": r"\S"}


def enum(*values):
    return {"type": "string", "enum": values}


def index():
    return {"type": "integer", "minimum": 1, "maximum": 1000000}


SEARCH = {
    "query": text(500), "mode": enum("exact", "semantic", "hybrid"),
    "scope": enum("main", "corpus", "all"),
    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    "abstain": {"type": "boolean"},
    "domain": text(100),
    "stability": text(50),
}
FETCH = {
    "path": text(1024), "scope": enum("main", "corpus"), "line_start": index(),
    "line_end": index(), "page": index(), "paragraph": index(), "table": index(),
    "row": index(), "query": text(500), "anchor": text(500),
    "chunk": {"type": "string", "pattern": r"^C[0-9]{1,6}$"},
    "expected_content_hash": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
}


def tool(name, description, required, properties):
    return types.Tool(
        name=name, description=description,
        inputSchema={"type": "object", "required": [required], "properties": properties,
                     "additionalProperties": False},
        outputSchema={"type": "object"},
        annotations=types.ToolAnnotations(readOnlyHint=True, idempotentHint=True,
                                          destructiveHint=False, openWorldHint=False),
    )


TOOLS = {
    "kb_search": tool("kb_search", "Search the published knowledge base by scope.", "query", SEARCH),
    "kb_fetch": tool("kb_fetch", "Read a verified excerpt from a published result path. Pass exactly one locator: query, anchor, line_start (optional line_end), chunk, page (PDF), or paragraph/table (DOCX). For a quick overview use query or line_start=1.", "path", FETCH),
}
VALIDATORS = {name: Draft202012Validator(spec.input_schema) for name, spec in TOOLS.items()}


class ToolError(RuntimeError):
    pass


def error(code):
    return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=code)])


def clean_path(value):
    if any(part in ("", ".", "..") or part.startswith(".") for part in value.split("/")):
        raise ToolError("INVALID_PATH")
    if "\\" in value or any(ord(c) < 32 for c in value):
        raise ToolError("INVALID_PATH")
    return PurePosixPath(value).as_posix()


def cli_arguments(name, args):
    if name == "kb_fetch":
        clean_path(args["path"])
        locators = {"line_start", "chunk", "query", "anchor", "page", "paragraph", "table"}
        if (len(locators.intersection(args)) != 1 or ("row" in args and "table" not in args)
                or ("line_end" in args and "line_start" not in args)):
            raise ToolError("INVALID_LOCATOR")
    flags = ["--json"]
    for key, value in args.items():
        flag = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            if value:
                flags.append(flag)
        else:
            # The equals separator keeps values beginning with '-' as data.
            flags.append(f"{flag}={value}")
    return flags


async def read_output(stream, maximum):
    chunks = bytearray()
    while chunk := await stream.read(8192):
        chunks.extend(chunk)
        if len(chunks) > maximum:
            raise ToolError("KB_OUTPUT_LIMIT")
    return bytes(chunks)


def check_result(name, code, output, stderr, kb_root):
    if code:
        last = stderr.decode("utf-8", errors="replace").strip().splitlines()
        tag = last[-1].split(":", 1)[0] if last else ""
        if name == "kb_fetch" and code == 3:
            tag = "LOCATOR_UNRESOLVED"
        raise ToolError(tag if tag in ERRORS else "KB_REQUEST_FAILED")
    try:
        data = json.loads(output)
    except ValueError as exc:
        raise ToolError("KB_INVALID_RESPONSE") from exc
    if not isinstance(data, dict):
        raise ToolError("KB_INVALID_RESPONSE")
    if name == "kb_search":
        try:
            for item in data["results"]:
                path = Path(item["path"])
                if path.is_absolute():
                    path = path.relative_to(kb_root)
                item["path"] = clean_path(path.as_posix())
        except (KeyError, ValueError, TypeError) as exc:
            raise ToolError("KB_INVALID_RESPONSE") from exc
    elif data.get("locator_verified") is not True:
        raise ToolError("LOCATOR_UNRESOLVED")
    return data


def create_server(kb_root, cli_dir, source_root, zg=None, model_cache=None):
    env = {key: os.environ[key] for key in ("HOME", "PATH", "LANG", "LC_ALL", "TMPDIR")
           if key in os.environ}
    for key in ("KB_ZG_BINARY", "KB_MODEL_CACHE", "KB_ZG_MODEL_CACHE",
                "KB_PARSER_PYTHON", "KB_POISON_HEARTBEAT"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    env.update(PYTHONDONTWRITEBYTECODE="1", KB_ROOT=str(kb_root),
               KB_SOURCE=str(source_root), HERMES_KB_ROOT=str(kb_root),
               HERMES_KB_SOURCE=str(source_root))
    if zg is not None:
        env["KB_ZG_BINARY"] = str(zg)
    if model_cache is not None:
        env["KB_MODEL_CACHE"] = str(model_cache)
        env["KB_ZG_MODEL_CACHE"] = str(model_cache)
    worker = asyncio.Semaphore(2)

    async def list_tools(_ctx, _params):
        return types.ListToolsResult(tools=list(TOOLS.values()))

    async def call_tool(_ctx, request):
        name = request.name
        arguments = request.arguments if request.arguments is not None else {}
        if name not in TOOLS:
            return error("UNKNOWN_TOOL")
        if not VALIDATORS[name].is_valid(arguments):
            return error("INVALID_ARGUMENTS")
        try:
            flags = cli_arguments(name, arguments)
            async with asyncio.timeout(45), worker:
                process = await asyncio.create_subprocess_exec(
                    sys.executable, str(cli_dir / (name + ".py")), *flags,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    env=env, cwd=cli_dir, start_new_session=True,
                )
                tasks = [asyncio.create_task(read_output(process.stdout, MAX_OUTPUT)),
                         asyncio.create_task(read_output(process.stderr, MAX_OUTPUT))]
                try:
                    output, stderr = await asyncio.gather(*tasks)
                    code = await process.wait()
                finally:
                    for task in tasks:
                        task.cancel()
                    if process.returncode is None or not all(task.done() for task in tasks):
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        await process.wait()
            data = check_result(name, code, output, stderr, kb_root)
            return types.CallToolResult(structuredContent=data, content=[
                types.TextContent(type="text", text=json.dumps(data, ensure_ascii=False))
            ])
        except ToolError as exc:
            code = str(exc)
            if code == "INVALID_LOCATOR":
                code = ("INVALID_LOCATOR: pass exactly one of query, anchor, line_start, chunk, "
                        "page, paragraph, table (line_end requires line_start)")
            elif code == "LOCATOR_UNRESOLVED":
                code = ("LOCATOR_UNRESOLVED: query/anchor not found; retry with a literal phrase "
                        "from the document or a known line_start")
            return error(code)
        except TimeoutError:
            return error("KB_TIMEOUT")
        except OSError:
            return error("KB_UNAVAILABLE")

    return Server("langhuan", version="0.5.11",
                  on_list_tools=list_tools, on_call_tool=call_tool)


async def serve(config):
    server = create_server(config.kb_root, config.cli_dir, config.source_root, config.zg, config.model_cache)
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


def build_parser():
    default_root = Path(os.environ.get("KB_ROOT") or os.environ.get("HERMES_KB_ROOT") or "~/knowledge").expanduser()
    default_source = Path(os.environ.get("KB_SOURCE") or os.environ.get("HERMES_KB_SOURCE") or "~/knowledge-source").expanduser()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb-root", type=Path, default=default_root)
    parser.add_argument("--cli-dir", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--source-root", type=Path, default=default_source)
    parser.add_argument("--zg", type=Path)
    parser.add_argument("--model-cache", type=Path)
    return parser


def main():
    config = build_parser().parse_args()
    for key in ("kb_root", "cli_dir", "source_root"):
        value = Path(os.path.abspath(os.path.expanduser(str(getattr(config, key)))))
        if not value.is_dir():
            parser.error(f"{key} must point to a directory")
        setattr(config, key, value)
    if config.zg is not None:
        config.zg = config.zg.resolve(strict=True)
        if not config.zg.is_file() or not os.access(config.zg, os.X_OK):
            parser.error("--zg must point to an executable file")
    if config.model_cache is not None:
        config.model_cache = config.model_cache.resolve(strict=True)
        if not config.model_cache.is_dir():
            parser.error("--model-cache must point to a directory")
    asyncio.run(serve(config))


if __name__ == "__main__":
    main()
