#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""auto-error-recovery 1.15.0: create and check self-contained proof bundles without executing recorded commands."""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

SCHEMA_VERSION = 1
TOOL_ID = "release-restore/1"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)
DEFAULT_MAX_MEMBERS = 10000
DEFAULT_MAX_EXPANDED = 512 * 1024 * 1024
DEFAULT_MAX_ARCHIVE = 512 * 1024 * 1024
DEFAULT_MAX_RATIO = 200
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
LAYOUT = ("repo", "data", "review.json", "evidence", "proofs")
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL",
                    *(f"COM{i}" for i in range(1, 10)),
                    *(f"LPT{i}" for i in range(1, 10))}
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class RestoreError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def remove_tree(path):
    path = Path(path)
    if not path.exists():
        return
    for root, _, files in os.walk(path):
        for name in files:
            target = Path(root) / name
            if not target.is_symlink():
                os.chmod(target, stat.S_IWRITE)
    shutil.rmtree(path)


def is_reparse(path):
    info = path.lstat()
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def ensure_file(path, code="INPUT_NOT_FILE"):
    path = Path(path)
    if not path.exists() or is_reparse(path) or not path.is_file():
        raise RestoreError(code)
    if path.stat().st_nlink != 1:
        raise RestoreError("INPUT_HARDLINK")
    return path


def ensure_dir(path, code="INPUT_NOT_DIRECTORY"):
    path = Path(path)
    if not path.exists() or is_reparse(path) or not path.is_dir():
        raise RestoreError(code)
    return path


def member_name(raw, is_dir=False):
    if not isinstance(raw, str) or not raw or "\x00" in raw or "\\" in raw or ":" in raw:
        raise RestoreError("UNSAFE_MEMBER_NAME")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise RestoreError("ABSOLUTE_MEMBER_NAME")
    value = raw[:-1] if is_dir and raw.endswith("/") else raw
    parts = value.split("/")
    if not value or any(part in ("", ".", "..") for part in parts):
        raise RestoreError("UNSAFE_MEMBER_PATH")
    for part in parts:
        if part.endswith((" ", ".")) or part.split(".")[0].upper() in WINDOWS_RESERVED:
            raise RestoreError("UNSAFE_WINDOWS_NAME")
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts:
        raise RestoreError("UNSAFE_MEMBER_PATH")
    return value


def validate_entries(entries, max_members, max_expanded):
    if not isinstance(entries, dict) or not entries or len(entries) > max_members:
        raise RestoreError("MEMBER_COUNT_LIMIT")
    folded = set()
    files = set()
    expanded = 0
    for name, row in entries.items():
        safe = member_name(name)
        if safe != name or name.casefold() in folded:
            raise RestoreError("DUPLICATE_OR_CASE_COLLISION")
        folded.add(name.casefold())
        if not isinstance(row, dict) or set(row) != {"kind", "size", "sha256"}:
            raise RestoreError("INVALID_MANIFEST_ENTRY")
        kind, size, digest = row["kind"], row["size"], row["sha256"]
        if kind not in ("file", "dir") or not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise RestoreError("INVALID_MANIFEST_ENTRY")
        if kind == "dir":
            if size != 0 or digest is not None:
                raise RestoreError("INVALID_MANIFEST_ENTRY")
        else:
            if not isinstance(digest, str) or not HEX64.fullmatch(digest):
                raise RestoreError("INVALID_MANIFEST_ENTRY")
            files.add(name)
            expanded += size
            if expanded > max_expanded:
                raise RestoreError("EXPANDED_SIZE_LIMIT")
    for name in files:
        parts = name.split("/")
        for index in range(1, len(parts)):
            if "/".join(parts[:index]) in files:
                raise RestoreError("FILE_DIRECTORY_COLLISION")


def manifest_tree(root, max_members=DEFAULT_MAX_MEMBERS, max_expanded=DEFAULT_MAX_EXPANDED):
    root = ensure_dir(root, "SOURCE_NOT_DIRECTORY")
    entries = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        member_name(rel)
        info = path.lstat()
        if is_reparse(path):
            raise RestoreError("SOURCE_LINK_OR_REPARSE")
        if stat.S_ISDIR(info.st_mode):
            entries[rel] = {"kind": "dir", "size": 0, "sha256": None}
        elif stat.S_ISREG(info.st_mode):
            entries[rel] = {"kind": "file", "size": info.st_size, "sha256": file_sha(path)}
        else:
            raise RestoreError("SOURCE_SPECIAL_FILE")
    validate_entries(entries, max_members, max_expanded)
    return entries


