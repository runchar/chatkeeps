"""Local operating-system boundaries. Paths and access rules stay out of the vault format."""

from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from pathlib import Path


def linked(path: Path) -> bool:
    """Also reject NTFS directory junctions and reparse points on Python 3.11."""
    if os.name != "nt":
        return path.is_symlink()
    try:
        return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except FileNotFoundError:
        return False


def _user_sid():
    import win32api
    import win32con
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        return win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    finally:
        token.Close()


def protect_new(path: Path) -> None:
    """Confine a newly created directory or empty temporary file to the current Windows user."""
    if os.name != "nt":
        return
    import ntsecuritycon
    import pywintypes
    import win32con
    import win32security as sec

    from .common import KeepsError

    try:
        dacl = sec.ACL()
        flags = win32con.OBJECT_INHERIT_ACE | win32con.CONTAINER_INHERIT_ACE if path.is_dir() else 0
        dacl.AddAccessAllowedAceEx(
            sec.ACL_REVISION, flags, ntsecuritycon.FILE_ALL_ACCESS, _user_sid()
        )
        sec.SetNamedSecurityInfo(
            str(path),
            sec.SE_FILE_OBJECT,
            sec.DACL_SECURITY_INFORMATION | sec.PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            dacl,
            None,
        )
    except pywintypes.error as exc:
        raise KeepsError(
            "Cannot set private Windows permissions. Choose a local NTFS directory."
        ) from exc


def check_private(path: Path) -> None:
    """Reject a credential readable by other users instead of relying on Windows mode bits."""
    from .common import KeepsError

    if linked(path) or not path.is_file():
        raise KeepsError("Choose a regular, private file.")
    if os.name != "nt":
        if path.stat().st_mode & 0o077:
            raise KeepsError("Restrict this file to its owner (chmod 600).")
        return

    import pywintypes
    import win32security as sec

    try:
        allowed = {sec.ConvertSidToStringSid(_user_sid()), "S-1-5-18", "S-1-5-32-544"}
        descriptor = sec.GetNamedSecurityInfo(
            str(path),
            sec.SE_FILE_OBJECT,
            sec.DACL_SECURITY_INFORMATION | sec.OWNER_SECURITY_INFORMATION,
        )
        dacl = descriptor.GetSecurityDescriptorDacl()
        if (
            dacl is None
            or sec.ConvertSidToStringSid(descriptor.GetSecurityDescriptorOwner()) not in allowed
        ):
            raise KeepsError("Use a private Windows credential owned by your account.")
        for index in range(dacl.GetAceCount()):
            ace = dacl.GetAce(index)
            if ace[0][0] == sec.ACCESS_DENIED_ACE_TYPE:
                continue
            if (
                ace[0][0] != sec.ACCESS_ALLOWED_ACE_TYPE
                or sec.ConvertSidToStringSid(ace[-1]) not in allowed
            ):
                raise KeepsError("Restrict Windows file permissions to your account.")
    except pywintypes.error as exc:
        raise KeepsError("Could not verify Windows credential permissions.") from exc


def default_vault() -> Path:
    if override := os.environ.get("CHATKEEPS_HOME"):
        return Path(override)
    if os.name == "nt":
        folder = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return folder / "ChatKeeps" / "Vault"
    return Path("~/.local/share/chatkeeps")


def client_args(path: Path, *, frozen: bool) -> list[str]:
    return (["mcp"] if frozen else ["-I", "-m", "chatkeeps.mcp_server"]) + ["--client", str(path)]


@contextmanager
def prompt_stream(payload: bytes):
    """Give a trusted classifier a readable path without writing the prompt to disk."""
    if os.name != "nt":
        yield "/dev/stdin", payload
        return

    import secrets
    import threading

    import ntsecuritycon
    import pywintypes
    import win32con
    import win32file
    import win32pipe
    import win32security as sec

    # Restrict the pipe to the owner and reject remote clients. The identifier
    # on the command line is random and contains no part of the statement.
    path = r"\\.\pipe\chatkeeps-" + secrets.token_hex(24)
    try:
        access = sec.ACL()
        access.AddAccessAllowedAceEx(
            sec.ACL_REVISION, 0, ntsecuritycon.FILE_ALL_ACCESS, _user_sid()
        )
        security = pywintypes.SECURITY_ATTRIBUTES()
        security.SECURITY_DESCRIPTOR.SetSecurityDescriptorDacl(1, access, 0)
        security.bInheritHandle = False
        pipe = win32pipe.CreateNamedPipe(
            path,
            win32pipe.PIPE_ACCESS_OUTBOUND | 0x00080000,  # FILE_FLAG_FIRST_PIPE_INSTANCE
            win32pipe.PIPE_TYPE_BYTE
            | win32pipe.PIPE_WAIT
            | 0x00000008,  # PIPE_REJECT_REMOTE_CLIENTS
            1,
            16384,
            16384,
            5000,
            security,
        )
    except pywintypes.error as exc:
        raise OSError("Could not create a private prompt pipe.") from exc
    cancelled = threading.Event()
    delivered = threading.Event()

    def send():
        try:
            try:
                win32pipe.ConnectNamedPipe(pipe, None)
            except pywintypes.error as exc:
                if exc.winerror != 535:  # ERROR_PIPE_CONNECTED
                    raise
            if not cancelled.is_set():
                win32file.WriteFile(pipe, payload)
                win32file.FlushFileBuffers(pipe)
                delivered.set()
        except pywintypes.error:
            pass
        finally:
            pipe.Close()

    writer = threading.Thread(target=send, daemon=True)
    writer.start()
    try:
        yield path, None
    finally:
        # If the program exits before opening its input, wake the writer.
        cancelled.set()
        if writer.is_alive() and not delivered.is_set():
            try:
                handle = win32file.CreateFile(
                    path, win32con.GENERIC_READ, 0, None, win32con.OPEN_EXISTING, 0, None
                )
                handle.Close()
            except pywintypes.error:
                pass
        writer.join(timeout=1)
    if not delivered.is_set():
        raise OSError("The classifier did not consume its private input.")
