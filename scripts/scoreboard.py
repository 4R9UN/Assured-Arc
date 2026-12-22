#!/usr/bin/env python3
"""Run the approved scoreboard and write a verification receipt only on full success."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, time_ns
from typing import Any


CHECK_ID = re.compile(r"^[a-z0-9-]{1,64}$")
SAFE_ARG = re.compile(r"^[A-Za-z0-9_.=+/-]{1,180}$")
NONCE = re.compile(r"^[a-f0-9]{32}$")
SNAPSHOT_TIMEOUT_SECONDS = 2


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict) or not isinstance(value.get("checks"), list):
        raise ValueError("Scoreboard config must contain a checks array.")
    return value


def _approved_command(argv: list[Any], config_dir: Path, allow_root: Path) -> list[str]:
    if len(argv) < 2 or any(not isinstance(item, str) for item in argv):
        raise ValueError("Approved check argv must be a python command and a relative script.")
    if argv[0] not in {"python", "python3"}:
        raise ValueError("Approved checks may only start with python or python3.")
    script = Path(argv[1])
    if script.is_absolute() or ".." in script.parts or script.suffix != ".py":
        raise ValueError("Approved check script must be a relative Python file inside the scoreboard root.")
    target = (config_dir / script).resolve()
    try:
        target.relative_to(allow_root.resolve())
    except ValueError as exc:
        raise ValueError("Approved check script escapes the allowed root.") from exc
    if not target.is_file():
        raise ValueError("Approved check script does not exist.")
    extra: list[str] = []
    for item in argv[2:]:
        if not SAFE_ARG.fullmatch(item) or item.startswith("-"):
            raise ValueError("Approved check arguments must be literal safe tokens.")
        extra.append(item)
    return [sys.executable, str(target), *extra]


def _commands(config: Path, allow_root: Path, *, project_root: Path | None = None) -> list[tuple[str, list[str], int]]:
    spec = _load(config)
    if project_root is not None and (
        spec.get("scope") != "project"
        or config.resolve().is_relative_to(project_root)
        or allow_root.resolve().is_relative_to(project_root)
    ):
        raise ValueError("Patch verification requires an approved project scoreboard outside the repository.")
    if not spec["checks"]:
        raise ValueError("Scoreboard has no approved checks.")
    commands = []
    seen = set()
    for check in spec["checks"]:
        if not isinstance(check, dict) or not isinstance(check.get("id"), str) or not CHECK_ID.fullmatch(check["id"]):
            raise ValueError("Approved check id is missing or invalid.")
        if check["id"] in seen:
            raise ValueError("Duplicate approved check ID.")
        seen.add(check["id"])
        timeout = int(check.get("timeoutSeconds", 60))
        if timeout < 1 or timeout > 300:
            raise ValueError("Approved check timeout is outside 1-300 seconds.")
        argv = check.get("argv")
        if not isinstance(argv, list):
            raise ValueError("Approved check argv must be an array.")
        commands.append((check["id"], _approved_command(argv, config.parent, allow_root), timeout))
    return commands


def _run_checks(
    commands: list[tuple[str, list[str], int]], cwd: Path, *, diagnostics: bool = False
) -> list[dict[str, Any]]:
    results = []
    environment = os.environ.copy()
    environment.pop("ASSURED_ARC_SCOREBOARD_NONCE", None)
    environment["ASSURED_ARC_SCOREBOARD_RUNNING"] = "1"
    for check_id, command, timeout in commands:
        try:
            completed = subprocess.run(
                command, cwd=cwd, env=environment, shell=False, capture_output=True, timeout=timeout, check=False
            )
            result = {"id": check_id, "status": "pass" if completed.returncode == 0 else "fail", "exitCode": completed.returncode}
            output = completed.stderr or completed.stdout
        except subprocess.TimeoutExpired as exc:
            result = {"id": check_id, "status": "timeout", "exitCode": None}
            output = exc.stderr or exc.stdout or b""
        if diagnostics:
            result["command"] = command
            if result["status"] != "pass":
                result["diagnostic"] = output[-4096:].decode("utf-8", errors="replace")
        results.append(result)
    return results


def patch_snapshot(cwd: Path) -> tuple[Path, str]:
    deadline = monotonic() + SNAPSHOT_TIMEOUT_SECONDS

    def remaining() -> float:
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError("Patch snapshot took too long.")
        return seconds

    def git(directory: Path, *args: str) -> bytes:
        return subprocess.run(
            ["git", "-C", str(directory), *args], capture_output=True, timeout=remaining(), check=True
        ).stdout

    root = Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
    digest = hashlib.sha256()
    digest.update(git(root, "rev-parse", "--verify", "HEAD"))
    index = git(root, "ls-files", "--stage", "-z")
    if any(entry.startswith(b"160000 ") for entry in index.split(b"\0")):
        raise ValueError("Patch verification does not support repositories with submodules.")
    digest.update(index)
    files = {entry.split(b"\t", 1)[1] for entry in index.split(b"\0") if entry}
    files.update(git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"))
    for name in sorted(files):
        if not name:
            continue
        remaining()
        path = root / os.fsdecode(name)
        digest.update(name + b"\0")
        if not path.parent.resolve().is_relative_to(root):
            raise ValueError("Patch verification does not follow paths outside the repository.")
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            digest.update(b"missing\0")
            continue
        digest.update(str(mode).encode("ascii") + b"\0")
        if stat.S_ISLNK(mode):
            digest.update(hashlib.sha256(os.fsencode(os.readlink(path))).digest())
        elif stat.S_ISREG(mode):
            with path.open("rb") as stream:
                contents = hashlib.sha256()
                while chunk := stream.read(1024 * 1024):
                    remaining()
                    contents.update(chunk)
            digest.update(contents.digest())
        else:
            raise ValueError("Patch verification requires regular files or symlinks.")
    remaining()
    return root, digest.hexdigest()


def _check_set(config: Path, commands: list[tuple[str, list[str], int]]) -> str:
    digest = hashlib.sha256(config.read_bytes())
    for check_id, command, timeout in commands:
        digest.update(json.dumps([check_id, command[1:], timeout]).encode("utf-8"))
        digest.update(hashlib.sha256(Path(command[1]).read_bytes()).digest())
    return digest.hexdigest()


def patch_receipt_path(root: Path, trace_dir: Path) -> Path:
    folder = (trace_dir / "patch-receipts").resolve()
    if folder.is_relative_to(root):
        raise ValueError("Patch receipts must be stored outside the repository.")
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    return folder / f"{key}.json"


def verify_patch(config: Path, cwd: Path, allow_root: Path, trace_dir: Path) -> dict[str, Any]:
    started = time_ns()
    root, patch = patch_snapshot(cwd)
    target = patch_receipt_path(root, trace_dir)
    commands = _commands(config, allow_root, project_root=root)
    checks = _check_set(config, commands)
    results = _run_checks(commands, root, diagnostics=True)
    if patch_snapshot(root) != (root, patch) or _check_set(config, _commands(config, allow_root, project_root=root)) != checks:
        return {"status": "stale", "checks": results}
    record = {
        "schema": 1, "patch": patch, "checkSet": checks, "startedNs": started,
        "status": "pass" if all(item["status"] == "pass" for item in results) else "fail",
        "checks": [{key: item[key] for key in ("id", "status", "exitCode")} for item in results],
    }
    _write_json(target, record)
    return {**record, "checks": results}


def current_patch_receipt(
    root: Path, patch: str, config: Path, allow_root: Path, trace_dir: Path, edited_ns: int
) -> bool:
    commands = _commands(config, allow_root, project_root=root)
    receipt_path = patch_receipt_path(root, trace_dir)
    if not receipt_path.is_file() or receipt_path.stat().st_size > 65_536:
        return False
    receipt = _load(receipt_path)
    return (
        receipt.get("schema") == 1
        and receipt.get("patch") == patch
        and receipt.get("checkSet") == _check_set(config, commands)
        and type(receipt.get("startedNs")) is int
        and edited_ns <= receipt["startedNs"] <= time_ns()
        and receipt.get("status") == "pass"
        and receipt["checks"] == [
            {"id": check_id, "status": "pass", "exitCode": 0} for check_id, _, _ in commands
        ]
    )


def _write_json(target: Path, record: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(f".tmp-{os.getpid()}")
    temporary.write_text(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def run_scoreboard(config: Path, cwd: Path, allow_root: Path, session: str, trace_dir: Path, nonce: str) -> dict[str, Any]:
    if not NONCE.fullmatch(nonce):
        raise ValueError("Scoreboard nonce is missing.")
    results = _run_checks(_commands(config, allow_root), cwd)
    passed = all(item["status"] == "pass" for item in results)
    receipt = {
        "schema": 1,
        "kind": "verification-receipt",
        "source": "scoreboard",
        "nonce": nonce,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session": session,
        "status": "pass" if passed else "fail",
        "checks": results,
    }
    if passed:
        _write_json(trace_dir / "receipts" / f"verification-{session}.json", receipt)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Run approved Assured Arc verification checks.")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--cwd", required=True, type=Path)
    parser.add_argument("--allow-root", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session")
    mode.add_argument("--patch", action="store_true", help="Verify the current Git patch outside the Stop hook.")
    parser.add_argument("--trace-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.session and not re.fullmatch(r"[a-f0-9]{16}", args.session):
        print("Scoreboard rejected an invalid session id.", file=sys.stderr)
        return 2
    nonce = os.environ.get("ASSURED_ARC_SCOREBOARD_NONCE", "")
    try:
        cwd = args.cwd.expanduser().resolve()
        allow_root = args.allow_root.expanduser().resolve()
        if not cwd.is_dir():
            raise ValueError("Scoreboard workspace does not exist.")
        if args.patch:
            receipt = verify_patch(args.config.resolve(), cwd, allow_root, args.trace_dir)
            print(json.dumps(receipt))
            return 0 if receipt["status"] == "pass" else 1
        receipt = run_scoreboard(args.config, cwd, allow_root, args.session, args.trace_dir, nonce)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Scoreboard rejected the approved checks: {exc.__class__.__name__}", file=sys.stderr)
        return 2
    print(json.dumps({"status": receipt["status"], "checks": [item["id"] for item in receipt["checks"]]}))
    return 0 if receipt["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