def strict_json(data, code="INVALID_JSON"):
    if data.startswith(b"\xef\xbb\xbf"):
        raise RestoreError(code)
    try:
        text = data.decode("utf-8")
        pairs = {}

        def no_duplicates(items):
            value = {}
            for key, item in items:
                if key in value:
                    raise ValueError("duplicate key")
                value[key] = item
            return value

        def no_constant(value):
            raise ValueError("non-finite number")

        return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=no_constant)
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        raise RestoreError(code) from exc


def load_manifest(path, max_members=DEFAULT_MAX_MEMBERS, max_expanded=DEFAULT_MAX_EXPANDED):
    path = ensure_file(path, "MANIFEST_NOT_FILE")
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise RestoreError("MANIFEST_TOO_LARGE")
    value = strict_json(path.read_bytes(), "INVALID_MANIFEST")
    required = {"schema_version", "tool", "layout", "proof_path", "entries", "archives"}
    if not isinstance(value, dict) or set(value) != required:
        raise RestoreError("INVALID_MANIFEST")
    if value["schema_version"] != SCHEMA_VERSION or value["tool"] != TOOL_ID:
        raise RestoreError("UNSUPPORTED_MANIFEST")
    if value["layout"] != list(LAYOUT):
        raise RestoreError("UNSUPPORTED_LAYOUT")
    proof_path = value["proof_path"]
    if not isinstance(proof_path, str) or not proof_path.startswith("proofs/"):
        raise RestoreError("INVALID_PROOF_PATH")
    member_name(proof_path)
    validate_entries(value["entries"], max_members, max_expanded)
    archives = value["archives"]
    if not isinstance(archives, dict) or not archives or set(archives) - {"zip", "tar"}:
        raise RestoreError("INVALID_MANIFEST")
    for kind, row in archives.items():
        if kind not in ("zip", "tar") or not isinstance(row, dict) or set(row) != {"name", "bytes", "sha256"}:
            raise RestoreError("INVALID_MANIFEST")
        name = row["name"]
        if not isinstance(name, str) or "/" in name or "\\" in name:
            raise RestoreError("INVALID_ARCHIVE_NAME")
        member_name(name)
        if (not isinstance(row["bytes"], int) or isinstance(row["bytes"], bool) or row["bytes"] < 0
                or not isinstance(row["sha256"], str) or not HEX64.fullmatch(row["sha256"])):
            raise RestoreError("INVALID_MANIFEST")
    return value


def copy_tree(source, destination):
    source = ensure_dir(source, "SOURCE_NOT_DIRECTORY")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        target = destination / rel
        info = path.lstat()
        if is_reparse(path):
            raise RestoreError("SOURCE_LINK_OR_REPARSE")
        if stat.S_ISDIR(info.st_mode):
            target.mkdir(parents=True, exist_ok=True)
        elif stat.S_ISREG(info.st_mode):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        else:
            raise RestoreError("SOURCE_SPECIAL_FILE")


def tree_snapshot(root):
    root = Path(root)
    if not root.exists():
        return {"exists": False}
    if is_reparse(root):
        raise RestoreError("INPUT_LINK_OR_REPARSE")
    rows = {}
    if root.is_file():
        info = root.lstat()
        return {"exists": True, "kind": "file", "size": info.st_size,
                "mtime_ns": info.st_mtime_ns, "sha256": file_sha(root)}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        info = path.lstat()
        if is_reparse(path):
            raise RestoreError("INPUT_LINK_OR_REPARSE")
        rows[rel] = {"kind": "dir" if stat.S_ISDIR(info.st_mode) else "file",
                     "size": info.st_size, "mtime_ns": info.st_mtime_ns,
                     "sha256": None if stat.S_ISDIR(info.st_mode) else file_sha(path)}
    return {"exists": True, "kind": "dir", "rows": rows}


def write_zip(root, path, entries):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, row in sorted(entries.items()):
            info = zipfile.ZipInfo(name + ("/" if row["kind"] == "dir" else ""), FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            mode = stat.S_IFDIR if row["kind"] == "dir" else stat.S_IFREG
            info.external_attr = (mode | (0o755 if row["kind"] == "dir" else 0o644)) << 16
            data = b"" if row["kind"] == "dir" else (Path(root) / name).read_bytes()
            archive.writestr(info, data)


def write_tar(root, path, entries):
    with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as archive:
        for name, row in sorted(entries.items()):
            info = tarfile.TarInfo(name + ("/" if row["kind"] == "dir" else ""))
            info.mtime = 0
            info.uid = info.gid = 0
            info.mode = 0o755 if row["kind"] == "dir" else 0o644
            if row["kind"] == "dir":
                info.type = tarfile.DIRTYPE
                info.size = 0
                archive.addfile(info)
            else:
                data = (Path(root) / name).read_bytes()
                info.type = tarfile.REGTYPE
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))


