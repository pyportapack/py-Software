# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Funzioni di Windows: processi legati al pannello, porte, arresto di Apache."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import socket
import struct
import subprocess

NO_WINDOW = subprocess.CREATE_NO_WINDOW

_k32 = ctypes.WinDLL('kernel32', use_last_error=True)
_k32.CreateJobObjectW.restype = wt.HANDLE
_k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
_k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
_k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
_k32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
_k32.OpenProcess.restype = wt.HANDLE
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.OpenEventW.restype = wt.HANDLE
_k32.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
_k32.SetEvent.argtypes = [wt.HANDLE]
_k32.CloseHandle.argtypes = [wt.HANDLE]
_k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]


class _Basic(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', wt.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wt.DWORD),
                ('Affinity', ctypes.c_size_t), ('PriorityClass', wt.DWORD), ('SchedulingClass', wt.DWORD)]


class _Extended(ctypes.Structure):
    _fields_ = [('Basic', _Basic), ('IoInfo', ctypes.c_uint64 * 6), ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t)]


class Job:
    """Gruppo di processi che finisce con il pannello, anche se questo si
    chiude male: sulla chiavetta non restano server accesi."""

    def __init__(self):
        self.handle = _k32.CreateJobObjectW(None, None)
        info = _Extended()
        info.Basic.LimitFlags = 0x2000          # KILL_ON_JOB_CLOSE
        if not self.handle or not _k32.SetInformationJobObject(
                self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())

    def add(self, process: subprocess.Popen) -> None:
        if not _k32.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def kill(self) -> None:
        _k32.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            _k32.CloseHandle(self.handle)
            self.handle = None


def stop_apache(pid: int) -> bool:
    """Arresto regolare di httpd: l'evento che aspetta il suo processo padre."""
    event = _k32.OpenEventW(0x0002, False, f'ap{pid}_shutdown')
    if not event:
        return False
    ok = bool(_k32.SetEvent(event))
    _k32.CloseHandle(event)
    return ok


def process_path(pid: int) -> str:
    handle = _k32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ''
    size, buf = wt.DWORD(1024), ctypes.create_unicode_buffer(1024)
    ok = _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
    _k32.CloseHandle(handle)
    return buf.value if ok else ''


def processes_in(folder: str) -> list[str]:
    """Nomi dei programmi in esecuzione che stanno dentro una cartella."""
    base = os.path.normcase(os.path.abspath(folder)).rstrip('\\') + '\\'
    pids, got = (wt.DWORD * 16384)(), wt.DWORD()
    if not ctypes.WinDLL('psapi').EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got)):
        return []
    paths = (process_path(pid) for pid in pids[:got.value // 4] if pid)
    return sorted({os.path.basename(p) for p in paths if os.path.normcase(p).startswith(base)})


class _RmProcess(ctypes.Structure):
    _fields_ = [('pid', wt.DWORD), ('started', wt.FILETIME), ('name', ctypes.c_wchar * 256),
                ('service', ctypes.c_wchar * 64), ('type', ctypes.c_int), ('status', wt.ULONG),
                ('session', wt.DWORD), ('restartable', wt.BOOL)]


def who_uses(paths: list[str]) -> list[str]:
    """Nomi dei programmi che tengono aperti dei file (Restart Manager)."""
    if not paths:
        return []
    rm, handle = ctypes.WinDLL('rstrtmgr'), wt.DWORD()
    if rm.RmStartSession(ctypes.byref(handle), 0, ctypes.create_unicode_buffer(33)):
        return []
    try:
        if rm.RmRegisterResources(handle, len(paths), (wt.LPCWSTR * len(paths))(*paths), 0, None, 0, None):
            return []
        need, n, why, found = wt.UINT(), wt.UINT(64), wt.DWORD(), (_RmProcess * 64)()
        if rm.RmGetList(handle, ctypes.byref(need), ctypes.byref(n), found, ctypes.byref(why)):
            return []
        return sorted({os.path.basename(process_path(p.pid)) or p.name for p in found[:n.value]})
    finally:
        rm.RmEndSession(handle)


def _listeners(family: int):
    """(porta, pid) dei server TCP in ascolto."""
    api = ctypes.WinDLL('iphlpapi').GetExtendedTcpTable
    size = wt.DWORD(0)
    api(None, ctypes.byref(size), False, family, 3, 0)          # TCP_TABLE_OWNER_PID_LISTENER
    buf = ctypes.create_string_buffer(size.value + 4096)
    size = wt.DWORD(len(buf))
    if api(buf, ctypes.byref(size), False, family, 3, 0):
        return
    row, port_at, pid_at = (24, 8, 20) if family == socket.AF_INET else (56, 20, 52)
    for i in range(struct.unpack_from('<I', buf, 0)[0]):
        base = 4 + i * row
        yield struct.unpack_from('>H', buf, base + port_at)[0], struct.unpack_from('<I', buf, base + pid_at)[0]


def port_owner(port: int) -> str | None:
    """Chi occupa la porta: nome del programma, '?' se sconosciuto, None se libera."""
    for family in (socket.AF_INET, socket.AF_INET6):
        for p, pid in _listeners(family):
            if p == port:
                return os.path.basename(process_path(pid)) or ('Windows (http.sys)' if pid == 4 else '?')
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(('127.0.0.1', port))
        except OSError:
            return '?'
    return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]
