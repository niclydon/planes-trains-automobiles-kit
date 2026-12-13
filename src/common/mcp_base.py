#!/usr/bin/env python3
"""mcp_base.py - the shared MCP-over-HTTP server skeleton.

Both Overhead services (flights, transit) use the same shape:
stdlib-only HTTP on loopback, a shared-secret header on POST /mcp,
an open GET /health, an audit log of one JSON line per tool call,
and a small TTL cache helper. A service subclasses McpServer,
registers tools as {name: (description, function)}, and runs.

Protocol surface implemented: initialize, notifications/
initialized, tools/list, tools/call (JSON-RPC 2.0, plain JSON
responses). Tool results are returned as a single text content
item holding JSON, matching what simple MCP clients expect.

The shared secret comes from the environment variable named by
the service (default OVERHEAD_MCP_SECRET). When no secret is set
the server still runs but logs a loud warning: loopback-only is
a reasonable posture for a single-user home service, and the
guide discusses the tradeoff instead of hiding it.
"""
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ToolError(ValueError):
    """Raise from a tool to return a clean error to the caller."""


class McpServer:
    def __init__(self, name, version, tools, port,
                 bind_host="127.0.0.1", secret_env="OVERHEAD_MCP_SECRET",
                 audit_path=None):
        self.name = name
        self.version = version
        self.tools = tools            # {name: (description, fn)}
        self.port = int(port)
        self.bind_host = bind_host
        self.secret = os.environ.get(secret_env) if secret_env else None
        self.audit_path = audit_path
        self.started = time.time()
        self._lock = threading.Lock()
        self._cache = {}

    # -- helpers for tools ----------------------------------------

    def cached(self, key, ttl_s, fn):
        """TTL cache: fn() runs at most once per ttl_s per key."""
        now = time.time()
        with self._lock:
            hit = self._cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
        val = fn()
        with self._lock:
            self._cache[key] = (now + ttl_s, val)
        return val

    def audit(self, tool, args, ok, detail=""):
        if not self.audit_path:
            return
        try:
            line = {"ts": datetime.now(timezone.utc).isoformat(),
                    "tool": tool, "args": args, "ok": ok,
                    "detail": detail}
            with self._lock:
                with open(self.audit_path, "a") as f:
                    f.write(json.dumps(line) + "\n")
        except Exception:
            pass

    # -- HTTP plumbing ---------------------------------------------

    def tool_schemas(self, properties):
        out = []
        for name, (desc, _fn) in self.tools.items():
            out.append({"name": name, "description": desc,
                        "inputSchema": {"type": "object",
                                        "properties": properties,
                                        "additionalProperties": True}})
        return out

    def make_handler(self, properties):
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *a):
                pass

            def _send(self, code, body):
                data = body.encode() if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _reply(self, rid, result):
                self._send(200, json.dumps(
                    {"jsonrpc": "2.0", "id": rid, "result": result}))

            def do_GET(self):
                if self.path == "/health":
                    self._send(200, json.dumps(
                        {"ok": True, "service": server.name,
                         "version": server.version,
                         "uptime_s": int(time.time() - server.started)}))
                else:
                    self._send(404, json.dumps({"error": "not found"}))

            def do_POST(self):
                if self.path != "/mcp":
                    self._send(404, json.dumps({"error": "not found"}))
                    return
                if server.secret and \
                        self.headers.get("X-Origin-Secret") != server.secret:
                    self._send(401, json.dumps({"error": "unauthorized"}))
                    return
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    req = json.loads(raw.decode())
                except Exception:
                    self._send(400, json.dumps({"error": "bad json"}))
                    return
                method = req.get("method", "")
                rid = req.get("id")
                if method == "initialize":
                    self._reply(rid, {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": server.name,
                                       "version": server.version}})
                elif method == "notifications/initialized":
                    self._send(200, "{}")
                elif method == "tools/list":
                    self._reply(rid, {"tools": server.tool_schemas(properties)})
                elif method == "tools/call":
                    params = req.get("params", {})
                    name = params.get("name", "")
                    args = params.get("arguments", {}) or {}
                    if name not in server.tools:
                        server.audit(name, args, False, "unknown tool")
                        self._reply(rid, {
                            "content": [{"type": "text",
                                         "text": "unknown tool: " + name}],
                            "isError": True})
                        return
                    try:
                        out = server.tools[name][1](args)
                        server.audit(name, args, True)
                        self._reply(rid, {
                            "content": [{"type": "text",
                                         "text": json.dumps(out)}]})
                    except Exception as e:
                        server.audit(name, args, False, str(e))
                        self._reply(rid, {
                            "content": [{"type": "text",
                                         "text": "%s: %s"
                                                 % (type(e).__name__, e)}],
                            "isError": True})
                else:
                    self._reply(rid, {
                        "content": [{"type": "text",
                                     "text": "unsupported method"}],
                        "isError": True})

        return Handler

    def run(self, properties=None):
        if not self.secret:
            sys.stderr.write(
                "%s: WARNING no shared secret set; serving on %s "
                "without the X-Origin-Secret check\n"
                % (self.name, self.bind_host))
        srv = ThreadingHTTPServer(
            (self.bind_host, self.port), self.make_handler(properties or {}))
        sys.stderr.write("%s %s listening on %s:%s\n"
                         % (self.name, self.version,
                            self.bind_host, self.port))
        srv.serve_forever()


def call_tool(url, secret, tool, args=None, timeout=25):
    """Client helper: call one tool on a running Overhead MCP
    service and return the parsed result dict. Used by the
    renderers so they never speak JSON-RPC themselves."""
    import urllib.request
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": tool, "arguments": args or {}},
    }).encode("utf-8")
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if secret:
        headers["X-Origin-Secret"] = secret
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    if raw.lstrip().startswith("event:") or "\ndata:" in raw:
        for line in raw.splitlines():
            if line.startswith("data:"):
                raw = line[5:].strip()
                break
    reply = json.loads(raw)
    text = reply["result"]["content"][0]["text"]
    if reply["result"].get("isError"):
        raise ToolError(text)
    return json.loads(text)