def create_bundle(args):
    output = ensure_dir(args.output_dir, "OUTPUT_DIRECTORY_NOT_FOUND")
    repo = ensure_dir(args.repo)
    data = ensure_dir(args.data_dir)
    evidence = ensure_dir(args.evidence)
    proofs = ensure_dir(args.proofs)
    review = ensure_file(args.review)
    proof_rel = args.proof
    member_name(proof_rel)
    if not proof_rel.startswith("proofs/"):
        raise RestoreError("INVALID_PROOF_PATH")
    proof_source = proofs / Path(proof_rel).relative_to("proofs")
    ensure_file(proof_source, "PROOF_NOT_FILE")
    if args.format not in ("both", "zip", "tar"):
        raise RestoreError("UNSUPPORTED_FORMAT")
    output_resolved = output.resolve()
    for source in (repo, data, evidence, proofs):
        if path_within(output_resolved, source.resolve()):
            raise RestoreError("OUTPUT_INSIDE_INPUT")
    inputs = (repo, data, evidence, proofs, review)
    before = tuple(tree_snapshot(path) for path in inputs)
    formats = ("zip", "tar") if args.format == "both" else (args.format,)
    manifest_name = "%s.manifest.json" % args.name
    targets = {kind: output / ("%s.%s" % (args.name, kind)) for kind in formats}
    manifest_target = output / manifest_name
    owned = []
    stage = None
    try:
        for target in [*targets.values(), manifest_target]:
            try:
                descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError as exc:
                raise RestoreError("OUTPUT_EXISTS") from exc
            owned.append(target)
            os.close(descriptor)
        stage = Path(tempfile.mkdtemp(prefix=".release-restore-create-", dir=str(output)))
        bundle = stage / "bundle"
        bundle.mkdir()
        copy_tree(repo, bundle / "repo")
        copy_tree(data, bundle / "data")
        copy_tree(evidence, bundle / "evidence")
        copy_tree(proofs, bundle / "proofs")
        shutil.copy2(review, bundle / "review.json")
        entries = manifest_tree(bundle, args.max_members, args.max_expanded_bytes)
        archives = {}
        for kind in formats:
            name = "%s.%s" % (args.name, kind)
            temp_archive = stage / name
            if kind == "zip":
                write_zip(bundle, temp_archive, entries)
            else:
                write_tar(bundle, temp_archive, entries)
            if temp_archive.stat().st_size > DEFAULT_MAX_ARCHIVE:
                raise RestoreError("ARCHIVE_SIZE_LIMIT")
            archives[kind] = {"name": name, "bytes": temp_archive.stat().st_size,
                              "sha256": file_sha(temp_archive)}
        manifest = {"schema_version": SCHEMA_VERSION, "tool": TOOL_ID,
                    "layout": list(LAYOUT), "proof_path": proof_rel,
                    "entries": entries, "archives": archives}
        manifest_data = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        temp_manifest = stage / manifest_name
        temp_manifest.write_bytes(manifest_data)
        if tuple(tree_snapshot(path) for path in inputs) != before:
            raise RestoreError("INPUT_CHANGED_DURING_CREATE")
        for kind in formats:
            os.replace(stage / archives[kind]["name"], targets[kind])
        os.replace(temp_manifest, manifest_target)
        return {"ok": True, "passed": True, "archives": archives,
                "manifest": manifest_name, "members": len(entries),
                "inputs_unchanged": True}
    except BaseException:
        for target in owned:
            try:
                if target.exists() or target.is_symlink():
                    target.unlink()
            except OSError:
                pass
        raise
    finally:
        if stage is not None:
            remove_tree(stage)


