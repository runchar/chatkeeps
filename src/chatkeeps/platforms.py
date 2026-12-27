"""Local operating-system boundaries. Paths and access rules stay out of the vault format."""

from __future__ import annotations

import os
import stat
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
