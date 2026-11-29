#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""auto-error-recovery 1.15.0：检查修复证明资格；绝不执行候选命令。"""
import copy
import hashlib
import json
import os
import platform
import posixpath
import re
import shlex
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402

SCHEMA_VERSION = 1
MATERIAL_LIMIT_BYTES = 64 * 1024 * 1024
RELEASE_ROOT = os.path.dirname(SCRIPT_DIR)
DEFAULT_DATA_SUBDIR = "auto-error-recovery"

TOP_FIELDS = {
    "schema_version", "record_id", "confirmation", "fix_locator",
    "command_source", "argv", "cwd", "fixtures", "fixture_set_sha256",
    "runtime", "environment", "timeout_seconds", "oracle",
    "reverse_sample", "red_green_proof",
}
CONFIRMATION_FIELDS = {"confirmed", "evidence", "resolution"}
FIX_FIELDS = {"repository_id", "commit", "files", "patch_sha256", "patch_path"}
SOURCE_FIELDS = {"kind", "source_id", "source_sha256", "source_path"}
FIXTURE_FIELDS = {"path", "size_bytes", "sha256"}
RUNTIME_FIELDS = {
    "os_family", "interpreter_id", "runtime_version", "dependency_lock_sha256",
}
ENV_FIELDS = {"name", "value"}
ORACLE_FIELDS = {"exit_code", "stdout_sha256", "stderr_sha256", "artifacts"}
ARTIFACT_FIELDS = {"path", "sha256"}
REVERSE_FIELDS = {
    "mutation_sha256", "patch_path", "expected_exit_code", "expected_oracle_match",
}
PROOF_FIELDS = {
    "pre_fix_commit", "post_fix_commit", "runtime_id", "pre_fix_result",
    "post_fix_result", "reverse_result", "evidence_sha256", "evidence_path",
}
SOURCE_DOC_FIELDS = {"schema_version", "kind", "source_id", "record_id", "argv", "cwd"}
EVIDENCE_FIELDS = {"schema_version", "outputs"}
OUTPUT_FIELDS = {"phase", "stream", "path", "size_bytes", "sha256"}