def inspect_archive(path, max_members, max_expanded, max_ratio, expected_kind=None):
    path = ensure_file(path, "ARCHIVE_NOT_FILE")
    if path.stat().st_size > DEFAULT_MAX_ARCHIVE:
        raise RestoreError("ARCHIVE_SIZE_LIMIT")
    if expected_kind not in (None, "zip", "tar"):
        raise RestoreError("INVALID_ARCHIVE_KIND")
    if expected_kind is None:
        expected_kind = "tar" if tarfile.is_tarfile(path) else "zip"
    zip_candidate = expected_kind == "zip"
    if zip_candidate:
        if not zipfile.is_zipfile(path):
            raise RestoreError("UNREADABLE_ZIP")
        try:
            rows = []
            seen = set()
            with zipfile.ZipFile(path, "r") as archive:
                for info in archive.infolist():
                    name = member_name(info.filename, info.is_dir())
                    if name in seen:
                        raise RestoreError("DUPLICATE_MEMBER")
                    seen.add(name)
                    mode = info.external_attr >> 16
                    kind = "dir" if info.is_dir() else "file"
                    if stat.S_ISLNK(mode) or (mode and not stat.S_ISDIR(mode) and not stat.S_ISREG(mode)):
                        raise RestoreError("LINK_OR_SPECIAL_MEMBER")
                    if info.file_size < 0 or info.file_size > max_expanded:
                        raise RestoreError("EXPANDED_SIZE_LIMIT")
                    if info.compress_size and info.file_size / info.compress_size > max_ratio:
                        raise RestoreError("COMPRESSION_RATIO_LIMIT")
                    rows.append({"name": name, "kind": kind, "size": info.file_size})
            validate_member_rows(rows, max_members, max_expanded)
            return "zip", rows
        except RestoreError:
            raise
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError) as exc:
            raise RestoreError("UNREADABLE_ZIP") from exc
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            handle.seek(max(0, size - 1024))
            tail = handle.read()
        if size < 1024 or len(tail) != 1024 or any(tail):
            raise RestoreError("TAR_END_MARKER_MISSING")
        rows = []
        seen = set()
        with tarfile.open(path, "r:*") as archive:
            for info in archive.getmembers():
                name = member_name(info.name, info.isdir())
                if name in seen:
                    raise RestoreError("DUPLICATE_MEMBER")
                seen.add(name)
                if info.issym() or info.islnk():
                    raise RestoreError("LINK_MEMBER")
                if info.isdir():
                    kind = "dir"
                elif info.isfile():
                    kind = "file"
                else:
                    raise RestoreError("SPECIAL_MEMBER")
                if info.size < 0 or info.size > max_expanded:
                    raise RestoreError("EXPANDED_SIZE_LIMIT")
                rows.append({"name": name, "kind": kind, "size": info.size})
        validate_member_rows(rows, max_members, max_expanded)
        return "tar", rows
    except RestoreError:
        raise
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise RestoreError("UNREADABLE_TAR") from exc


def validate_member_rows(rows, max_members, max_expanded):
    if len(rows) > max_members:
        raise RestoreError("MEMBER_COUNT_LIMIT")
    entries = {row["name"]: {"kind": row["kind"], "size": row["size"], "sha256": None}
               for row in rows}
    for row in rows:
        if row["kind"] == "file":
            entries[row["name"]]["sha256"] = "0" * 64
    validate_entries(entries, max_members, max_expanded)


def compare_rows(expected, actual):
    left = {name: (row["kind"], row["size"]) for name, row in expected.items()}
    right = {row["name"]: (row["kind"], row["size"]) for row in actual}
    return {"missing": sorted(set(left) - set(right)),
            "extra": sorted(set(right) - set(left)),
            "changed": sorted(name for name in set(left) & set(right) if left[name] != right[name]),
            "same": left == right}


def read_member(archive, info, limit):
    source = archive.open(info) if isinstance(archive, zipfile.ZipFile) else archive.extractfile(info)
    if source is None:
        raise RestoreError("MISSING_MEMBER_PAYLOAD")
    with source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise RestoreError("EXPANDED_SIZE_LIMIT")
    return data


def extract_bundle(path, destination, manifest, archive_sha, max_members, max_expanded, max_ratio,
                   expected_kind=None):
    path = ensure_file(path, "ARCHIVE_NOT_FILE")
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise RestoreError("DESTINATION_EXISTS")
    if file_sha(path) != archive_sha:
        raise RestoreError("ARCHIVE_HASH_MISMATCH")
    kind, rows = inspect_archive(path, max_members, max_expanded, max_ratio, expected_kind)
    comparison = compare_rows(manifest["entries"], rows)
    if not comparison["same"]:
        raise RestoreError("MANIFEST_MEMBER_MISMATCH")
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".release-restore-extract-", dir=str(destination.parent)))
    try:
        if kind == "zip":
            with zipfile.ZipFile(path, "r") as archive:
                for row, info in zip(rows, archive.infolist()):
                    target = stage / row["name"]
                    if row["kind"] == "dir":
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        data = read_member(archive, info, max_expanded)
                        if len(data) != row["size"]:
                            raise RestoreError("MEMBER_SIZE_MISMATCH")
                        with target.open("xb") as handle:
                            handle.write(data)
        else:
            with tarfile.open(path, "r:*") as archive:
                for row, info in zip(rows, archive.getmembers()):
                    target = stage / row["name"]
                    if row["kind"] == "dir":
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        data = read_member(archive, info, max_expanded)
                        if len(data) != row["size"]:
                            raise RestoreError("MEMBER_SIZE_MISMATCH")
                        with target.open("xb") as handle:
                            handle.write(data)
        actual = manifest_tree(stage, max_members, max_expanded)
        if actual != manifest["entries"]:
            raise RestoreError("RESTORED_HASH_MISMATCH")
        if file_sha(path) != archive_sha:
            raise RestoreError("ARCHIVE_CHANGED_DURING_RESTORE")
        os.replace(stage, destination)
        stage = None
        return {"kind": kind, "members": len(rows)}
    except RestoreError:
        raise
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError, RuntimeError) as exc:
        raise RestoreError("ARCHIVE_EXTRACTION_FAILED") from exc
    finally:
        if stage is not None and stage.exists():
            try:
                remove_tree(stage)
            except OSError as exc:
                raise RestoreError("STAGING_CLEANUP_FAILED") from exc


