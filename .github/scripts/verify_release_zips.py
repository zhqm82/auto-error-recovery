#!/usr/bin/env python3
import hashlib
import re
import sys
import zipfile
from pathlib import Path

PREFIX = "auto-error-recovery/"
MANIFEST = PREFIX + "PACKAGE-MANIFEST.txt"
MARKET_PREFIXES = ("references/", "scripts/", "templates/")
MARKET_FILES = {"SKILL.md"}


class VerificationError(Exception):
    pass


def read_version(product):
    text = (product / "SKILL.md").read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise VerificationError("SKILL.md has no frontmatter")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise VerificationError("SKILL.md frontmatter is not closed") from None
    matches = [re.fullmatch(r"version:\s*(\d+\.\d+\.\d+)\s*", line)
               for line in lines[1:end]]
    versions = [match.group(1) for match in matches if match]
    if len(versions) != 1:
        raise VerificationError("SKILL.md must define exactly one version")
    return versions[0]


def source_files(product):
    files = {}
    for path in sorted(product.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(product).as_posix()
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        files[rel] = path
    return files


def market_files(files):
    return {rel: path for rel, path in files.items()
            if rel in MARKET_FILES or rel.startswith(MARKET_PREFIXES)}


def parse_manifest(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise VerificationError("PACKAGE-MANIFEST.txt is not UTF-8") from None
    entries = {}
    for line in text.splitlines():
        match = re.fullmatch(r"([0-9a-f]{16})  (.+)", line)
        if not match:
            raise VerificationError("malformed manifest line: " + repr(line[:80]))
        digest, rel = match.groups()
        if rel in entries:
            raise VerificationError("duplicate manifest path: " + rel)
        entries[rel] = digest
    if not entries:
        raise VerificationError("PACKAGE-MANIFEST.txt is empty")
    return entries


def verify_zip(path, expected):
    expected_names = {PREFIX + rel for rel in expected} | {MANIFEST}
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad:
                raise VerificationError("%s has a corrupt member: %s" % (path.name, bad))
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise VerificationError(path.name + " contains duplicate members")
            if any(info.is_dir() for info in infos):
                raise VerificationError(path.name + " contains directory entries")
            if set(names) != expected_names:
                missing = sorted(expected_names - set(names))
                extra = sorted(set(names) - expected_names)
                raise VerificationError(
                    "%s path mismatch; missing=%s extra=%s" %
                    (path.name, missing[:5], extra[:5]))
            entries = parse_manifest(archive.read(MANIFEST))
            if set(entries) != set(expected):
                missing = sorted(set(expected) - set(entries))
                extra = sorted(set(entries) - set(expected))
                raise VerificationError(
                    "%s manifest path mismatch; missing=%s extra=%s" %
                    (path.name, missing[:5], extra[:5]))
            for rel, source_path in expected.items():
                data = archive.read(PREFIX + rel)
                if data != source_path.read_bytes():
                    raise VerificationError(path.name + " content differs from source: " + rel)
                digest = hashlib.sha256(data).hexdigest()[:16]
                if entries[rel] != digest:
                    raise VerificationError(path.name + " manifest hash mismatch: " + rel)
    except zipfile.BadZipFile:
        raise VerificationError(path.name + " is not a valid ZIP file") from None
    return len(expected)


def verify(root):
    product = root / "auto-error-recovery"
    version = read_version(product)
    files = source_files(product)
    if not files:
        raise VerificationError("product source tree is empty")
    dist = root / "dist"
    packages = (
        (dist / ("auto-error-recovery-%s.zip" % version), files),
        (dist / ("auto-error-recovery-%s-market.zip" % version), market_files(files)),
    )
    for path, _ in packages:
        if not path.is_file():
            raise VerificationError("missing release package: " + path.name)
    current = sorted(path.name for path in dist.glob("auto-error-recovery-%s*.zip" % version))
    expected_names = sorted(path.name for path, _ in packages)
    if current != expected_names:
        raise VerificationError("unexpected current-version packages: %s" % current)
    counts = []
    for path, expected in packages:
        if not expected:
            raise VerificationError(path.name + " expects no payload files")
        counts.append((path.name, verify_zip(path, expected)))
    print("Release ZIP verification passed for version %s" % version)
    for name, count in counts:
        print("  %s: %d payload files, manifest and source bytes verified" % (name, count))


def main():
    root = Path(__file__).resolve().parents[2]
    try:
        verify(root)
    except (VerificationError, OSError) as exc:
        print("Release ZIP verification failed: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
