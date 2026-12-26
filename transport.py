# Adapted from Cuttle (Apache-2.0). See NOTICE for changes.
"""Single endpoint. Explicit chat only, no tools, proxy, redirects or fallback."""

import http.client
import json
import re
import socket
import subprocess
import threading
import time
from contextlib import nullcontext
from dataclasses import asdict, dataclass


class Blocked(Exception):
    """Local inference could not be verified."""


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def text(value):
    return (
        isinstance(value, str)
        and value.strip()
        and len(value.encode()) <= 32768
        and all(c.isprintable() or c in "\n\t" for c in value)
    )


MAX_REPLY = 256 * 1024


def status():
    try:
        return json.loads(
            subprocess.check_output(
                ["cuttle", "status", "--json"], stderr=subprocess.DEVNULL, timeout=15
            )
        )
    except (subprocess.SubprocessError, OSError, ValueError):
        raise Blocked("Local status unavailable") from None


@dataclass(frozen=True)
class Route:
    port: int
    host: str
    backend: str
    alias: str
    model_id: str

    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("Invalid local port")
        for value in (self.host, self.backend, self.alias):
            if not re.fullmatch("[A-Za-z0-9_.-]{1,128}", value):
                raise ValueError("Use one explicit host, backend and local alias")
        if self.alias == "auto" or not text(self.model_id):
            raise ValueError("A specific local model is required")

    def check(self, snapshot):
        try:
            router = snapshot["children"]["cuttle-router"]
            if (
                snapshot["source"]["mode"] != "local"
                or router.get("untracked_pid") is not None
                or router["port"] != self.port
                or router["alive"] is not True
                or router["healthy"] is not True
            ):
                raise Blocked("The local router cannot be confirmed")
            data = snapshot["controller"]
            places = data["models"][self.alias]["placements"]
            required = (self.host, self.backend, self.model_id)
            (match,) = [p for p in places if p["host"] == self.host]
            if (match["host"], match["backend"], match["model_id"]) != required:
                raise Blocked("The configured placement has changed")
            (engine,) = [
                e
                for e in data["backends"].values()
                if (e["host"], e["backend"]) == (self.host, self.backend)
            ]
            (model,) = [m for m in engine["models"] if m["id"] == self.model_id]
            activity = [
                model.get(k, 0)
                for k in (
                    "active_requests",
                    "waiting_requests",
                    "prefilling",
                    "generating",
                )
            ]
            if engine.get("active_requests", 0) or any(activity):
                raise Busy("Local model occupied")
            if (
                engine.get("error")
                or engine.get("activity_error")
                or engine["pressure"] != "ok"
                or type(engine["active_requests"]) is not int
                or engine["active_requests"] != 0
                or model.get("loaded", True) is not True
                or model.get("loading", False) is not False
                or any(type(n) is not int or n != 0 for n in activity)
                or not -2 <= time.time() - engine["probed_at"] <= 60
            ):
                raise Blocked("Required model is busy, cold or unhealthy")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Blocked("Required local placement has no recent evidence") from None


def _decode(response, stream, deadline, model):
    data = bytearray()
    while True:
        block = response.read1(min(16384, MAX_REPLY + 1 - len(data)))
        if len(block) + len(data) > MAX_REPLY or time.monotonic() >= deadline:
            raise Blocked("Response exceeded the local limits")
        if not block:
            if response.length:
                raise Blocked("Incomplete response")
            break
        data.extend(block)
    if not stream:
        body = json.loads(data)
        (choice,) = body["choices"]
        if body.get("model") != model or choice.get("finish_reason") != "stop":
            raise Blocked("Unexpected model or incomplete response")
        return _content(choice["message"]), body.get("usage")
    chunks, usage = [], None
    stopped = ended = False
    for line in data.splitlines():
        if not line.startswith(b"data:"):
            continue
        if ended:
            raise Blocked("Unexpected trailing event")
        raw = line[5:].strip()
        if raw == b"[DONE]":
            ended = True
            continue
        packet = json.loads(raw)
        if packet.get("model") != model:
            raise Blocked("Unexpected response model")
        usage = packet.get("usage") or usage
        choices = packet["choices"]
        if not choices:
            continue
        (choice,) = choices
        if stopped or choice.get("index", 0) != 0:
            raise Blocked("Unexpected additional completion")
        chunks.append(_content(choice.get("delta") or {}))
        if choice.get("finish_reason") is not None:
            if choice["finish_reason"] != "stop":
                raise Blocked("Incomplete response")
            stopped = True
    if not (ended and stopped):
        raise Blocked("Interrupted stream")
    return "".join(chunks), usage