def isolated_environment(run_root, restored):
    runtime = run_root / "runtime"
    home = runtime / "home"
    temp = runtime / "temp"
    for path in (runtime, home, temp):
        path.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "WINDIR": os.environ.get("WINDIR", ""),
        "COMSPEC": os.environ.get("COMSPEC", ""),
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        "AER_DATA_DIR": str(restored / "data"), "HOME": str(home),
        "USERPROFILE": str(home), "TEMP": str(temp), "TMP": str(temp),
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
    }
    return {key: value for key, value in env.items() if value}, runtime


def run_checked(argv, cwd, env, timeout):
    started = time.monotonic()
    try:
        proc = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True,
                              timeout=timeout, check=False)
        return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr,
                "timed_out": False, "elapsed_seconds": round(time.monotonic() - started, 3)}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": None, "stdout": exc.stdout or b"", "stderr": exc.stderr or b"",
                "timed_out": True, "elapsed_seconds": round(time.monotonic() - started, 3)}


def parse_cli_json(result):
    if result["timed_out"]:
        raise RestoreError("COMMAND_TIMEOUT")
    if result["returncode"] != 0:
        raise RestoreError("COMMAND_NONZERO")
    try:
        return strict_json(result["stdout"], "COMMAND_OUTPUT_INVALID")
    except RestoreError:
        raise


def command_summary(name, result, passed, code=None):
    row = {"name": name, "returncode": result["returncode"],
           "timed_out": result["timed_out"], "semantic_passed": bool(passed)}
    if code:
        row["failure_code"] = code
    return row


def proof_command(report, name, argv, cwd, env, timeout, predicate):
    result = run_checked(argv, cwd, env, timeout)
    try:
        payload = parse_cli_json(result)
        passed = bool(predicate(payload))
        code = None if passed else "PROOF_SEMANTIC_FAILED"
    except RestoreError as exc:
        payload = None
        passed = False
        code = exc.code
    report["proof_commands"].append(command_summary(name, result, passed, code))
    return payload, passed, code


def git_self_containment(repo):
    git_dir = repo / ".git"
    if not git_dir.is_dir() or is_reparse(git_dir):
        raise RestoreError("GIT_NOT_SELF_CONTAINED")
    forbidden = (
        git_dir / "commondir", git_dir / "gitdir",
        git_dir / "objects" / "info" / "alternates",
    )
    for path in forbidden:
        if path.exists() or path.is_symlink():
            if "alternates" in path.parts:
                raise RestoreError("GIT_ALTERNATES_UNSAFE")
            raise RestoreError("GIT_NOT_SELF_CONTAINED")
    config = git_dir / "config"
    if not config.is_file() or is_reparse(config):
        raise RestoreError("GIT_CONFIG_UNSAFE")
    try:
        config_text = config.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise RestoreError("GIT_CONFIG_UNSAFE") from exc
    section = ""
    for line in config_text.splitlines():
        value = line.strip()
        if not value or value.startswith(("#", ";")):
            continue
        if value.startswith("[") and value.endswith("]"):
            section = value[1:-1].strip().lower()
            if section == "include" or section.startswith("includeif "):
                raise RestoreError("GIT_CONFIG_UNSAFE")
        elif re.match(r"^include(?:if)?(?:\.[a-z0-9_.-]+)?\s*=", value, re.I):
            raise RestoreError("GIT_CONFIG_UNSAFE")
    objects = git_dir / "objects"
    ensure_dir(objects, "GIT_NOT_SELF_CONTAINED")
    for path in sorted(objects.rglob("*")):
        if is_reparse(path):
            raise RestoreError("GIT_OBJECT_LINK")
        if path.is_file() and path.stat().st_nlink != 1:
            raise RestoreError("GIT_OBJECT_HARDLINK")
    for path in (git_dir / "hooks", git_dir / "info", git_dir / "refs", git_dir / "logs"):
        ensure_dir(path, "GIT_NOT_SELF_CONTAINED")


