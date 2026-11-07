"""Fail CI when source-controlled text contains likely live credentials.

This is a lightweight guard, not a replacement for revoking leaked keys or a
full history scanner such as gitleaks.  Values in .env.example are placeholders
and are explicitly allowed.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path


SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", "outputs"}
TEXT_SUFFIXES = {".py", ".json", ".yaml", ".yml", ".toml", ".ini", ".md", ".env", ".txt"}
PLACEHOLDERS = {
    "",
    "not-configured",
    "changeme",
    "replace-me",
    "...",
    "<redacted>",
    "sk-your-api-key-here",
    "your-api-key",
}


def _assignment_pattern() -> re.Pattern[str]:
    # Restrict source assignments to explicit upper-case configuration names;
    # ordinary function arguments such as ``api_key=api_key`` are not secrets.
    key_name = "(?:LLM|EMBEDDING|OPENAI|DEEPSEEK)_API_KEY"
    return re.compile(
        rf"(?i)\b{key_name}\b\s*(?::\s*[^=\n]+)?\s*[=:]\s*[\"']?([^\"'\s,#}}]+)"
    )


def _json_key_pattern() -> re.Pattern[str]:
    return re.compile(r'(?i)[\"\'](?:api_key|embedding_api_key)[\"\']\s*:\s*[\"\']([^\"\']+)[\"\']')


def _environment_default_pattern() -> re.Pattern[str]:
    return re.compile(
        r'(?i)(?:LLM|EMBEDDING|OPENAI|DEEPSEEK)_API_KEY[^\n]*?os\.getenv\([^,]+,\s*[\"\']([^\"\']+)[\"\']'
    )


def _token_patterns() -> list[re.Pattern[str]]:
    return [
        re.compile("s" + "k-[A-Za-z0-9_-]{20,}"),
        re.compile("AKIA" + "[A-Z0-9]{16}"),
    ]


def iter_text_files(root: Path):
    for path in root.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.name == ".env":
            # Local .env is intentionally ignored by Git.  Exposed tracked
            # files and history must be handled separately; never print local
            # secret values in CI output.
            continue
        if path.name == ".env.example":
            yield path
        elif path.suffix.lower() in TEXT_SUFFIXES:
            yield path


def scan_file(path: Path) -> list[int]:
    if path.name == ".env.example":
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return []
    findings: list[int] = []
    assignment = _assignment_pattern()
    json_key = _json_key_pattern()
    environment_default = _environment_default_pattern()
    tokens = _token_patterns()
    for number, line in enumerate(lines, 1):
        if "nosec-secret" in line:
            continue
        match = environment_default.search(line) or assignment.search(line) or json_key.search(line)
        if match:
            value = match.group(1).strip().strip("\"'").lower()
            if (
                value not in PLACEHOLDERS
                and not value.startswith("os.getenv")
                and not value.startswith("sk-xxx")
                and not value.startswith("${")
            ):
                findings.append(number)
                continue
        if any(pattern.search(line) for pattern in tokens):
            findings.append(number)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan repository text for likely credentials")
    parser.add_argument("root", nargs="?", default=".")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    findings = []
    for path in iter_text_files(root):
        for line in scan_file(path):
            findings.append(f"{path.relative_to(root)}:{line}")
    if findings:
        print("Potential live credentials found (values intentionally hidden):")
        for finding in findings:
            print(f"- {finding}")
        print("Revoke exposed credentials before removing them from source.")
        return 1
    print("Secret scan passed: no likely live credentials in current files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
