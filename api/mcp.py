"""
Vercel Python Serverless Function exposing pkh-meta-ads-mcp over MCP Streamable HTTP.

Endpoint:
  POST /api/mcp     JSON-RPC 2.0 MCP requests (initialize, tools/list, tools/call, ping)
  GET  /api/mcp     Health / capability info (or 405 for SSE stream requests)
  DELETE /api/mcp   Stateless session close (204)
  OPTIONS /api/mcp  CORS preflight (204)

Environment variables on Vercel:
  META_ACCESS_TOKEN              Required Meta Graph API access token (System User token recommended)
  MCP_API_KEY                    Recommended secret key; when set, requires
                                 Header `Authorization: Bearer <MCP_API_KEY>` (or `?key=...`)
  META_API_VERSION               Optional Graph API version (default: v21.0)
  META_MCP_ALLOW_WRITE           "false" (default, read-only) or "true"
  META_MCP_MAX_DAILY_BUDGET_THB  Safety cap in THB (default: 2500)
"""
import hmac
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mcp.meta_ads_mcp_server import (  # noqa: E402
    SERVER_NAME,
    SERVER_VERSION,
    _allow_write,
    _handle_request,
    _max_budget_thb,
)


def _check_auth(headers: Any, query_params: Dict[str, List[str]]) -> bool:
    expected = os.environ.get("MCP_API_KEY", "").strip()
    if not expected:
        return True
    auth_header = (headers.get("Authorization") or "").strip()
    candidate = ""
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
    elif headers.get("X-API-Key"):
        candidate = headers.get("X-API-Key", "").strip()
    elif query_params.get("key"):
        candidate = query_params["key"][0].strip()
    if not candidate:
        return False
    return hmac.compare_digest(candidate, expected)


class handler(BaseHTTPRequestHandler):
    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization, X-API-Key, Mcp-Session-Id, Mcp-Protocol-Version, Accept",
        )
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: int) -> None:
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_empty(204)

    def do_DELETE(self) -> None:  # noqa: N802
        self._send_empty(204)

    def do_GET(self) -> None:  # noqa: N802
        accept = (self.headers.get("Accept") or "").lower()
        if "text/event-stream" in accept:
            # Stateless Streamable HTTP server does not keep open SSE streams.
            self._send_empty(405)
            return
        self._send_json(
            200,
            {
                "status": "ok",
                "server": SERVER_NAME,
                "version": SERVER_VERSION,
                "transport": "streamable-http",
                "endpoint": "/api/mcp",
                "auth_required": bool(os.environ.get("MCP_API_KEY", "").strip()),
                "meta_token_configured": bool(
                    os.environ.get("META_ACCESS_TOKEN", "").strip()
                    or os.environ.get("META_ACCESS_TOKEN_V4", "").strip()
                ),
                "write_mode_enabled": _allow_write(),
                "max_daily_budget_cap_thb": _max_budget_thb(),
            },
        )

    def do_POST(self) -> None:  # noqa: N802
        parsed_url = urllib.parse.urlparse(self.path)
        query_params = urllib.parse.parse_qs(parsed_url.query)

        if not _check_auth(self.headers, query_params):
            self._send_json(
                401,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": -32001,
                        "message": "Unauthorized: provide Authorization: Bearer <MCP_API_KEY>",
                    },
                },
            )
            return

        try:
            content_len = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            content_len = 0

        raw_body = self.rfile.read(content_len) if content_len > 0 else b""
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                },
            )
            return

        if isinstance(payload, list):
            if not payload:
                self._send_json(
                    400,
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Invalid Request: empty batch"},
                    },
                )
                return
            responses: List[Dict[str, Any]] = []
            for item in payload:
                if isinstance(item, dict):
                    resp = _handle_request(item)
                    if resp is not None:
                        responses.append(resp)
            if not responses:
                self._send_empty(202)
                return
            self._send_json(200, responses)
            return

        if not isinstance(payload, dict):
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                },
            )
            return

        resp: Optional[Dict[str, Any]] = _handle_request(payload)
        if resp is None:
            # JSON-RPC notification (no id): MCP Streamable HTTP returns 202 Accepted.
            self._send_empty(202)
            return
        self._send_json(200, resp)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress default stderr noise per request in serverless logs unless needed.
        return