def git_integrity(repo, env, timeout):
    git_self_containment(repo)
    git = shutil.which("git")
    if not git:
        raise RestoreError("GIT_NOT_FOUND")
    argv = [git, "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
            "-c", "submodule.recurse=false", "fsck", "--full"]
    result = run_checked(argv, repo, env, timeout)
    if result["timed_out"]:
        raise RestoreError("GIT_TIMEOUT")
    if result["returncode"] != 0:
        raise RestoreError("GIT_INTEGRITY_FAILED")


def path_within(path, root):
    try:
        return os.path.commonpath([os.path.normcase(str(path)), os.path.normcase(str(root))]) == os.path.normcase(str(root))
    except ValueError:
        return False


def check_paths(args, archive_path, manifest_path, package_root, work_root):
    package_resolved = package_root.resolve()
    work_resolved = work_root.resolve()
    if path_within(work_resolved, package_resolved):
        raise RestoreError("WORK_ROOT_INSIDE_PACKAGE")
    if args.report:
        report = Path(args.report)
        report_resolved = report.resolve()
        if path_within(report_resolved, package_resolved):
            raise RestoreError("REPORT_INSIDE_PACKAGE")
        if path_within(report_resolved, work_resolved):
            raise RestoreError("REPORT_INSIDE_WORK_ROOT")
        if report_resolved in {archive_path.resolve(), manifest_path.resolve()}:
            raise RestoreError("REPORT_OVERLAPS_INPUT")
        if report.exists() or report.is_symlink():
            raise RestoreError("REPORT_EXISTS")