REFUSAL_ORDER = (
    "INVALID_SCHEMA", "RECORD_NOT_FOUND", "AMBIGUOUS_IDENTITY", "NOT_CONFIRMED",
    "EMPTY_EVIDENCE", "EMPTY_RESOLUTION", "MISSING_PROVENANCE",
    "FIX_LOCATOR_MISMATCH", "UNTRUSTED_COMMAND_SOURCE", "MASKED_COMMAND",
    "MASKED_CWD", "MISSING_CWD", "INVALID_ARGV", "PARSER_DIFFERENTIAL",
    "MISSING_FIXTURE", "FIXTURE_HASH_MISMATCH", "MISSING_ORACLE",
    "AMBIGUOUS_ORACLE", "MISSING_REVERSE", "INEFFECTIVE_REVERSE",
    "NO_RED_GREEN_PROOF", "STALE_CONFIRMATION", "UNSAFE_COMMAND",
    "NON_HERMETIC", "EXTERNAL_DEPENDENCY", "RUNTIME_MISMATCH",
    "UNSUPPORTED_TARGET", "ARTIFACT_COLLISION", "NONDETERMINISTIC_RENDER",
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX40_64 = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_RECORD_ID = re.compile(r"^[0-9a-f]{12}$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DRIVE = re.compile(r"^[A-Za-z]:")
_MASK_RUN = re.compile(r"\*{4,}")
_SENSITIVE_ENV = {
    "HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "APPDATA", "LOCALAPPDATA",
    "PATH", "PATHEXT", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV",
}
_PYTHON_NAMES = {"python", "python3", "python.exe", "python3.exe", "py", "py.exe"}
_SHELL_NAMES = {
    "sh", "bash", "zsh", "dash", "cmd", "cmd.exe", "powershell",
    "powershell.exe", "pwsh", "pwsh.exe",
}
_DESTRUCTIVE_NAMES = {
    "rm", "del", "erase", "rd", "rmdir", "format", "diskpart", "dd", "mkfs",
    "mkfs.ext4", "shutdown", "reboot",
}


class ProofFailure(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"


def _pretty(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _is_hash(value, long=False):
    if not isinstance(value, str):
        return False
    return bool((_HEX40_64 if long else _HEX64).fullmatch(value))


def _pairs_no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key: %s" % key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("non-finite number: %s" % value)


def _loads_strict(data):
    if data.startswith(b"\xef\xbb\xbf"):
        raise ProofFailure("INVALID_SCHEMA")
    try:
        text = data.decode("utf-8")
        return json.loads(text, object_pairs_hook=_pairs_no_duplicates,
                          parse_constant=_reject_constant)
    except ProofFailure:
        raise
    except (UnicodeDecodeError, ValueError, TypeError) as exc:
        raise ProofFailure("INVALID_SCHEMA") from exc


def load_json_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as exc:
        raise ProofFailure("INVALID_SCHEMA") from exc


def load_json_file(path):
    data = load_json_bytes(path)
    return _loads_strict(data), data


def _safe_rel(value, allow_dot=False):
    if not isinstance(value, str) or not value or "\x00" in value:
        return None
    if "\\" in value or value.startswith("/") or _DRIVE.match(value):
        return None
    normalized = posixpath.normpath(value)
    if normalized != value:
        return None
    if normalized == ".":
        return normalized if allow_dot else None
    parts = normalized.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return normalized


def _within(path, root):
    candidate = os.path.normcase(os.path.realpath(os.path.abspath(path)))
    base = os.path.normcase(os.path.realpath(os.path.abspath(root)))
    try:
        return os.path.commonpath([candidate, base]) == base
    except ValueError:
        return False


def _read_under(root, rel, failure_code, allow_dot=False):
    safe = _safe_rel(rel, allow_dot=allow_dot)
    if safe is None:
        raise ProofFailure(failure_code)
    full = os.path.join(root, *safe.split("/"))
    if not _within(os.path.realpath(full), os.path.realpath(root)):
        raise ProofFailure(failure_code)
    try:
        with open(full, "rb") as handle:
            data = handle.read(MATERIAL_LIMIT_BYTES + 1)
    except OSError as exc:
        raise ProofFailure(failure_code) from exc
    if len(data) > MATERIAL_LIMIT_BYTES:
        raise ProofFailure("RESOURCE_LIMIT")
    return data


def _read_records(data_dir):
    path = os.path.join(data_dir or common.data_dir(), "errors.jsonl")
    records = []
    try:
        handle = open(path, "rb")
    except FileNotFoundError:
        return records
    except OSError as exc:
        raise ProofFailure("RECORD_NOT_FOUND") from exc
    with handle:
        for raw in handle:
            try:
                text = raw.decode("utf-8-sig").strip()
                if not text:
                    continue
                value = json.loads(text, object_pairs_hook=_pairs_no_duplicates,
                                   parse_constant=_reject_constant)
            except (UnicodeDecodeError, ValueError, TypeError):
                continue
            if isinstance(value, dict):
                records.append(value)
    return records


def _unknown_fields(value, allowed):
    return isinstance(value, dict) and bool(set(value) - set(allowed))


def _shape_invalid(proof):
    if not isinstance(proof, dict):
        return True
    if _unknown_fields(proof, TOP_FIELDS):
        return True
    containers = (
        ("confirmation", CONFIRMATION_FIELDS),
        ("fix_locator", FIX_FIELDS),
        ("command_source", SOURCE_FIELDS),
        ("runtime", RUNTIME_FIELDS),
        ("oracle", ORACLE_FIELDS),
        ("reverse_sample", REVERSE_FIELDS),
        ("red_green_proof", PROOF_FIELDS),
    )
    for key, allowed in containers:
        if key in proof:
            value = proof[key]
            if not isinstance(value, dict) or _unknown_fields(value, allowed):
                return True
    for key, allowed in (("fixtures", FIXTURE_FIELDS), ("environment", ENV_FIELDS)):
        if key in proof:
            value = proof[key]
            if not isinstance(value, list):
                return True
            for item in value:
                if not isinstance(item, dict) or _unknown_fields(item, allowed):
                    return True
    oracle = proof.get("oracle")
    if isinstance(oracle, dict) and "artifacts" in oracle:
        artifacts = oracle["artifacts"]
        if not isinstance(artifacts, list):
            return True
        for item in artifacts:
            if not isinstance(item, dict) or _unknown_fields(item, ARTIFACT_FIELDS):
                return True
    return False


def _current_os_family():
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return "macos"


def _masked(value):
    return isinstance(value, str) and bool(_MASK_RUN.search(value))


def _host_paths():
    home = os.path.expanduser("~")
    paths = [home, os.path.join(home, DEFAULT_DATA_SUBDIR)]
    result = []
    for path in paths:
        if path:
            result.extend([path, path.replace("\\", "/")])
    return [item for item in set(result) if item and item not in ("/", "\\")]


def _privacy_reason(data, structured=False):
    try:
        text = data.decode("utf-8") if isinstance(data, bytes) else str(data)
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else str(data)
    if any(path in text for path in _host_paths()):
        return "host path"
    scan_text = text
    if structured:
        try:
            value = json.loads(text)
        except (ValueError, TypeError):
            value = None
        if isinstance(value, (dict, list)):
            parts = []

            def collect(item, key=""):
                if isinstance(item, dict):
                    for child_key, child in item.items():
                        collect(child, child_key)
                elif isinstance(item, list):
                    for child in item:
                        collect(child, key)
                elif isinstance(item, str):
                    if key.endswith("sha256") or key in {
                        "commit", "pre_fix_commit", "post_fix_commit", "id",
                        "case_id", "identity_sha256",
                    }:
                        return
                    if key == "record_id" and _RECORD_ID.fullmatch(item):
                        return
                    if _is_hash(item, long=True):
                        return
                    parts.append(item)

            collect(value)
            scan_text = "\n".join(parts)
    if common.redact_text(scan_text)[0] != scan_text:
        return "sensitive text"
    return ""


def _unsafe_argv(argv):
    if not argv or not isinstance(argv[0], str):
        return True
    executable = posixpath.basename(argv[0].replace("\\", "/")).lower()
    if executable in _SHELL_NAMES or "powershell" in executable or executable in _DESTRUCTIVE_NAMES:
        return True
    if executable == "git" and len(argv) > 1:
        sub = argv[1]
        if sub == "reset" and "--hard" in argv[2:]:
            return True
        if sub == "clean" and any(arg.startswith("-") and "f" in arg and "d" in arg
                                  for arg in argv[2:]):
            return True
        if sub == "push" and any(arg in ("-f", "--force") or arg.startswith("--force=")
                                 for arg in argv[2:]):
            return True
    return False


def _normalize(proof):
    value = copy.deepcopy(proof)
    fix = value.get("fix_locator")
    if isinstance(fix, dict) and isinstance(fix.get("files"), list):
        fix["files"] = sorted(fix["files"])
    fixtures = value.get("fixtures")
    if isinstance(fixtures, list):
        value["fixtures"] = sorted(fixtures, key=lambda item: item.get("path", ""))
    environment = value.get("environment")
    if isinstance(environment, list):
        value["environment"] = sorted(environment, key=lambda item: item.get("name", ""))
    oracle = value.get("oracle")
    if isinstance(oracle, dict) and isinstance(oracle.get("artifacts"), list):
        oracle["artifacts"] = sorted(oracle["artifacts"], key=lambda item: item.get("path", ""))
    return value


def case_identity(proof):
    fix = proof["fix_locator"]
    source = proof["command_source"]
    identity = {
        "record_id": proof["record_id"],
        "fix_locator.commit": fix["commit"],
        "fix_locator.patch_sha256": fix["patch_sha256"],
        "command_source.source_id": source["source_id"],
        "command_source.source_sha256": source["source_sha256"],
        "argv": proof["argv"],
        "cwd": proof["cwd"],
        "fixture_set_sha256": proof["fixture_set_sha256"],
        "oracle": proof["oracle"],
        "reverse_sample.mutation_sha256": proof["reverse_sample"]["mutation_sha256"],
        "runtime": proof["runtime"],
        "red_green_proof.evidence_sha256": proof["red_green_proof"]["evidence_sha256"],
    }
    return _sha(_canonical(identity))


def render_case(proof):
    normalized = _normalize(proof)
    identity = case_identity(normalized)
    candidate = {
        "schema_version": SCHEMA_VERSION,
        "case_id": "reg_" + identity[:20],
        "identity_sha256": identity,
        "eligible": True,
        "execution_approved": False,
        "executed": False,
        "qualification": {
            "validator": "regression_proof.py",
            "source_authenticity_verified": False,
            "repository_history_verified": False,
            "runtime_execution_verified": False,
        },
        "proof": normalized,
    }
    return _pretty(candidate)


def _ordered(refusals):
    seen = set(refusals)
    known = [code for code in REFUSAL_ORDER if code in seen]
    return known + sorted(seen - set(known))


def _base_result(refusals):
    refusals = _ordered(refusals)
    return {
        "ok": not refusals,
        "eligible": not refusals,
        "primary_refusal": refusals[0] if refusals else None,
        "refusals": refusals,
        "case_id": None,
        "executed": False,
        "artifacts_written": [],
    }


def validate_proof(proof, root, data_dir=None, output=None):
    refusals = []
    if _shape_invalid(proof):
        refusals.append("INVALID_SCHEMA")
    if not isinstance(proof, dict):
        return _base_result(refusals or ["INVALID_SCHEMA"])

    required = TOP_FIELDS - {"schema_version", "record_id", "argv", "cwd", "timeout_seconds",
                             "fixture_set_sha256"}
    if any(key not in proof for key in required):
        refusals.append("MISSING_PROVENANCE")
    if type(proof.get("schema_version")) is not int or proof.get("schema_version") != SCHEMA_VERSION:
        refusals.append("INVALID_SCHEMA")

    record = None
    record_id = proof.get("record_id")
    if not isinstance(record_id, str) or not _RECORD_ID.fullmatch(record_id):
        refusals.append("RECORD_NOT_FOUND")
    else:
        try:
            matches = [item for item in _read_records(data_dir) if item.get("id") == record_id]
        except ProofFailure as exc:
            refusals.append(exc.code)
            matches = []
        if not matches:
            refusals.append("RECORD_NOT_FOUND")
        elif len(matches) > 1:
            refusals.append("AMBIGUOUS_IDENTITY")
        else:
            record = matches[0]

    confirmation = proof.get("confirmation")
    if not isinstance(confirmation, dict):
        refusals.append("MISSING_PROVENANCE")
    else:
        if confirmation.get("confirmed") is not True:
            refusals.append("NOT_CONFIRMED")
        for key, code in (("evidence", "EMPTY_EVIDENCE"), ("resolution", "EMPTY_RESOLUTION")):
            value = confirmation.get(key)
            if not isinstance(value, str) or not value.strip():
                refusals.append(code)
            elif record is not None and record.get(key) != value:
                refusals.append("NOT_CONFIRMED")
    if record is not None:
        if record.get("status") != "resolved":
            refusals.append("NOT_CONFIRMED")
        command = record.get("command")
        if record.get("command_masked") is True or _masked(command):
            refusals.append("MASKED_COMMAND")
        if not isinstance(command, str) or not command.strip():
            refusals.append("MISSING_PROVENANCE")
        cwd = record.get("cwd")
        if not isinstance(cwd, str) or not cwd.strip():
            refusals.append("MISSING_CWD")
        elif _masked(cwd):
            refusals.append("MASKED_CWD")

    fix = proof.get("fix_locator")
    fix_data = None
    if not isinstance(fix, dict):
        refusals.append("MISSING_PROVENANCE")
    else:
        valid_locator = (
            isinstance(fix.get("repository_id"), str) and bool(fix.get("repository_id", "").strip())
            and _is_hash(fix.get("commit"), long=True)
            and isinstance(fix.get("files"), list) and bool(fix.get("files"))
            and _is_hash(fix.get("patch_sha256"))
        )
        files = fix.get("files")
        if isinstance(files, list):
            safe_files = [_safe_rel(item) for item in files]
            valid_locator = valid_locator and all(safe_files) and len(set(safe_files)) == len(safe_files)
        if not valid_locator:
            refusals.append("FIX_LOCATOR_MISMATCH")
        try:
            fix_data = _read_under(root, fix.get("patch_path"), "FIX_LOCATOR_MISMATCH")
            if _sha(fix_data) != fix.get("patch_sha256"):
                refusals.append("FIX_LOCATOR_MISMATCH")
            if _privacy_reason(fix_data):
                refusals.append("NON_HERMETIC")
        except ProofFailure as exc:
            refusals.append(exc.code)

    source = proof.get("command_source")
    if not isinstance(source, dict):
        refusals.append("MISSING_PROVENANCE")
    else:
        source_ok = (
            source.get("kind") in ("captured_argv", "reviewed_reproducer")
            and isinstance(source.get("source_id"), str) and bool(source.get("source_id", "").strip())
            and _is_hash(source.get("source_sha256"))
        )
        try:
            source_data = _read_under(root, source.get("source_path"), "UNTRUSTED_COMMAND_SOURCE")
            if _sha(source_data) != source.get("source_sha256"):
                source_ok = False
            if _privacy_reason(source_data, structured=True):
                refusals.append("NON_HERMETIC")
            try:
                source_doc = _loads_strict(source_data)
            except ProofFailure:
                source_ok = False
                source_doc = None
            if not isinstance(source_doc, dict) or set(source_doc) != SOURCE_DOC_FIELDS:
                source_ok = False
            elif (type(source_doc.get("schema_version")) is not int
                    or source_doc.get("schema_version") != SCHEMA_VERSION):
                source_ok = False
            if isinstance(source_doc, dict):
                if (source_doc.get("kind") != source.get("kind")
                        or source_doc.get("source_id") != source.get("source_id")
                        or source_doc.get("record_id") != record_id
                        or source_doc.get("argv") != proof.get("argv")
                        or source_doc.get("cwd") != proof.get("cwd")):
                    source_ok = False
        except ProofFailure:
            source_ok = False
        if not source_ok:
            refusals.append("UNTRUSTED_COMMAND_SOURCE")

    argv = proof.get("argv")
    canonical_command = None
    if (not isinstance(argv, list) or not argv
            or any(not isinstance(item, str) or "\x00" in item for item in argv)
            or not argv[0].strip()):
        refusals.append("INVALID_ARGV")
    else:
        try:
            canonical_command = shlex.join(argv)
            if shlex.split(canonical_command, posix=True) != argv:
                refusals.append("PARSER_DIFFERENTIAL")
        except ValueError:
            refusals.append("INVALID_ARGV")
        if record is not None and isinstance(record.get("command"), str):
            if record["command"] != canonical_command:
                refusals.append("PARSER_DIFFERENTIAL")
        if _unsafe_argv(argv):
            refusals.append("UNSAFE_COMMAND")

    cwd = proof.get("cwd")
    cwd_safe = _safe_rel(cwd, allow_dot=True)
    if cwd_safe is None:
        refusals.append("MISSING_CWD")
    else:
        cwd_path = os.path.join(root, *cwd_safe.split("/"))
        if not os.path.isdir(cwd_path) or not _within(os.path.realpath(cwd_path), os.path.realpath(root)):
            refusals.append("MISSING_CWD")

    fixtures = proof.get("fixtures")
    fixture_rows = []
    if not isinstance(fixtures, list) or not fixtures:
        refusals.append("MISSING_FIXTURE")
    else:
        paths = []
        for item in fixtures:
            if not isinstance(item, dict):
                refusals.append("INVALID_SCHEMA")
                continue
            path = item.get("path")
            size = item.get("size_bytes")
            if (_safe_rel(path) is None or not isinstance(size, int) or isinstance(size, bool)
                    or size < 0 or not _is_hash(item.get("sha256"))):
                refusals.append("FIXTURE_HASH_MISMATCH")
                continue
            paths.append(path)
            try:
                data = _read_under(root, path, "MISSING_FIXTURE")
                if len(data) != size or _sha(data) != item["sha256"]:
                    refusals.append("FIXTURE_HASH_MISMATCH")
                if _privacy_reason(data):
                    refusals.append("NON_HERMETIC")
                fixture_rows.append({"path": path, "size_bytes": size, "sha256": item["sha256"]})
            except ProofFailure as exc:
                refusals.append(exc.code)
        if len(set(paths)) != len(paths):
            refusals.append("FIXTURE_HASH_MISMATCH")
        if fixture_rows and proof.get("fixture_set_sha256") != _sha(_canonical(
                sorted(fixture_rows, key=lambda item: item["path"]))):
            refusals.append("FIXTURE_HASH_MISMATCH")
        if not _is_hash(proof.get("fixture_set_sha256")):
            refusals.append("FIXTURE_HASH_MISMATCH")

    runtime = proof.get("runtime")
    expected_runtime_id = None
    if not isinstance(runtime, dict):
        refusals.append("MISSING_PROVENANCE")
    else:
        interpreter_id = platform.python_implementation().lower()
        runtime_version = platform.python_version()
        expected_runtime_id = "%s@%s" % (interpreter_id, runtime_version)
        if (runtime.get("os_family") != _current_os_family()
                or runtime.get("interpreter_id") != interpreter_id
                or runtime.get("runtime_version") != runtime_version
                or (runtime.get("dependency_lock_sha256") is not None
                    and not _is_hash(runtime.get("dependency_lock_sha256")))):
            refusals.append("RUNTIME_MISMATCH")

    environment = proof.get("environment")
    if not isinstance(environment, list):
        refusals.append("NON_HERMETIC")
    else:
        names = []
        for item in environment:
            if not isinstance(item, dict):
                refusals.append("INVALID_SCHEMA")
                continue
            name = item.get("name")
            value = item.get("value")
            if (not isinstance(name, str) or not _ENV_NAME.fullmatch(name)
                    or not isinstance(value, str) or "\x00" in value):
                refusals.append("NON_HERMETIC")
                continue
            names.append(name)
            if name in _SENSITIVE_ENV or _privacy_reason(value):
                refusals.append("NON_HERMETIC")
        if len(set(names)) != len(names):
            refusals.append("NON_HERMETIC")

    timeout = proof.get("timeout_seconds")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 300:
        refusals.append("RUNTIME_MISMATCH")
    if isinstance(argv, list) and argv and isinstance(runtime, dict):
        executable = posixpath.basename(argv[0].replace("\\", "/")).lower()
        if executable not in _PYTHON_NAMES and runtime.get("dependency_lock_sha256") is None:
            refusals.append("EXTERNAL_DEPENDENCY")

    oracle = proof.get("oracle")
    if not isinstance(oracle, dict):
        refusals.append("MISSING_ORACLE")
    else:
        exit_code = oracle.get("exit_code")
        stdout_hash = oracle.get("stdout_sha256")
        stderr_hash = oracle.get("stderr_sha256")
        artifacts = oracle.get("artifacts")
        if (not isinstance(exit_code, int) or isinstance(exit_code, bool)
                or (stdout_hash is not None and not _is_hash(stdout_hash))
                or (stderr_hash is not None and not _is_hash(stderr_hash))
                or not isinstance(artifacts, list)):
            refusals.append("AMBIGUOUS_ORACLE")
        if stdout_hash is None and stderr_hash is None and not artifacts:
            refusals.append("AMBIGUOUS_ORACLE")
        if isinstance(artifacts, list):
            artifact_paths = []
            for item in artifacts:
                if not isinstance(item, dict):
                    refusals.append("INVALID_SCHEMA")
                    continue
                path = item.get("path")
                if _safe_rel(path) is None or not _is_hash(item.get("sha256")):
                    refusals.append("AMBIGUOUS_ORACLE")
                    continue
                artifact_paths.append(path)
                try:
                    payload = _read_under(root, path, "AMBIGUOUS_ORACLE")
                    if _sha(payload) != item["sha256"]:
                        refusals.append("AMBIGUOUS_ORACLE")
                    if _privacy_reason(payload):
                        refusals.append("NON_HERMETIC")
                except ProofFailure as exc:
                    refusals.append(exc.code)
            if len(set(artifact_paths)) != len(artifact_paths):
                refusals.append("AMBIGUOUS_ORACLE")

    reverse = proof.get("reverse_sample")
    reverse_data = None
    if not isinstance(reverse, dict):
        refusals.append("MISSING_REVERSE")
    else:
        if (not _is_hash(reverse.get("mutation_sha256"))
                or not isinstance(reverse.get("expected_exit_code"), int)
                or isinstance(reverse.get("expected_exit_code"), bool)
                or reverse.get("expected_oracle_match") is not False):
            refusals.append("INEFFECTIVE_REVERSE")
        try:
            reverse_data = _read_under(root, reverse.get("patch_path"), "MISSING_REVERSE")
            if _sha(reverse_data) != reverse.get("mutation_sha256"):
                refusals.append("INEFFECTIVE_REVERSE")
            if fix_data is not None and reverse_data == fix_data:
                refusals.append("INEFFECTIVE_REVERSE")
            if _privacy_reason(reverse_data):
                refusals.append("NON_HERMETIC")
        except ProofFailure as exc:
            refusals.append(exc.code)

    green = proof.get("red_green_proof")
    if not isinstance(green, dict):
        refusals.append("NO_RED_GREEN_PROOF")
    else:
        if (not _is_hash(green.get("pre_fix_commit"), long=True)
                or not _is_hash(green.get("post_fix_commit"), long=True)
                or green.get("pre_fix_commit") == green.get("post_fix_commit")
                or green.get("pre_fix_result") != "FAIL"
                or green.get("post_fix_result") != "PASS"
                or green.get("reverse_result") != "FAIL"):
            refusals.append("NO_RED_GREEN_PROOF")
        if isinstance(fix, dict) and green.get("post_fix_commit") != fix.get("commit"):
            refusals.append("STALE_CONFIRMATION")
        if expected_runtime_id is not None and green.get("runtime_id") != expected_runtime_id:
            refusals.append("STALE_CONFIRMATION")
        try:
            evidence_data = _read_under(root, green.get("evidence_path"), "NO_RED_GREEN_PROOF")
            if _sha(evidence_data) != green.get("evidence_sha256"):
                refusals.append("NO_RED_GREEN_PROOF")
            if _privacy_reason(evidence_data, structured=True):
                refusals.append("NON_HERMETIC")
            try:
                manifest = _loads_strict(evidence_data)
            except ProofFailure:
                manifest = None
                refusals.append("NO_RED_GREEN_PROOF")
            if (not isinstance(manifest, dict) or set(manifest) != EVIDENCE_FIELDS
                    or type(manifest.get("schema_version")) is not int
                    or manifest.get("schema_version") != SCHEMA_VERSION
                    or not isinstance(manifest.get("outputs"), list)):
                refusals.append("NO_RED_GREEN_PROOF")
            else:
                seen = set()
                for item in manifest["outputs"]:
                    if not isinstance(item, dict) or set(item) != OUTPUT_FIELDS:
                        refusals.append("NO_RED_GREEN_PROOF")
                        continue
                    phase = item.get("phase")
                    stream = item.get("stream")
                    key = (phase, stream)
                    size = item.get("size_bytes")
                    if (phase not in ("pre_fix", "post_fix", "reverse")
                            or stream not in ("stdout", "stderr") or key in seen
                            or not isinstance(size, int) or isinstance(size, bool) or size < 0
                            or not _is_hash(item.get("sha256"))):
                        refusals.append("NO_RED_GREEN_PROOF")
                        continue
                    seen.add(key)
                    try:
                        payload = _read_under(root, item.get("path"), "NO_RED_GREEN_PROOF")
                        if len(payload) != size or _sha(payload) != item["sha256"]:
                            refusals.append("NO_RED_GREEN_PROOF")
                        if _privacy_reason(payload):
                            refusals.append("NON_HERMETIC")
                        if phase == "post_fix" and isinstance(oracle, dict):
                            expected = oracle.get(stream + "_sha256")
                            if expected is not None and expected != item["sha256"]:
                                refusals.append("NO_RED_GREEN_PROOF")
                    except ProofFailure as exc:
                        refusals.append(exc.code)
                for phase in ("pre_fix", "post_fix", "reverse"):
                    if (phase, "stdout") not in seen or (phase, "stderr") not in seen:
                        refusals.append("NO_RED_GREEN_PROOF")
        except ProofFailure as exc:
            refusals.append(exc.code)

    result = _base_result(refusals)
    if refusals:
        return result

    try:
        rendered = render_case(proof)
        if rendered != render_case(proof):
            result["refusals"] = ["NONDETERMINISTIC_RENDER"]
            result["primary_refusal"] = "NONDETERMINISTIC_RENDER"
            return result
        if _privacy_reason(rendered, structured=True):
            result["refusals"] = ["NON_HERMETIC"]
            result["primary_refusal"] = "NON_HERMETIC"
            return result
        candidate = json.loads(rendered.decode("utf-8"))
        result["case_id"] = candidate["case_id"]
        result["identity_sha256"] = candidate["identity_sha256"]
        result["rendered_sha256"] = _sha(rendered)
    except (KeyError, TypeError, ValueError) as exc:
        raise ProofFailure("INVALID_SCHEMA") from exc

    if output is not None:
        target = os.path.abspath(output)
        if (os.path.basename(target) != "case.json" or not os.path.isdir(os.path.dirname(target))
                or _within(target, RELEASE_ROOT) or _within(target, os.path.abspath(root))):
            result["ok"] = False
            result["eligible"] = False
            result["primary_refusal"] = "UNSUPPORTED_TARGET"
            result["refusals"] = ["UNSUPPORTED_TARGET"]
            return result
        try:
            if os.path.exists(target):
                with open(target, "rb") as handle:
                    existing = handle.read()
                if existing != rendered:
                    result["ok"] = False
                    result["eligible"] = False
                    result["primary_refusal"] = "ARTIFACT_COLLISION"
                    result["refusals"] = ["ARTIFACT_COLLISION"]
                    return result
            else:
                try:
                    with open(target, "xb") as handle:
                        handle.write(rendered)
                except FileExistsError:
                    with open(target, "rb") as handle:
                        existing = handle.read()
                    if existing != rendered:
                        result["ok"] = False
                        result["eligible"] = False
                        result["primary_refusal"] = "ARTIFACT_COLLISION"
                        result["refusals"] = ["ARTIFACT_COLLISION"]
                        return result
            result["artifacts_written"] = ["case.json"]
        except OSError:
            result["ok"] = False
            result["eligible"] = False
            result["primary_refusal"] = "UNSUPPORTED_TARGET"
            result["refusals"] = ["UNSUPPORTED_TARGET"]
    return result


def _parser():
    parser = common.JsonArgumentParser(description="检查修复证明资格；不执行任何候选命令")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "capture"):
        child = sub.add_parser(name)
        child.add_argument("--proof", required=True)
        child.add_argument("--root", required=True)
        child.add_argument("--data-dir", default="")
        if name == "capture":
            child.add_argument("--output", required=True)
    return parser


def main(argv=None):
    common.force_utf8_output()
    args = _parser().parse_args(argv)
    try:
        proof, _proof_data = load_json_file(args.proof)
        output = args.output if args.command == "capture" else None
        result = validate_proof(proof, args.root, args.data_dir or None, output)
    except ProofFailure as exc:
        result = _base_result([exc.code])
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(common.main_guard(main, "regression_proof.py"))
