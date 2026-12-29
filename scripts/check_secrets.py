"""Scan tracked files and Git history without echoing matched values.

Adapted from ARYA's scripts/check_secrets.py; extended with SARVAM_API_KEY.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI/API key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("Sarvam API key", re.compile(r"\bsk_[A-Za-z0-9_-]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("Groq API key", re.compile(r"\bgsk_[A-Za-z0-9_-]{20,}\b")),
    (
        "provider credential assignment",
        re.compile(
            r"\b(?:SARVAM_API_KEY|SARVAM_AI_API_KEY|KAAM_DEMO_PASSCODE|"
            r"OPENAI_API_KEY|GROQ_API_KEY|ELEVENLABS_API_KEY)\b"
            r"\s*[:=]\s*[\"']?([A-Za-z0-9_./+=-]{8,})",
            re.IGNORECASE,
        ),
    ),
)
_EMAIL = re.compile(r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w.-])", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+|00)?\d[\d\s().-]{8,}\d(?!\w)")
_PLACEHOLDER_VALUES = {"your_api_key_here", "your_sarvam_api_key_here", "replace_me", "changeme", "placeholder", "test_key", "test-key", "secret-demo"}
_ALLOWED_EXAMPLE_PHONES = {"9820012345", "09820012345", "919820012345"}
_THREE_JS_PATH = "static/vendor/three.min.js"
_THREE_JS_MATH_CONSTANT_HASHES = frozenset(
    {
        "f807212b6748a8300fc3702322caa515edf0a6ed9bbc86e94c451e351b080c60",  # UINT32_MAX
        "972dcafa6fb4c2c88bce752fca4ab18c6bd88599330a4ad9813915b05bfbe76d",  # INT32_MAX
        "e999faef67425098bcccbf5df321403a22852ab63010f50902e17f3c168c448a",  # INT32_MAX - 1
        "a35739162e75f5ff1aac0d80ebcd2a23158148cc8bf38fc0a770119f9a28968a",  # 0x55555555
        "0e61fa510f8986b541fe372152d7d205a6c7aa8edca227210d9784e2b4fcb38f",  # sRGB coeff
        "fd3314ab1b68e99f6f3f743930ca4eaac248da8b07a2893a29fb7fa8c3059130",  # sRGB coeff frac
        "238e4639c16539fdcca9e6399d71348a8941cfc8d93e48f8709f88fe0ff9dc30",  # 1 / 12.92
        "613dacf91fb47662015092df0b44482523fa61433b234abe24854305dc3761f3",  # 1 / 12.92 frac
        "f42c607204f75d63448286b380755eb330cb34c248ec0bb281c6ae161dd798a7",  # 1 / 1.055
        "c924d6d140c8f30c4a19519e7a6bd671e7a76d4b08dc98d0a515e8d817d5d055",  # 1 / 1.055 frac
    }
)


def _is_placeholder(value: str) -> bool:
    candidate = value.strip().strip("\"'").casefold()
    return (
        not candidate
        or candidate.startswith(("your_", "<", "${", "os.getenv"))
        or candidate in _PLACEHOLDER_VALUES
    )


def scan_text(text: str, *, path: str | None = None) -> set[str]:
    """Return finding categories only; never return the matched content."""
    findings: set[str] = set()
    for label, pattern in _SECRET_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(1) if label == "provider credential assignment" else match.group(0)
            if not _is_placeholder(value):
                findings.add(label)

    for match in _EMAIL.finditer(text):
        address = match.group(0)
        domain = address.rsplit("@", 1)[1].casefold()
        if domain not in {"example.com", "example.org", "example.net"} and not domain.endswith((".test", ".invalid")):
            findings.add("email address")

    for match in _PHONE.finditer(text):
        raw = match.group(0)
        if path == _THREE_JS_PATH and hashlib.sha256(raw.encode("utf-8")).hexdigest() in _THREE_JS_MATH_CONSTANT_HASHES:
            continue
        digits = re.sub(r"\D", "", raw).translate(str.maketrans("०१२३४५६७८९", "0123456789"))
        is_obvious_sequence = any(
            sequence in digits for sequence in ("0123456789", "1234567890", "0987654321", "9876543210")
        )
        if (
            10 <= len(digits) <= 15
            and "55501" not in digits
            and digits not in _ALLOWED_EXAMPLE_PHONES
            and not is_obvious_sequence
        ):
            findings.add("phone number")
    return findings


def _tracked_paths() -> list[Path]:
    result = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True)
    return [ROOT / item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def _scan_current() -> list[tuple[str, str]]:
    findings: list[tuple[str, str]] = []
    for path in _tracked_paths():
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\0" in raw:
            continue
        relative = path.relative_to(ROOT).as_posix()
        for line_number, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
            for label in sorted(scan_text(line, path=relative)):
                findings.append((f"{relative}:{line_number}", label))
    return findings


def _scan_history() -> list[tuple[str, str]]:
    rev = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True)
    if rev.returncode != 0:
        return []
    command = ["git", "log", "--all", "--patch", "--no-color", "--no-ext-diff", "--no-textconv"]
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    findings: set[tuple[str, str]] = set()
    commit = "unknown"
    path = "unknown"
    assert process.stdout is not None
    for line in process.stdout:
        if line.startswith("commit "):
            commit = line[7:19]
        elif line.startswith("+++ b/"):
            path = line[6:].strip()
        elif line.startswith("--- a/"):
            path = line[6:].strip()
        elif line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            for label in scan_text(line[1:], path=path):
                findings.add((f"{commit}:{path}", label))
    if process.wait():
        raise RuntimeError("Could not scan Git history; `git log --patch` failed.")
    return sorted(findings)


def _print_findings(findings: Iterable[tuple[str, str]], source: str) -> int:
    rows = sorted(set(findings))
    for location, category in rows:
        print(f"{source}: {location}: possible {category} (value hidden)")
    return len(rows)


def main() -> int:
    current_count = _print_findings(_scan_current(), "tracked")
    history_count = _print_findings(_scan_history(), "history")
    if current_count or history_count:
        print(f"Secret scan failed: {current_count} tracked and {history_count} historical finding(s).")
        return 1
    print("Secret scan passed: no configured secret, email, or phone patterns found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