def check_bundle(args):
    report = {"schema_version": SCHEMA_VERSION, "tool": TOOL_ID, "ok": False, "passed": False,
              "archive": None, "manifest_sha256": None, "limits": {}, "stages": [],
              "proof_commands": [], "failures": [], "protected_inputs_unchanged": False,
              "temporary_artifacts_remaining": 0}
    run_root = None
    exit_code = 2
    try:
        archive_path = ensure_file(args.archive, "ARCHIVE_NOT_FILE")
        manifest_path = ensure_file(args.manifest, "MANIFEST_NOT_FILE")
        package_root = ensure_dir(args.package_root, "PACKAGE_ROOT_NOT_DIRECTORY")
        work_root = ensure_dir(args.work_root, "WORK_ROOT_NOT_DIRECTORY")
        cli = package_root / "scripts" / "proof_assembly.py"
        ensure_file(cli, "PROOF_CLI_NOT_FOUND")
        check_paths(args, archive_path, manifest_path, package_root, work_root)
        manifest = load_manifest(manifest_path, args.max_members, args.max_expanded_bytes)
        report["manifest_sha256"] = file_sha(manifest_path)
        archive_size = archive_path.stat().st_size
        archive_hash = file_sha(archive_path)
        matches = [kind for kind, row in manifest["archives"].items()
                   if row["bytes"] == archive_size and row["sha256"] == archive_hash]
        if len(matches) != 1:
            raise RestoreError("ARCHIVE_HASH_MISMATCH")
        kind = matches[0]
        archive_row = manifest["archives"][kind]
        kind, rows = inspect_archive(archive_path, args.max_members, args.max_expanded_bytes,
                                     args.max_compression_ratio, kind)
        report["archive"] = {"kind": kind, "bytes": archive_row["bytes"], "sha256": archive_row["sha256"]}
        report["stages"].append({"name": "archive_preflight", "passed": True})
        report["limits"] = {"members": args.max_members, "expanded_bytes": args.max_expanded_bytes,
                            "compression_ratio": args.max_compression_ratio}
        inputs_before = {"archive": tree_snapshot(archive_path), "manifest": tree_snapshot(manifest_path),
                         "package": tree_snapshot(package_root)}
        run_root = Path(tempfile.mkdtemp(prefix="release-restore-", dir=str(work_root)))
        restored = run_root / "restored"
        extract_bundle(archive_path, restored, manifest, archive_row["sha256"],
                       args.max_members, args.max_expanded_bytes, args.max_compression_ratio, kind)
        report["stages"].append({"name": "manifest_match", "passed": True})
        report["stages"].append({"name": "safe_restore", "passed": True})
        top = sorted(path.name for path in restored.iterdir())
        if top != sorted(LAYOUT):
            raise RestoreError("BUNDLE_LAYOUT_MISMATCH")
        report["stages"].append({"name": "layout", "passed": True})
        env, runtime = isolated_environment(run_root, restored)
        runtime_before = tree_snapshot(runtime)
        git_integrity(restored / "repo", env, args.timeout)
        report["stages"].append({"name": "git_integrity", "passed": True})
        restored_before = tree_snapshot(restored)
        proof_rel = manifest["proof_path"]
        proof_path = restored / proof_rel
        ensure_file(proof_path, "PROOF_NOT_FILE")
        expected_hash = file_sha(proof_path)
        assembly = run_root / "assembly"
        assembly.mkdir()
        assembled = assembly / "proof.json"
        common = ["--root", str(restored / "evidence"), "--data-dir", str(restored / "data")]
        proof_command(report, "assemble", [sys.executable, "-B", str(cli), "assemble",
                      "--review", str(restored / "review.json"), *common, "--output", str(assembled)],
                      run_root, env, args.timeout,
                      lambda value: value.get("ok") is True and assembled.is_file()
                      and file_sha(assembled) == expected_hash)
        proof_command(report, "verify", [sys.executable, "-B", str(cli), "verify",
                      "--proof", str(proof_path), "--root", str(restored / "evidence"),
                      "--repository", str(restored / "repo"), "--data-dir", str(restored / "data")],
                      run_root, env, args.timeout,
                      lambda value: value.get("ok") is True and value.get("authentic") is True
                      and value.get("complete") is True and value.get("eligible") is True)
        proof_command(report, "audit", [sys.executable, "-B", str(cli), "audit",
                      "--proof-dir", str(restored / "proofs"), "--root", str(restored / "evidence"),
                      "--repository", str(restored / "repo"), "--data-dir", str(restored / "data")],
                      run_root, env, args.timeout,
                      lambda value: value.get("ok") is True and value.get("all_authentic") is True
                      and any(row.get("status") == "current"
                              and row.get("verification", {}).get("proof_sha256") == expected_hash
                              for row in value.get("proofs", [])))
        proof_command(report, "index", [sys.executable, "-B", str(cli), "index",
                      "--proof-dir", str(restored / "proofs"), "--root", str(restored / "evidence")],
                      run_root, env, args.timeout,
                      lambda value: value.get("ok") is True and value.get("complete") is True
                      and value.get("scan_complete") is True)
        proof_command(report, "diff", [sys.executable, "-B", str(cli), "diff",
                      "--proof", str(proof_path), "--review", str(restored / "review.json"),
                      "--root", str(restored / "evidence"), "--data-dir", str(restored / "data")],
                      restored / "evidence", env, args.timeout,
                      lambda value: value.get("ok") is True and value.get("same") is True
                      and value.get("complete") is True and value.get("eligible") is True)
        inputs_after = {"archive": tree_snapshot(archive_path), "manifest": tree_snapshot(manifest_path),
                        "package": tree_snapshot(package_root)}
        unchanged = inputs_after == inputs_before and tree_snapshot(restored) == restored_before
        runtime_unchanged = tree_snapshot(runtime) == runtime_before
        report["protected_inputs_unchanged"] = bool(unchanged and runtime_unchanged)
        report["stages"].append({"name": "proof_chain", "passed": all(row["semantic_passed"] for row in report["proof_commands"])})
        report["stages"].append({"name": "inputs_unchanged", "passed": bool(unchanged and runtime_unchanged)})
        if not unchanged:
            report["failures"].append({"code": "INPUT_CHANGED", "stage": "inputs_unchanged"})
        if not runtime_unchanged:
            report["failures"].append({"code": "RUNTIME_DIRECTORY_CHANGED", "stage": "inputs_unchanged"})
        failed_commands = [row for row in report["proof_commands"] if not row["semantic_passed"]]
        for row in failed_commands:
            report["failures"].append({"code": row.get("failure_code", "PROOF_SEMANTIC_FAILED"),
                                       "stage": "proof_chain", "command": row["name"]})
        report["ok"] = True
        report["passed"] = (all(stage["passed"] for stage in report["stages"])
                            and not report["failures"] and report["protected_inputs_unchanged"])
        exit_code = 0 if report["passed"] else 1
    except RestoreError as exc:
        report["failures"].append({"code": exc.code, "stage": "preflight"})
        operational = exc.code in {
            "ARCHIVE_NOT_FILE", "MANIFEST_NOT_FILE", "PACKAGE_ROOT_NOT_DIRECTORY",
            "WORK_ROOT_NOT_DIRECTORY", "PROOF_CLI_NOT_FOUND", "GIT_NOT_FOUND",
            "WORK_ROOT_INSIDE_PACKAGE", "REPORT_INSIDE_PACKAGE",
            "REPORT_INSIDE_WORK_ROOT", "REPORT_OVERLAPS_INPUT", "REPORT_EXISTS"
        }
        report["ok"] = not operational
        exit_code = 2 if operational else 1
    except (OSError, ValueError, TypeError, KeyError) as exc:
        report["failures"].append({"code": "OPERATIONAL_ERROR", "stage": "preflight"})
        exit_code = 2
    finally:
        if run_root is not None and run_root.exists():
            try:
                remove_tree(run_root)
            except OSError:
                report["temporary_artifacts_remaining"] = 1
                report["failures"].append({"code": "CLEANUP_FAILED", "stage": "cleanup"})
                report["passed"] = False
                exit_code = 1 if exit_code == 0 else exit_code
        else:
            report["stages"].append({"name": "cleanup", "passed": True})
    if report["temporary_artifacts_remaining"] == 0 and not any(
            stage["name"] == "cleanup" for stage in report["stages"]):
        report["stages"].append({"name": "cleanup", "passed": True})
    return report, exit_code