def _stop_socket(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _content(message):
    if message.get("tool_calls") or message.get("function_call"):
        raise Blocked("Tools are unavailable for draft work")
    value = message.get("content") or ""
    if not isinstance(value, str):
        raise Blocked("Expected plain text")
    return value


class Busy(Blocked):
    """Only explicit temporary capacity errors permit background retry."""


class _NoSlot(Busy):
    """The scheduler explicitly refused admission before running inference."""


class Local:
    def __init__(self, route, key, probe=status):
        self.route, self.key, self.probe = route, key, probe

    def __call__(
        self, brief, remaining, *, instruction, stream=False, permit=nullcontext
    ):
        deadline = time.monotonic() + min(remaining, 180)
        for delay in (2, 4, 6, 8, 10, 12, 0):
            try:
                return self._request(brief, deadline, instruction, stream, permit)
            except _NoSlot:
                if not delay or time.monotonic() + delay + 15 >= deadline:
                    raise
                time.sleep(delay)

    def _request(self, brief, deadline, instruction, stream, permit):
        self.route.check(self.probe())
        key = self.key()
        if not key or time.monotonic() >= deadline:
            raise Blocked("No credential or budget for this request")
        headers = {
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "x-cuttle-require-host": self.route.host,
        }
        payload = {
            "model": self.route.alias,
            "stream": stream,
            "temperature": 0,
            "max_tokens": 4096,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": encode(brief)},
            ],
        }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        # Use the loopback socket directly. Do not honour HTTP_PROXY or follow redirects.
        client = http.client.HTTPConnection(
            "127.0.0.1", self.route.port, timeout=deadline - time.monotonic()
        )
        timer = None
        try:
            client.connect()
            # Bound a slow trickle as well as individual socket reads.
            timer = threading.Timer(
                max(0, deadline - time.monotonic()), _stop_socket, (client.sock,)
            )
            timer.start()
            with permit():
                if time.monotonic() >= deadline:
                    raise Blocked("Request expired before dispatch")
                client.request(
                    "POST", "/v1/chat/completions", encode(payload).encode(), headers
                )
            with client.getresponse() as reply:
                if reply.status == 503:
                    error = json.loads(reply.read(4096)).get("error", {})
                    if error.get("type") in (
                        "pool_unavailable",
                        "queue_timeout",
                        "capacity_exhausted",
                    ):
                        raise _NoSlot("No local slot available. Try again shortly.")
                if (
                    reply.status != 200
                    or reply.getheader("x-cuttle-host") != self.route.host
                    or reply.getheader("x-cuttle-backend") != self.route.backend
                    or reply.getheader("x-cuttle-direct") != "true"
                ):
                    raise Blocked("Required direct placement was not confirmed")
                draft, usage = _decode(reply, stream, deadline, self.route.model_id)
                if not text(draft):
                    raise Blocked("Missing or unsupported text")
                if (
                    not isinstance(usage, dict)
                    or type(usage.get("total_tokens")) is not int
                    or usage["total_tokens"] <= 0
                ):
                    return draft, None
                return draft, dict(
                    placement=asdict(self.route), total_tokens=usage["total_tokens"]
                )
        except http.client.HTTPException:
            raise TimeoutError("Transport interrupted") from None
        except (KeyError, AttributeError, TypeError, ValueError):
            raise Blocked("No valid local draft received") from None
        finally:
            if timer:
                timer.cancel()
                timer.join()
            client.close()
