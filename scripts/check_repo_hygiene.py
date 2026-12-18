#!/usr/bin/env python3
"""Block private infrastructure, credentials and bulky/binary assets in Git.

Default and ``--all`` modes inspect every tracked blob for final verification.
``--staged`` inspects the complete staged blob for every added/changed path.
Only public, textual benchmark metadata belongs in this repository.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

MAX_BYTES = 5 * 1024 * 1024
PRIVATE_TERMS = (
    "meder" + ".reuter.sc",
    "meder" + ".reuter",
    "meder" + "-vps",
    "bs" + "nextgen",
    "z" + "2mini",
    "proxmox" + "1",
    "/srv/meder" + "-",
    "/home/" + "joerg",
)
PRIVATE_IP = re.compile(
    r"(?<![0-9])(?:10(?:\.[0-9]{1,3}){3}|192\.168(?:\.[0-9]{1,3}){2}|"
    r"172\.(?:1[6-9]|2[0-9]|3[01])(?:\.[0-9]{1,3}){2})(?![0-9])"
)
SECRET = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9_-]{16,}|xai-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,}|"
    r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----)",
    re.IGNORECASE,
)


def find_text_violations(path: str, text: str) -> list[str]:
    findings = []
    for term in PRIVATE_TERMS:
        if term.casefold() in text.casefold():
            findings.append(f"{path}: forbidden private infrastructure reference")
    if PRIVATE_IP.search(text):
        findings.append(f"{path}: private IP address")
    if SECRET.search(text):
        findings.append(f"{path}: credential or private-key material")
    if path.endswith(".jsonl") and re.search(r"(?:^|[\"'\s=])/(?:home|Users)/", text):
        findings.append(f"{path}: absolute home path in JSONL")
    return findings


def find_path_violations(path: str, size: int) -> list[str]:
    findings = find_text_violations(path, path)
    if path.casefold().endswith(".pdf"):
        findings.append(f"{path}: PDF assets are not versioned")
    if size > MAX_BYTES:
        findings.append(f"{path}: file exceeds 5 MiB ({size} bytes)")
    return findings


def git_lines(*args: str) -> list[str]:
    proc = subprocess.run(("git", *args), check=True, capture_output=True)
    return proc.stdout.decode("utf-8", "surrogateescape").splitlines()


def staged_paths() -> list[str]:
    return git_lines("diff", "--cached", "--name-only", "--diff-filter=ACMR")


def tracked_paths() -> list[str]:
    return git_lines("ls-files")


def blob_bytes(path: str, staged: bool) -> bytes:
    if staged:
        proc = subprocess.run(("git", "show", f":{path}"), check=True, capture_output=True)
        return proc.stdout
    return Path(path).read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="check all tracked files (default)")
    mode.add_argument("--staged", action="store_true", help="check only added/changed paths in the index")
    args = parser.parse_args()
    paths = staged_paths() if args.staged else tracked_paths()
    findings: list[str] = []
    for path in paths:
        try:
            data = blob_bytes(path, not args.all)
        except (OSError, subprocess.CalledProcessError) as exc:
            findings.append(f"{path}: unreadable ({exc})")
            continue
        findings.extend(find_path_violations(path, len(data)))
        if b"\0" in data:
            findings.append(f"{path}: binary content is not versioned")
            continue
        text = data.decode("utf-8", "replace")
        findings.extend(find_text_violations(path, text))
    if findings:
        print("REPO HYGIENE: BLOCKED", file=sys.stderr)
        for finding in sorted(set(findings)):
            print(f"- {finding}", file=sys.stderr)
        return 1
    print(f"REPO HYGIENE: OK ({len(paths)} files, 0 violations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
