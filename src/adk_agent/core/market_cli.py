"""Declarative CLI tool assets for the market (ADR-0060). No I/O or execution."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_BARE_COMMAND = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_POSIX_ABSOLUTE = re.compile(r"^/[^\\<>|?*\x00-\x1f]*$")
_WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/][^<>\"|?*\x00-\x1f]*$")
_SHELL_META = re.compile(r"[;&|<>()`$'\"{}~*?\n\r\x00]")
_SUBCOMMAND = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_ARG_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_FLAG_NAME = re.compile(r"^--[a-z][a-z0-9-]{0,62}$")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_BINARY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_VERSION_RANGE = re.compile(r"^[0-9A-Za-z.*+<>=!~ ,-]{1,100}$")
_SECRET_REF = re.compile(r"^secret://[^\s\x00-\x1f\x7f]{1,200}\Z")

_DENIED_COMMANDS = frozenset(
    {
        "sudo",
        "su",
        "doas",
        "sh",
        "bash",
        "zsh",
        "fish",
        "dash",
        "ksh",
        "cmd",
        "powershell",
        "pwsh",
        "wscript",
        "cscript",
        "osascript",
        "python",
        "python3",
        "node",
        "perl",
        "ruby",
        "php",
        "curl",
        "wget",
        "apt",
        "apt-get",
        "dnf",
        "yum",
        "apk",
        "pacman",
        "brew",
        "choco",
        "winget",
        "scoop",
        "pip",
        "pip3",
        "env",
        "xargs",
        "npm",
        "npx",
        "yarn",
        "pnpm",
        "gem",
        "cargo",
        "go",
    }
)
_DENIED_FAMILIES = ("python", "pip", "perl", "ruby", "node", "php")
_DENIED_SUFFIXES = (".cmd", ".bat", ".ps1", ".com")
_FORBIDDEN_ENV = frozenset(
    {
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "SHELL",
        "IFS",
        "BASH_ENV",
        "ENV",
        "NODE_OPTIONS",
    }
)
_FORBIDDEN_ENV_PREFIXES = ("LD_", "DYLD_", "PYTHON", "NODE_", "GIT_")


def _basename(command: str) -> str:
    return re.split(r"[\\/]", command)[-1]


def _normalized_name(command: str) -> tuple[str, str]:
    """Return the basename and its first-dot stem after Win32 normalisation."""
    name = _basename(command).lower().rstrip(" .")
    if name.endswith(".exe"):
        name = name[:-4].rstrip(" .")
    return name, name.split(".", 1)[0]


def _check_command(value: str) -> str:
    if not value:
        raise ValueError("command is empty")
    if _SHELL_META.search(value):
        raise ValueError("command contains a shell metacharacter")
    if value.startswith("~") or "~" in value:
        raise ValueError("command must not use a home-directory shortcut")
    if value != value.rstrip(" ."):
        raise ValueError("command must not end with a dot or space")
    if not (
        _BARE_COMMAND.match(value) or _POSIX_ABSOLUTE.match(value) or _WINDOWS_ABSOLUTE.match(value)
    ):
        raise ValueError("command must be a bare name or an absolute path")
    if _WINDOWS_ABSOLUTE.match(value) and ":" in value[2:]:
        raise ValueError("command must not contain an alternate data stream")
    name, stem = _normalized_name(value)
    if name in _DENIED_COMMANDS or stem in _DENIED_COMMANDS:
        raise ValueError("command is a shell, interpreter or installer")
    if any(stem.startswith(family) for family in _DENIED_FAMILIES):
        raise ValueError("command is a shell, interpreter or installer")
    if name.endswith(_DENIED_SUFFIXES):
        raise ValueError("command must not be a Windows shell shim")
    return value


class CliBinary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    version: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not _BINARY_NAME.match(value) or _check_command(value) != value:
            raise ValueError("binary name must be a bare command name")
        return value

    @field_validator("version")
    @classmethod
    def _version(cls, value: str | None) -> str | None:
        if value is not None and not _VERSION_RANGE.match(value):
            raise ValueError("binary version range has unsupported characters")
        return value


class CliRequires(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binaries: list[CliBinary] = Field(min_length=1, max_length=32)
    os: list[Literal["linux", "darwin", "windows"]] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _unique(self) -> CliRequires:
        names = [binary.name.lower() for binary in self.binaries]
        if len(set(names)) != len(names):
            raise ValueError("requires.binaries must be unique")
        if len(set(self.os)) != len(self.os):
            raise ValueError("requires.os must be unique")
        return self


class CliValueSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["string", "integer", "boolean"] | None = None
    enum: list[Any] | None = Field(default=None, max_length=64)
    pattern: str | None = Field(default=None, max_length=200)

    @field_validator("enum")
    @classmethod
    def _enum(cls, value: list[Any] | None) -> list[Any] | None:
        if value is not None and not value:
            raise ValueError("enum must not be empty")
        for item in value or []:
            if not isinstance(item, (str, int, bool)) or item is None:
                raise ValueError("enum values must be strings, integers or booleans")
        return value

    @field_validator("pattern")
    @classmethod
    def _pattern(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error:
                raise ValueError("pattern is not a valid regular expression") from None
        return value

    @model_validator(mode="after")
    def _bounded(self) -> CliValueSpec:
        if self.type is None and self.enum is None and self.pattern is None:
            raise ValueError("a value needs type, enum or pattern")
        if self.enum is not None and self.type is not None:
            expected = {"string": str, "integer": int, "boolean": bool}[self.type]
            for item in self.enum:
                if expected is int and isinstance(item, bool):
                    raise ValueError("enum value does not match type")
                if not isinstance(item, expected):
                    raise ValueError("enum value does not match type")
        return self


class CliFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    value: CliValueSpec

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not _FLAG_NAME.match(value):
            raise ValueError("flag names must be lowercase --kebab-case")
        return value


class CliSubcommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    args: dict[str, CliValueSpec] = Field(default_factory=dict, max_length=16)
    flags: list[CliFlag] = Field(default_factory=list, max_length=32)
    read_only: Literal[True]

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not _SUBCOMMAND.match(value):
            raise ValueError("subcommand names must be lowercase kebab-case")
        return value

    @field_validator("args")
    @classmethod
    def _args(cls, value: dict[str, CliValueSpec]) -> dict[str, CliValueSpec]:
        for name in value:
            if not _ARG_NAME.match(name):
                raise ValueError("argument names must be lowercase snake_case")
        return value

    @model_validator(mode="after")
    def _unique_flags(self) -> CliSubcommand:
        names = [flag.name for flag in self.flags]
        if len(set(names)) != len(names):
            raise ValueError("flag names must be unique per subcommand")
        return self


class CliToolSpec(BaseModel):
    """The `cli.json` asset of a ``kind: cli`` market package."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    command: str
    requires: CliRequires
    subcommands: list[CliSubcommand] = Field(min_length=1, max_length=32)
    output: Literal["json", "text"]
    timeout_seconds: int = Field(ge=1, le=120)
    max_output_bytes: int = Field(ge=64 * 1024, le=4 * 1024 * 1024)
    env: dict[str, str] = Field(default_factory=dict, max_length=16)

    @field_validator("command")
    @classmethod
    def _command(cls, value: str) -> str:
        return _check_command(value)

    @field_validator("env")
    @classmethod
    def _env(cls, value: dict[str, str]) -> dict[str, str]:
        for name, secret in value.items():
            if not _ENV_NAME.match(name):
                raise ValueError("environment variable names must be uppercase identifiers")
            if name in _FORBIDDEN_ENV or name.startswith(_FORBIDDEN_ENV_PREFIXES):
                raise ValueError(f"environment variable {name!r} is reserved")
            if not _SECRET_REF.match(secret):
                raise ValueError("environment values must be secret:// references")
        return value

    @model_validator(mode="after")
    def _unique_subcommands(self) -> CliToolSpec:
        names = [command.name for command in self.subcommands]
        if len(set(names)) != len(names):
            raise ValueError("subcommand names must be unique")
        return self


__all__ = [
    "CliBinary",
    "CliFlag",
    "CliRequires",
    "CliSubcommand",
    "CliToolSpec",
    "CliValueSpec",
]
