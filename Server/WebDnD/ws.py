#
# Copyright © 2027, David Priver <david@davidpriver.com>
#

from __future__ import annotations
from contextvars import ContextVar
import itertools
import json
import threading
from typing import Any, Callable, Iterable, TYPE_CHECKING

from flask import Flask, Response, abort, request
import simple_websocket

from .logs import logging

if TYPE_CHECKING:
    from .ws_types import EmitFunc, OnFunc

_NO_ARG = object()
_sid_counter = itertools.count(1)
_current_client: ContextVar[_Client | None] = ContextVar('_ws_current_client', default=None)


class _WSResponse(Response):
    def __init__(self, mode: str) -> None:
        super().__init__('')
        self._mode = mode

    def __call__(self, environ: Any, start_response: Any) -> Any:
        if self._mode == 'gunicorn':
            raise StopIteration()
        if self._mode == 'werkzeug':
            raise ConnectionError()
        return super().__call__(environ, start_response)


class _Client:
    __slots__ = ('sid', 'sock', 'server', 'lock', 'rooms', 'closed')

    def __init__(self, sid: str, sock: simple_websocket.Server, server: WSServer) -> None:
        self.sid = sid
        self.sock = sock
        self.server = server
        self.lock = threading.Lock()
        self.rooms: set[str] = set()
        self.closed = False

    def send(self, payload: str) -> None:
        if self.closed:
            return
        with self.lock:
            if self.closed:
                return
            try:
                self.sock.send(payload)
            except (simple_websocket.ConnectionClosed, OSError):
                self.closed = True

    def close(self) -> None:
        with self.lock:
            self.closed = True
            if self.sock.connected:
                try:
                    self.sock.close()
                except (simple_websocket.ConnectionClosed, OSError):
                    pass


class WSServer:
    on: OnFunc

    def __init__(
        self,
        app: Flask,
        *,
        path: str = '/ws',
        allowed_origins: Iterable[str] | None = None,
        ping_interval: int = 25,
        max_message_size: int = 16 * 1024 * 1024,
    ) -> None:
        self.app = app
        self.path = path
        self.allowed_origins = set(allowed_origins) if allowed_origins is not None else None
        self.ping_interval = ping_interval
        self.max_message_size = max_message_size
        self._handlers: dict[Any, Callable[..., Any]] = {}
        self._clients: dict[str, _Client] = {}
        self._rooms: dict[str, set[_Client]] = {}
        self._lock = threading.Lock()
        self.on = self._on
        app.add_url_rule(path, endpoint='ws_endpoint', view_func=self._handle_ws, websocket=True)

    def _on(self, key: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            self._handlers[key] = func
            return func
        return decorator

    @property
    def active_connections(self) -> int:
        with self._lock:
            return len(self._clients)

    def run(self, app: Flask, host: str = '127.0.0.1', port: int = 5000) -> None:
        app.run(host=host, port=port, threaded=True)

    def _handle_ws(self) -> Response:
        if self.allowed_origins is not None:
            origin = request.headers.get('Origin')
            if origin not in self.allowed_origins:
                return abort(403)
        if request.headers.get('Upgrade', '').lower() != 'websocket':
            return Response('WebSocket endpoint\n', status=426, headers={'Upgrade': 'websocket'})
        try:
            sock = simple_websocket.Server.accept(
                request.environ,
                ping_interval=self.ping_interval,
                max_message_size=self.max_message_size,
            )
        except (ValueError, OSError):
            return abort(400)

        client = _Client(f'c{next(_sid_counter)}', sock, self)
        with self._lock:
            self._clients[client.sid] = client

        token = _current_client.set(client)
        try:
            on_connect = self._handlers.get('connect')
            if on_connect is not None:
                try:
                    on_connect()
                except Exception:
                    logging.exception('Error in websocket connect handler')
                    client.close()

            while not client.closed:
                try:
                    raw = sock.receive()
                except simple_websocket.ConnectionClosed:
                    break
                if raw is None or not isinstance(raw, str):
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, list) or not (1 <= len(msg) <= 2):
                    continue
                event = msg[0]
                handler = self._handlers.get(event)
                if handler is None:
                    continue
                try:
                    if len(msg) == 2:
                        handler(msg[1])
                    else:
                        handler()
                except Exception:
                    logging.exception('Error handling websocket event %r', event)
        finally:
            on_disconnect = self._handlers.get('disconnect')
            if on_disconnect is not None:
                try:
                    on_disconnect()
                except Exception:
                    logging.exception('Error in websocket disconnect handler')
            with self._lock:
                self._clients.pop(client.sid, None)
                for room_name in client.rooms:
                    members = self._rooms.get(room_name)
                    if members is not None:
                        members.discard(client)
                        if not members:
                            del self._rooms[room_name]
                client.rooms.clear()
            client.close()
            _current_client.reset(token)

        return _WSResponse(sock.mode)


def current_sid() -> str:
    client = _current_client.get()
    if client is None:
        raise RuntimeError('current_sid() called outside of a WebSocket context')
    return client.sid


def join_room(room: str) -> None:
    client = _current_client.get()
    if client is None:
        raise RuntimeError('join_room() called outside of a WebSocket context')
    server = client.server
    with server._lock:
        if client.sid not in server._clients:
            return
        members = server._rooms.get(room)
        if members is None:
            members = set()
            server._rooms[room] = members
        members.add(client)
        client.rooms.add(room)


def disconnect() -> None:
    client = _current_client.get()
    if client is not None:
        client.close()


def _emit(
    event: Any,
    arg: Any = _NO_ARG,
    *,
    to: str | None = None,
    include_self: bool = True,
) -> None:
    client = _current_client.get()
    if client is None:
        raise RuntimeError('emit() called outside of a WebSocket context')
    frame = [int(event)] if arg is _NO_ARG else [int(event), arg]
    payload = json.dumps(frame, separators=(',', ':'))
    if to is None:
        client.send(payload)
        return
    server = client.server
    with server._lock:
        direct = server._clients.get(to)
        if direct is not None:
            targets = [direct]
        else:
            room = server._rooms.get(to)
            if not room:
                return
            if include_self:
                targets = list(room)
            else:
                targets = [c for c in room if c is not client]
    for target in targets:
        target.send(payload)


emit: EmitFunc = _emit