def add_limits(parser):
    parser.add_argument("--max-members", type=int, default=DEFAULT_MAX_MEMBERS)
    parser.add_argument("--max-expanded-bytes", type=int, default=DEFAULT_MAX_EXPANDED)
    parser.add_argument("--max-compression-ratio", type=int, default=DEFAULT_MAX_RATIO)


def validate_limits(args):
    if not (1 <= args.max_members <= DEFAULT_MAX_MEMBERS):
        raise RestoreError("INVALID_MEMBER_LIMIT")
    if not (1 <= args.max_expanded_bytes <= DEFAULT_MAX_EXPANDED):
        raise RestoreError("INVALID_EXPANDED_LIMIT")
    if not (1 <= args.max_compression_ratio <= DEFAULT_MAX_RATIO):
        raise RestoreError("INVALID_RATIO_LIMIT")


def parser():
    value = argparse.ArgumentParser(description="Create or check self-contained proof restore bundles")
    sub = value.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--repo", required=True)
    create.add_argument("--data-dir", required=True)
    create.add_argument("--review", required=True)
    create.add_argument("--evidence", required=True)
    create.add_argument("--proofs", required=True)
    create.add_argument("--proof", required=True)
    create.add_argument("--output-dir", required=True)
    create.add_argument("--name", default="proof-bundle")
    create.add_argument("--format", choices=("both", "zip", "tar"), default="both")
    add_limits(create)
    check = sub.add_parser("check")
    check.add_argument("--archive", required=True)
    check.add_argument("--manifest", required=True)
    check.add_argument("--package-root", required=True)
    check.add_argument("--work-root", required=True)
    check.add_argument("--report")
    check.add_argument("--timeout", type=int, default=120)
    add_limits(check)
    return value


def emit(value):
    data = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def write_report(path, data):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise RestoreError("REPORT_EXISTS")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=path.name + ".tmp-", dir=str(path.parent))
    temp = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        if is_reparse(temp):
            raise RestoreError("REPORT_TEMP_UNSAFE")
        try:
            os.link(temp, path)
        except FileExistsError as exc:
            raise RestoreError("REPORT_EXISTS") from exc
        temp.unlink()
    finally:
        if temp.exists() or temp.is_symlink():
            temp.unlink()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        validate_limits(args)
        if args.command == "create":
            member_name(args.name)
            if "/" in args.name or "\\" in args.name:
                raise RestoreError("INVALID_BUNDLE_NAME")
            result = create_bundle(args)
            emit(result)
            return 0
        if not (1 <= args.timeout <= 3600):
            raise RestoreError("INVALID_TIMEOUT")
        result, rc = check_bundle(args)
        data = (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        blocked_report = any(row.get("code") in {
            "REPORT_INSIDE_PACKAGE", "REPORT_INSIDE_WORK_ROOT",
            "REPORT_OVERLAPS_INPUT", "REPORT_EXISTS"
        } for row in result.get("failures", []))
        if args.report and not blocked_report:
            write_report(args.report, data)
        emit(result)
        return rc
    except RestoreError as exc:
        result = {"schema_version": SCHEMA_VERSION, "tool": TOOL_ID, "ok": False,
                  "passed": False, "failures": [{"code": exc.code, "stage": "arguments"}]}
        emit(result)
        return 2
    except (OSError, ValueError, TypeError, KeyError):
        result = {"schema_version": SCHEMA_VERSION, "tool": TOOL_ID, "ok": False,
                  "passed": False, "failures": [{"code": "OPERATIONAL_ERROR", "stage": "arguments"}]}
        emit(result)
        return 2
    except Exception:
        result = {"schema_version": SCHEMA_VERSION, "tool": TOOL_ID, "ok": False,
                  "passed": False, "failures": [{"code": "OPERATIONAL_ERROR", "stage": "arguments"}]}
        emit(result)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
