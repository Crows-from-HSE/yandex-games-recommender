"""Локальный SOCKS5-прокси, который выпускает соединения через заданный сетевой интерфейс.

Нужен на ноутбуке с VPN в режиме TUN: весь трафик идёт в туннель, а Яндекс через зарубежный
выход отвечает медленно или не отвечает. Chromium окна игры ходит через этот прокси, прокси
привязывает каждое соединение к физическому интерфейсу (en0) — мимо VPN. Остальные программы
и сам VPN не затрагиваются. На сервере стенда не нужен.

Включается переменной BROWSER_DIRECT_INTERFACE=en0. Права администратора не нужны на macOS
(IP_BOUND_IF); на Linux нужен CAP_NET_RAW (SO_BINDTODEVICE).
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import sys

IP_BOUND_IF = 25  # macOS, netinet/in.h
CONNECT_TIMEOUT = 15.0


def bind_to_interface(sock: socket.socket, interface: str) -> None:
    if sys.platform == "darwin":
        sock.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, socket.if_nametoindex(interface))
    elif hasattr(socket, "SO_BINDTODEVICE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, interface.encode())
    else:
        raise OSError(f"привязка к интерфейсу не поддерживается на {sys.platform}")


async def open_direct(host: str, port: int, interface: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """TCP-соединение через интерфейс: пробуем адреса IPv4 по очереди."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
    error: OSError = OSError(f"нет адресов для {host}")
    for *_, address in infos:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setblocking(False)
        try:
            bind_to_interface(sock, interface)
            await asyncio.wait_for(loop.sock_connect(sock, address), CONNECT_TIMEOUT)
        except (OSError, TimeoutError) as e:
            sock.close()
            error = OSError(str(e) or type(e).__name__)
            continue
        return await asyncio.open_connection(sock=sock)
    raise error


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    with contextlib.suppress(OSError):
        writer.close()


async def _read_target(reader: asyncio.StreamReader) -> tuple[int, str, int]:
    """Разобрать запрос SOCKS5 (RFC 1928): команда, адрес, порт."""
    _, cmd, _, atyp = await reader.readexactly(4)
    if atyp == 1:
        host = socket.inet_ntoa(await reader.readexactly(4))
    elif atyp == 3:
        host = (await reader.readexactly((await reader.readexactly(1))[0])).decode("idna")
    elif atyp == 4:
        host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
    else:
        raise ValueError("неизвестный тип адреса")
    port = int.from_bytes(await reader.readexactly(2), "big")
    return cmd, host, port


def _reply(code: int) -> bytes:
    return bytes([5, code, 0, 1, 0, 0, 0, 0, 0, 0])


class DirectProxy:
    """SOCKS5 без пароля, только CONNECT, только на 127.0.0.1."""

    def __init__(self, interface: str) -> None:
        self.interface = interface
        self.server: asyncio.Server | None = None

    @property
    def url(self) -> str:
        assert self.server is not None
        port = self.server.sockets[0].getsockname()[1]
        return f"socks5://127.0.0.1:{port}"

    async def start(self) -> DirectProxy:
        socket.if_nametoindex(self.interface)  # нет такого интерфейса — OSError сразу, а не на первом запросе
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self

    async def close(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            version, methods = await reader.readexactly(2)
            await reader.readexactly(methods)
            if version != 5:
                return
            writer.write(b"\x05\x00")  # без авторизации
            cmd, host, port = await _read_target(reader)
            if cmd != 1:
                writer.write(_reply(7))  # поддерживаем только CONNECT
                return
            try:
                remote_reader, remote_writer = await open_direct(host, port, self.interface)
            except OSError:
                writer.write(_reply(4))  # узел недоступен
                return
            writer.write(_reply(0))
            await writer.drain()
            await asyncio.gather(_pipe(reader, remote_writer), _pipe(remote_reader, writer))
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError):
                writer.close()
