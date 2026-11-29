#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""auto-error-recovery 1.15.0：组装、差异、批量核验与只读索引修复证明；绝不执行任何命令。"""
import copy
import hashlib
import json
import os
import platform
import re
import shlex
import stat
import struct
import sys
import zlib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402
import regression_proof as proof  # noqa: E402

REVIEW_FIELDS = {
    "schema_version", "review", "record_id", "fix_locator", "command_source",
    "cwd", "fixtures", "runtime", "environment", "timeout_seconds", "oracle",
    "reverse_sample", "reviewed_results",
}
FIX_REVIEW_FIELDS = {"repository_id", "commit", "files", "patch_path"}
SOURCE_REVIEW_FIELDS = {"kind", "source_id", "source_path"}
RESULTS_FIELDS = {
    "pre_fix_commit", "pre_fix_result", "post_fix_result", "reverse_result",
    "evidence_path",
}


def _exact(value, fields):
    return isinstance(value, dict) and set(value) == set(fields)


def _string_list(value):
    return (isinstance(value, list) and bool(value)
            and all(isinstance(item, str) and bool(item) for item in value))


def _review_shape_valid(review):
    if not _exact(review, REVIEW_FIELDS):
        return False
    if type(review["schema_version"]) is not int or review["schema_version"] != proof.SCHEMA_VERSION:
        return False
    if not _exact(review.get("review"), {"approved"}):
        return False
    if not _exact(review.get("fix_locator"), FIX_REVIEW_FIELDS):
        return False
    if not _exact(review.get("command_source"), SOURCE_REVIEW_FIELDS):
        return False
    if not _exact(review.get("runtime"), {"dependency_lock_sha256"}):
        return False
    if not _exact(review.get("oracle"), {"exit_code", "artifacts"}):
        return False
    if not _exact(review.get("reverse_sample"), {
            "patch_path", "expected_exit_code", "expected_oracle_match"}):
        return False
    if not _exact(review.get("reviewed_results"), RESULTS_FIELDS):
        return False
    fix = review["fix_locator"]
    source = review["command_source"]
    oracle = review["oracle"]
    environment = review["environment"]
    return (
        isinstance(review["record_id"], str)
        and isinstance(fix["repository_id"], str)
        and isinstance(fix["commit"], str)
        and _string_list(fix["files"])
        and isinstance(fix["patch_path"], str)
        and isinstance(source["kind"], str)
        and isinstance(source["source_id"], str)
        and isinstance(source["source_path"], str)
        and isinstance(review["cwd"], str)
        and _string_list(review["fixtures"])
        and isinstance(environment, list)
        and all(_exact(item, proof.ENV_FIELDS)
                and isinstance(item["name"], str) and isinstance(item["value"], str)
                for item in environment)
        and isinstance(oracle["artifacts"], list)
        and all(isinstance(item, str) and bool(item) for item in oracle["artifacts"])
        and isinstance(review["reverse_sample"]["patch_path"], str)
        and isinstance(review["reviewed_results"]["evidence_path"], str)
    )


def _record(data_dir, record_id):
    matches = [item for item in proof._read_records(data_dir) if item.get("id") == record_id]
    if not matches:
        raise proof.ProofFailure("RECORD_NOT_FOUND")
    if len(matches) != 1:
        raise proof.ProofFailure("AMBIGUOUS_IDENTITY")
    return matches[0]


def _source(root, review):
    locator = review["command_source"]
    data = proof._read_under(root, locator["source_path"], "UNTRUSTED_COMMAND_SOURCE")
    source = proof._loads_strict(data)
    if (not _exact(source, proof.SOURCE_DOC_FIELDS)
            or source.get("kind") != locator["kind"]
            or source.get("source_id") != locator["source_id"]
            or source.get("record_id") != review["record_id"]
            or source.get("cwd") != review["cwd"]):
        raise proof.ProofFailure("UNTRUSTED_COMMAND_SOURCE")
    return source, data


def _evidence(root, review):
    path = review["reviewed_results"]["evidence_path"]
    data = proof._read_under(root, path, "NO_RED_GREEN_PROOF")
    manifest = proof._loads_strict(data)
    if (not _exact(manifest, proof.EVIDENCE_FIELDS)
            or not isinstance(manifest.get("outputs"), list)):
        raise proof.ProofFailure("NO_RED_GREEN_PROOF")
    hashes = {}
    for item in manifest["outputs"]:
        if not isinstance(item, dict):
            continue
        phase = item.get("phase")
        stream = item.get("stream")
        if phase != "post_fix" or stream not in ("stdout", "stderr"):
            continue
        payload = proof._read_under(root, item.get("path"), "NO_RED_GREEN_PROOF")
        hashes[stream] = proof._sha(payload)
    if set(hashes) != {"stdout", "stderr"}:
        raise proof.ProofFailure("NO_RED_GREEN_PROOF")
    return hashes, data


def _assemble(review, root, data_dir):
    if not _review_shape_valid(review):
        raise proof.ProofFailure("INVALID_SCHEMA")
    if review["review"]["approved"] is not True:
        raise proof.ProofFailure("NOT_CONFIRMED")
    record = _record(data_dir, review["record_id"])
    source, source_data = _source(root, review)
    output_hashes, evidence_data = _evidence(root, review)
    fix_review = review["fix_locator"]
    source_review = review["command_source"]
    reverse_review = review["reverse_sample"]
    results = review["reviewed_results"]
    fix_data = proof._read_under(root, fix_review["patch_path"], "FIX_LOCATOR_MISMATCH")
    reverse_data = proof._read_under(root, reverse_review["patch_path"], "MISSING_REVERSE")
    fixtures = []
    for path in sorted(review["fixtures"]):
        payload = proof._read_under(root, path, "MISSING_FIXTURE")
        fixtures.append({"path": path, "size_bytes": len(payload),
                         "sha256": proof._sha(payload)})
    artifacts = []
    for path in sorted(review["oracle"]["artifacts"]):
        payload = proof._read_under(root, path, "AMBIGUOUS_ORACLE")
        artifacts.append({"path": path, "sha256": proof._sha(payload)})
    interpreter_id = platform.python_implementation().lower()
    runtime_version = platform.python_version()
    runtime_id = "%s@%s" % (interpreter_id, runtime_version)
    assembled = {
        "schema_version": proof.SCHEMA_VERSION,
        "record_id": review["record_id"],
        "confirmation": {"confirmed": True, "evidence": record.get("evidence"),
                         "resolution": record.get("resolution")},
        "fix_locator": {
            "repository_id": fix_review["repository_id"],
            "commit": fix_review["commit"],
            "files": sorted(fix_review["files"]),
            "patch_sha256": proof._sha(fix_data),
            "patch_path": fix_review["patch_path"],
        },
        "command_source": {
            "kind": source_review["kind"],
            "source_id": source_review["source_id"],
            "source_sha256": proof._sha(source_data),
            "source_path": source_review["source_path"],
        },
        "argv": copy.deepcopy(source["argv"]),
        "cwd": source["cwd"],
        "fixtures": fixtures,
        "fixture_set_sha256": proof._sha(proof._canonical(fixtures)),
        "runtime": {
            "os_family": proof._current_os_family(),
            "interpreter_id": interpreter_id,
            "runtime_version": runtime_version,
            "dependency_lock_sha256": review["runtime"]["dependency_lock_sha256"],
        },
        "environment": copy.deepcopy(review["environment"]),
        "timeout_seconds": review["timeout_seconds"],
        "oracle": {
            "exit_code": review["oracle"]["exit_code"],
            "stdout_sha256": output_hashes["stdout"],
            "stderr_sha256": output_hashes["stderr"],
            "artifacts": artifacts,
        },
        "reverse_sample": {
            "mutation_sha256": proof._sha(reverse_data),
            "patch_path": reverse_review["patch_path"],
            "expected_exit_code": reverse_review["expected_exit_code"],
            "expected_oracle_match": reverse_review["expected_oracle_match"],
        },
        "red_green_proof": {
            "pre_fix_commit": results["pre_fix_commit"],
            "post_fix_commit": fix_review["commit"],
            "runtime_id": runtime_id,
            "pre_fix_result": results["pre_fix_result"],
            "post_fix_result": results["post_fix_result"],
            "reverse_result": results["reverse_result"],
            "evidence_sha256": proof._sha(evidence_data),
            "evidence_path": results["evidence_path"],
        },
    }
    return assembled


def _target_supported(target, root):
    if not isinstance(target, str) or not target:
        return False
    absolute = os.path.abspath(target)
    resolved = os.path.realpath(absolute)
    return (os.path.basename(absolute) == "proof.json"
            and os.path.isdir(os.path.dirname(absolute))
            and not proof._within(resolved, proof.RELEASE_ROOT)
            and not proof._within(resolved, os.path.realpath(root)))


def _write_proof(target, rendered, root):
    if not _target_supported(target, root):
        return ["UNSUPPORTED_TARGET"]
    try:
        if os.path.exists(target):
            with open(target, "rb") as handle:
                if handle.read() != rendered:
                    return ["ARTIFACT_COLLISION"]
        else:
            try:
                with open(target, "xb") as handle:
                    handle.write(rendered)
            except FileExistsError:
                with open(target, "rb") as handle:
                    if handle.read() != rendered:
                        return ["ARTIFACT_COLLISION"]
    except OSError:
        return ["UNSUPPORTED_TARGET"]
    return []


def assemble_proof(review, root, data_dir, output):
    if not isinstance(data_dir, str) or not data_dir.strip():
        return proof._base_result(["RECORD_NOT_FOUND"])
    try:
        if proof._privacy_reason(proof._canonical(review), structured=True):
            return proof._base_result(["NON_HERMETIC"])
        assembled = _assemble(review, root, data_dir)
        result = proof.validate_proof(assembled, root, data_dir)
        if not result.get("ok"):
            return result
        rendered = proof._pretty(assembled)
        refusals = _write_proof(output, rendered, root)
        if refusals:
            return proof._base_result(refusals)
        result["artifacts_written"] = ["proof.json"]
        result["proof_sha256"] = proof._sha(rendered)
        return result
    except proof.ProofFailure as exc:
        return proof._base_result([exc.code])


_DIFF_KEYS = set().union(REVIEW_FIELDS, FIX_REVIEW_FIELDS, SOURCE_REVIEW_FIELDS,
                         RESULTS_FIELDS, proof.TOP_FIELDS, proof.CONFIRMATION_FIELDS,
                         proof.FIX_FIELDS, proof.SOURCE_FIELDS, proof.FIXTURE_FIELDS,
                         proof.RUNTIME_FIELDS, proof.ENV_FIELDS, proof.ORACLE_FIELDS,
                         proof.ARTIFACT_FIELDS, proof.REVERSE_FIELDS, proof.PROOF_FIELDS,
                         proof.SOURCE_DOC_FIELDS, proof.EVIDENCE_FIELDS, proof.OUTPUT_FIELDS,
                         {"approved", "outputs", "phase", "stream", "path", "size_bytes",
                          "sha256", "dependency_lock_sha256", "patch_path", "source_path",
                          "expected_exit_code", "expected_oracle_match", "argv", "cwd",
                          "status", "command", "command_masked", "confirmed", "evidence",
                          "resolution", "name", "value", "repository_id", "commit", "files"})


def _diff_base(proof_data=b""):
    return {
        "ok": False, "same": False, "complete": False, "eligible": False,
        "executed": False, "artifacts_written": [], "refusals": [],
        "field_changes": [], "record_changes": [], "file_changes": [], "issues": [],
        "proof_sha256": proof._sha(proof_data) if proof_data else None,
    }


def _failed_diff(code, proof_data=b""):
    result = _diff_base(proof_data)
    result["refusals"] = [code]
    result["issues"] = [{"code": code}]
    return result


def _value_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    return type(value).__name__


def _pointer_token(key):
    if key in _DIFF_KEYS:
        return key
    return "redacted_" + proof._sha(key.encode("utf-8"))[:16]


def _change_row(pointer, before, after):
    missing = object()
    before = missing if before is _MISSING else before
    after = missing if after is _MISSING else after
    before_type = "missing" if before is missing else _value_type(before)
    after_type = "missing" if after is missing else _value_type(after)
    if before is missing:
        change = "added"
    elif after is missing:
        change = "removed"
    elif before_type != after_type:
        change = "type_changed"
    else:
        change = "changed"
    return {
        "pointer": pointer, "change": change,
        "before_type": before_type, "after_type": after_type,
        "before_sha256": None if before is missing else proof._sha(proof._canonical(before)),
        "after_sha256": None if after is missing else proof._sha(proof._canonical(after)),
    }


_MISSING = object()


def _field_changes(before, after, pointer=""):
    rows = []
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            token = _pointer_token(key).replace("~", "~0").replace("/", "~1")
            rows.extend(_field_changes(before.get(key, _MISSING), after.get(key, _MISSING),
                                       pointer + "/" + token))
    elif isinstance(before, list) and isinstance(after, list):
        for index in range(max(len(before), len(after))):
            rows.extend(_field_changes(before[index] if index < len(before) else _MISSING,
                                       after[index] if index < len(after) else _MISSING,
                                       pointer + "/" + str(index)))
    elif before is not after and (type(before) is not type(after)
                                  or proof._canonical(before) != proof._canonical(after)):
        rows.append(_change_row(pointer or "/", before, after))
    return rows


def _add_issue(issues, code, **location):
    row = {"code": code, **location}
    if row not in issues:
        issues.append(row)


def _declared_materials(value, old, issues):
    rows = []
    if not isinstance(value, dict):
        return rows

    def add(role, path, pointer, expected_hash=None, expected_size=None):
        rows.append({"role": role, "path": path, "pointer": pointer,
                     "expected_sha256": expected_hash, "expected_size_bytes": expected_size,
                     "old": old, "current": not old})

    fix = value.get("fix_locator")
    if isinstance(fix, dict):
        add("fix_patch", fix.get("patch_path"), "/fix_locator/patch_path",
            fix.get("patch_sha256") if old else None)
    source = value.get("command_source")
    if isinstance(source, dict):
        add("command_source", source.get("source_path"), "/command_source/source_path",
            source.get("source_sha256") if old else None)
    reverse = value.get("reverse_sample")
    if isinstance(reverse, dict):
        add("reverse_patch", reverse.get("patch_path"), "/reverse_sample/patch_path",
            reverse.get("mutation_sha256") if old else None)
    fixtures = value.get("fixtures")
    if isinstance(fixtures, list):
        for index, item in enumerate(fixtures):
            if isinstance(item, dict):
                add("fixture", item.get("path"), "/fixtures/%d/path" % index,
                    item.get("sha256") if old else None,
                    item.get("size_bytes") if old else None)
            elif not old and isinstance(item, str):
                add("fixture", item, "/fixtures/%d" % index)
    oracle = value.get("oracle")
    if isinstance(oracle, dict) and isinstance(oracle.get("artifacts"), list):
        for index, item in enumerate(oracle["artifacts"]):
            if isinstance(item, dict):
                add("oracle_artifact", item.get("path"), "/oracle/artifacts/%d/path" % index,
                    item.get("sha256") if old else None)
            elif not old and isinstance(item, str):
                add("oracle_artifact", item, "/oracle/artifacts/%d" % index)
    green = value.get("red_green_proof")
    review_results = value.get("reviewed_results")
    if old and isinstance(green, dict):
        add("evidence_manifest", green.get("evidence_path"),
            "/red_green_proof/evidence_path", green.get("evidence_sha256"))
    elif not old and isinstance(review_results, dict):
        add("evidence_manifest", review_results.get("evidence_path"),
            "/reviewed_results/evidence_path")
    return rows


def _read_material(root, path, max_bytes=None):
    safe = proof._safe_rel(path)
    if safe is None:
        return None, None, "UNSAFE_PATH"
    full = os.path.join(root, *safe.split("/"))
    if not proof._within(os.path.realpath(full), os.path.realpath(root)):
        return None, None, "UNSAFE_PATH"
    try:
        if max_bytes is not None and os.path.getsize(full) > max_bytes:
            return None, None, "RESOURCE_LIMIT"
        with open(full, "rb") as handle:
            data = handle.read() if max_bytes is None else handle.read(max_bytes + 1)
    except FileNotFoundError:
        return None, None, "FILE_MISSING"
    except OSError:
        return None, None, "FILE_UNREADABLE"
    if max_bytes is not None and len(data) > max_bytes:
        return None, None, "RESOURCE_LIMIT"
    return data, len(data), ""


def _material_changes(old, review, root, issues):
    declarations = _declared_materials(old, True, issues) + _declared_materials(review, False, issues)
    grouped = {}
    direct_paths = {}
    for row in declarations:
        path = row["path"]
        if proof._safe_rel(path) is None:
            _add_issue(issues, "UNSAFE_PATH", role=row["role"], pointer=row["pointer"])
            continue
        key = (row["role"], path)
        if key not in grouped:
            grouped[key] = {"role": row["role"], "path": path, "pointer": row["pointer"],
                            "old": False, "current": False, "expected_sha256": None,
                            "expected_size_bytes": None}
        target = grouped[key]
        if ((row["old"] and target["old"]) or (row["current"] and target["current"])):
            _add_issue(issues, "DUPLICATE_MATERIAL", role=row["role"], pointer=row["pointer"])
        target["old"] = target["old"] or row["old"]
        target["current"] = target["current"] or row["current"]
        if row["old"]:
            target["pointer"] = row["pointer"]
            target["expected_sha256"] = row["expected_sha256"]
            target["expected_size_bytes"] = row["expected_size_bytes"]
        if row["old"] or row["current"]:
            direct_paths.setdefault(row["role"], {}).setdefault(path, set()).add(
                "old" if row["old"] else "current")

    manifest_path = review.get("reviewed_results", {}).get("evidence_path")
    manifest_data, _manifest_size, manifest_error = _read_material(root, manifest_path)
    seen_outputs = set()
    if manifest_error:
        if manifest_error != "FILE_MISSING" or manifest_path not in (None, ""):
            _add_issue(issues, manifest_error, role="evidence_manifest",
                       pointer="/reviewed_results/evidence_path")
    elif manifest_data is not None:
        try:
            manifest = proof._loads_strict(manifest_data)
            proof._canonical(manifest)
        except (proof.ProofFailure, TypeError, ValueError):
            manifest = None
        if (not isinstance(manifest, dict) or set(manifest) != proof.EVIDENCE_FIELDS
                or type(manifest.get("schema_version")) is not int
                or manifest.get("schema_version") != proof.SCHEMA_VERSION
                or not isinstance(manifest.get("outputs"), list)):
            _add_issue(issues, "INVALID_EVIDENCE_MANIFEST",
                       pointer="/reviewed_results/evidence_path")
        else:
            for index, item in enumerate(manifest["outputs"]):
                pointer = "/reviewed_results/evidence_path/outputs/%d" % index
                if not isinstance(item, dict) or set(item) != proof.OUTPUT_FIELDS:
                    _add_issue(issues, "INVALID_EVIDENCE_MANIFEST", pointer=pointer)
                    continue
                phase, stream = item.get("phase"), item.get("stream")
                if (phase not in ("pre_fix", "post_fix", "reverse")
                        or stream not in ("stdout", "stderr") or (phase, stream) in seen_outputs
                        or type(item.get("size_bytes")) is not int or item["size_bytes"] < 0
                        or not proof._is_hash(item.get("sha256"))):
                    _add_issue(issues, "INVALID_EVIDENCE_MANIFEST", pointer=pointer)
                    continue
                seen_outputs.add((phase, stream))
                path = item.get("path")
                if proof._safe_rel(path) is None:
                    _add_issue(issues, "UNSAFE_PATH", role="evidence_%s_%s" % (phase, stream),
                               pointer=pointer + "/path")
                    continue
                role = "evidence_%s_%s" % (phase, stream)
                key = (role, path)
                if key not in grouped:
                    grouped[key] = {"role": role, "path": path, "pointer": pointer + "/path",
                                    "old": False, "current": False, "expected_sha256": None,
                                    "expected_size_bytes": None}
                grouped[key]["expected_sha256"] = item["sha256"]
                grouped[key]["expected_size_bytes"] = item["size_bytes"]
            for phase in ("pre_fix", "post_fix", "reverse"):
                for stream in ("stdout", "stderr"):
                    if (phase, stream) not in seen_outputs:
                        _add_issue(issues, "MISSING_EVIDENCE_OUTPUT",
                                   role="evidence_%s_%s" % (phase, stream))

    changes = []
    for key in sorted(grouped):
        row = grouped[key]
        role, path = row["role"], row["path"]
        if proof._privacy_reason(path):
            _add_issue(issues, "UNSAFE_PATH", role=role, pointer=row["pointer"])
            continue
        data, size, error = _read_material(root, path)
        actual_hash = proof._sha(data) if data is not None else None
        if error:
            _add_issue(issues, error, role=role, path=path)
            changes.append({"role": role, "path": path, "change": "unreadable",
                            "reason": error, "expected_size_bytes": row["expected_size_bytes"],
                            "actual_size_bytes": None, "expected_sha256": row["expected_sha256"],
                            "actual_sha256": None})
            continue
        if proof._privacy_reason(data):
            _add_issue(issues, "NON_HERMETIC", role=role, path=path)
        states = direct_paths.get(role, {}).get(path, set())
        change = ""
        reason = ""
        if "old" in states and "current" not in states:
            change, reason = "removed", "MATERIAL_REMOVED"
        elif "current" in states and "old" not in states:
            change, reason = "added", "MATERIAL_ADDED"
        elif ((row["expected_sha256"] is not None and row["expected_sha256"] != actual_hash)
              or (row["expected_size_bytes"] is not None
                  and row["expected_size_bytes"] != size)):
            change, reason = "changed", "MATERIAL_CHANGED"
        if change:
            changes.append({"role": role, "path": path, "change": change, "reason": reason,
                            "expected_size_bytes": row["expected_size_bytes"],
                            "actual_size_bytes": size,
                            "expected_sha256": row["expected_sha256"],
                            "actual_sha256": actual_hash})
    return changes


_GIT_LIMITS = {"objects": 200000, "tree_entries": 200000, "pack_bytes": 512 * 1024 * 1024,
               "pack_indexes": 1024, "pack_index_bytes": 256 * 1024 * 1024,
               "object_bytes": 64 * 1024 * 1024, "inflated_bytes": 256 * 1024 * 1024,
               "delta_depth": 64, "ancestors": 200000,
               "material_bytes": proof.MATERIAL_LIMIT_BYTES}


class _GitError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _git_limit():
    return {"objects": 0, "tree_entries": 0, "inflated_bytes": 0}


def _git_path_oid(value, width):
    return (isinstance(value, str) and len(value) == width * 2
            and all(char in "0123456789abcdef" for char in value))


class _GitRepository:
    def __init__(self, path):
        if not isinstance(path, str) or not path.strip():
            raise _GitError("INVALID_REPOSITORY")
        self.root = os.path.realpath(path)
        if not os.path.isdir(self.root):
            raise _GitError("INVALID_REPOSITORY")
        dotgit = os.path.join(self.root, ".git")
        if os.path.isdir(dotgit):
            self.gitdir = os.path.realpath(dotgit)
            self.commondir = self.gitdir
        else:
            try:
                with open(dotgit, "rb") as handle:
                    pointer = handle.read(4096)
            except OSError as exc:
                raise _GitError("INVALID_REPOSITORY") from exc
            try:
                text = pointer.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _GitError("INVALID_GITDIR") from exc
            if not text.startswith("gitdir:") or not text.endswith("\n"):
                raise _GitError("INVALID_GITDIR")
            self.gitdir = os.path.realpath(os.path.join(self.root, text[7:-1].strip()))
            common_file = os.path.join(self.gitdir, "commondir")
            if os.path.isfile(common_file):
                try:
                    with open(common_file, "rb") as handle:
                        common = handle.read(4096).decode("utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    raise _GitError("INVALID_GITDIR") from exc
                if not common.endswith("\n"):
                    raise _GitError("INVALID_GITDIR")
                self.commondir = os.path.realpath(os.path.join(self.gitdir, common[:-1].strip()))
            else:
                self.commondir = self.gitdir
        if not os.path.isdir(self.commondir):
            raise _GitError("INVALID_GITDIR")
        self.object_format = self._object_format()
        self.oid_width = 32 if self.object_format == "sha256" else 20
        self.object_dir = os.path.join(self.commondir, "objects")
        self.packs = {}
        self.pack_crc = {}
        self.pack_checksums = {}
        self.pack_checked = set()
        self.cache = {}
        self.budget = _git_limit()
        self._load_packs()

    def _config_value(self, key):
        path = os.path.join(self.commondir, "config")
        try:
            with open(path, "rb") as handle:
                data = handle.read(1024 * 1024).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        section = ""
        for raw in data.splitlines():
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
            elif section == "core" and "=" in line:
                name, value = line.split("=", 1)
                if name.strip().lower() == key:
                    return value.strip().lower()
        return None

    def _object_format(self):
        value = self._config_value("objectformat")
        if value not in (None, "sha1", "sha256"):
            raise _GitError("UNSUPPORTED_OBJECT_FORMAT")
        return value or "sha1"

    def _object_file(self, relative):
        path = os.path.join(self.object_dir, *relative)
        if not proof._within(os.path.realpath(path), os.path.realpath(self.object_dir)):
            raise _GitError("UNSAFE_OBJECT_PATH")
        return path

    def _load_packs(self):
        alternates = os.path.join(self.object_dir, "info", "alternates")
        if os.path.exists(alternates):
            raise _GitError("ALTERNATES_UNSUPPORTED")
        pack_dir = os.path.join(self.object_dir, "pack")
        try:
            names = sorted(name for name in os.listdir(pack_dir) if name.endswith(".idx"))
        except FileNotFoundError:
            return
        except OSError as exc:
            raise _GitError("UNREADABLE_OBJECT_STORE") from exc
        if len(names) > _GIT_LIMITS["pack_indexes"]:
            raise _GitError("RESOURCE_LIMIT")
        index_bytes = indexed_objects = 0
        for name in names:
            try:
                path = self._object_file(("pack", name))
                size = os.path.getsize(path)
                index_bytes += size
                if index_bytes > _GIT_LIMITS["pack_index_bytes"]:
                    raise _GitError("RESOURCE_LIMIT")
                with open(path, "rb") as handle:
                    data = handle.read(32 * 1024 * 1024 + 1)
            except OSError as exc:
                raise _GitError("UNREADABLE_OBJECT_STORE") from exc
            if len(data) > 32 * 1024 * 1024:
                raise _GitError("RESOURCE_LIMIT")
            entries = self._parse_idx(data)
            indexed_objects += len(entries)
            if indexed_objects > _GIT_LIMITS["objects"]:
                raise _GitError("RESOURCE_LIMIT")
            self.packs[name] = entries
            self.pack_crc[name] = {offset: crc for _prefix, offset, crc in entries.values()}
            self.pack_checksums[name] = data[-self.oid_width * 2:-self.oid_width]

    def _parse_idx(self, data):
        if len(data) > 32 * 1024 * 1024 or len(data) < 8 + 256 * 4:
            raise _GitError("INVALID_PACK_INDEX")
        if data[:4] != b"\xfftOc":
            raise _GitError("UNSUPPORTED_PACK_INDEX")
        if struct.unpack_from(">I", data, 4)[0] != 2:
            raise _GitError("UNSUPPORTED_PACK_INDEX")
        fanout = struct.unpack_from(">256I", data, 8)
        if any(left > right for left, right in zip(fanout, fanout[1:])):
            raise _GitError("INVALID_PACK_INDEX")
        count = fanout[-1]
        if count > _GIT_LIMITS["objects"]:
            raise _GitError("RESOURCE_LIMIT")
        names_at = 8 + 256 * 4
        crc_at = names_at + count * self.oid_width
        offsets_at = crc_at + count * 4
        large_at = offsets_at + count * 4
        trailer_width = self.oid_width * 2
        large_count = max(0, (len(data) - trailer_width - large_at) // 8)
        expected = trailer_width + large_at + large_count * 8
        if (len(data) != expected
                or data[-self.oid_width:] != self._hash(data[:-self.oid_width])):
            raise _GitError("INVALID_PACK_INDEX")
        entries = {}
        large_counted = 0
        previous = b""
        for index in range(count):
            start = names_at + index * self.oid_width
            name = data[start:start + self.oid_width]
            if name <= previous:
                raise _GitError("INVALID_PACK_INDEX")
            previous = name
            crc = struct.unpack_from(">I", data, crc_at + index * 4)[0]
            offset = struct.unpack_from(">I", data, offsets_at + index * 4)[0]
            if offset & 0x80000000:
                large_index = offset & 0x7fffffff
                if large_index >= large_count:
                    raise _GitError("INVALID_PACK_INDEX")
                offset = struct.unpack_from(">Q", data, large_at + large_index * 8)[0]
                large_counted += 1
            if offset == 0:
                raise _GitError("INVALID_PACK_INDEX")
            entries[name.hex()] = (name[:4], offset, crc)
        if large_counted != large_count:
            raise _GitError("INVALID_PACK_INDEX")
        return entries

    def _hash(self, data):
        return (hashlib.sha256(data).digest() if self.object_format == "sha256"
                else hashlib.sha1(data).digest())

    def _spend(self, amount):
        self.budget["inflated_bytes"] += amount
        if (self.budget["objects"] > _GIT_LIMITS["objects"]
                or self.budget["tree_entries"] > _GIT_LIMITS["tree_entries"]
                or self.budget["inflated_bytes"] > _GIT_LIMITS["inflated_bytes"]):
            raise _GitError("RESOURCE_LIMIT")

    def _valid_oid(self, value):
        return _git_path_oid(value, self.oid_width)

    def _loose(self, oid):
        path = self._object_file((oid[:2], oid[2:]))
        try:
            with open(path, "rb") as handle:
                raw = handle.read(_GIT_LIMITS["object_bytes"] + 1)
        except FileNotFoundError:
            raise _GitError("OBJECT_NOT_FOUND")
        except OSError as exc:
            raise _GitError("UNREADABLE_OBJECT_STORE") from exc
        if len(raw) > _GIT_LIMITS["object_bytes"]:
            raise _GitError("RESOURCE_LIMIT")
        try:
            decoder = zlib.decompressobj()
            payload = decoder.decompress(raw, _GIT_LIMITS["object_bytes"] + 1)
            if decoder.unconsumed_tail or not decoder.eof or decoder.unused_data:
                raise _GitError("INVALID_OBJECT")
        except zlib.error as exc:
            raise _GitError("INVALID_OBJECT") from exc
        self._spend(len(payload))
        return payload

    def _check_pack(self, idx_name, pack_path):
        if idx_name in self.pack_checked:
            return
        try:
            size = os.path.getsize(pack_path)
            if size < 12 + self.oid_width:
                raise _GitError("INVALID_PACK")
            if size > _GIT_LIMITS["pack_bytes"]:
                raise _GitError("RESOURCE_LIMIT")
            digest = hashlib.sha256() if self.object_format == "sha256" else hashlib.sha1()
            with open(pack_path, "rb") as handle:
                header = handle.read(12)
                if len(header) != 12 or header[:4] != b"PACK":
                    raise _GitError("INVALID_PACK")
                version, count = struct.unpack(">II", header[4:])
                if (version not in (2, 3) or count != len(self.packs[idx_name])
                        or count > _GIT_LIMITS["objects"]):
                    raise _GitError("INVALID_PACK")
                digest.update(header)
                remaining = size - self.oid_width - 12
                while remaining:
                    chunk = handle.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise _GitError("INVALID_PACK")
                    digest.update(chunk)
                    remaining -= len(chunk)
                trailer = handle.read(self.oid_width)
            if (len(trailer) != self.oid_width or digest.digest() != trailer
                    or (idx_name in self.pack_checksums
                        and trailer != self.pack_checksums[idx_name])):
                raise _GitError("INVALID_PACK")
        except OSError as exc:
            raise _GitError("UNREADABLE_OBJECT_STORE") from exc
        self.pack_checked.add(idx_name)

    def _pack_data(self, idx_name, offset, depth=0):
        if depth > _GIT_LIMITS["delta_depth"]:
            raise _GitError("RESOURCE_LIMIT")
        pack_name = idx_name[:-4] + ".pack"
        pack_path = self._object_file(("pack", pack_name))
        self._check_pack(idx_name, pack_path)
        try:
            size = os.path.getsize(pack_path)
            with open(pack_path, "rb") as handle:
                header = handle.read(12)
                if len(header) != 12 or header[:4] != b"PACK":
                    raise _GitError("INVALID_PACK")
                version, count = struct.unpack(">II", header[4:])
                if version not in (2, 3) or count > _GIT_LIMITS["objects"]:
                    raise _GitError("INVALID_PACK")
                if offset < 12 or offset >= size - self.oid_width:
                    raise _GitError("INVALID_PACK_OFFSET")
                handle.seek(offset)
                entry = bytearray()

                def take(amount):
                    chunk = handle.read(amount)
                    if len(chunk) != amount:
                        raise _GitError("INVALID_PACK")
                    entry.extend(chunk)
                    return chunk

                byte = take(1)[0]
                kind = (byte >> 4) & 7
                shift = 4
                amount = byte & 15
                while byte & 0x80:
                    if shift > 63:
                        raise _GitError("INVALID_PACK")
                    byte = take(1)[0]
                    amount |= (byte & 0x7f) << shift
                    shift += 7
                if amount > _GIT_LIMITS["object_bytes"]:
                    raise _GitError("RESOURCE_LIMIT")
                base = None
                if kind == 6:
                    byte = take(1)[0]
                    distance = byte & 0x7f
                    while byte & 0x80:
                        byte = take(1)[0]
                        distance = ((distance + 1) << 7) | (byte & 0x7f)
                        if distance > size:
                            raise _GitError("INVALID_PACK")
                    base = offset - distance
                    if distance <= 0 or base < 12:
                        raise _GitError("INVALID_PACK")
                elif kind == 7:
                    ref = take(self.oid_width * 2 + 1)
                    if ref[-1] != 0:
                        raise _GitError("INVALID_PACK")
                    try:
                        base_oid = ref[:-1].decode("ascii")
                    except UnicodeDecodeError as exc:
                        raise _GitError("INVALID_PACK") from exc
                    if not self._valid_oid(base_oid):
                        raise _GitError("INVALID_PACK")
                    base = (idx_name, base_oid)
                compressed_limit = min(size - handle.tell(), amount + amount // 1000 + 128)
                compressed = handle.read(compressed_limit)
                if not compressed:
                    raise _GitError("INVALID_PACK")
        except OSError as exc:
            raise _GitError("UNREADABLE_OBJECT_STORE") from exc
        try:
            decoder = zlib.decompressobj()
            payload = decoder.decompress(compressed, amount + 1)
            if len(payload) != amount or decoder.unconsumed_tail or not decoder.eof:
                raise _GitError("INVALID_PACK")
        except zlib.error as exc:
            raise _GitError("INVALID_PACK") from exc
        used = len(compressed) - len(decoder.unused_data)
        entry.extend(compressed[:used])
        expected_crc = self.pack_crc.get(idx_name, {}).get(offset)
        if expected_crc is not None and (zlib.crc32(entry) & 0xffffffff) != expected_crc:
            raise _GitError("INVALID_PACK_INDEX")
        self._spend(len(payload))
        if kind in (1, 2, 3, 4):
            return {1: "commit", 2: "tree", 3: "blob", 4: "tag"}[kind], payload
        if kind not in (6, 7) or not isinstance(base, (tuple, int)):
            raise _GitError("UNSUPPORTED_PACK_OBJECT")
        base_kind, base_data = self._resolve_base(idx_name, base, depth)
        return base_kind, self._delta(base_data, payload)

    def _resolve_base(self, idx_name, base, depth):
        if isinstance(base, int):
            return self._pack_data(idx_name, base, depth + 1)
        return self.read(base[1], depth + 1)

    def _delta(self, base, delta):
        def integer(pos):
            value = shift = 0
            while True:
                if pos >= len(delta):
                    raise _GitError("INVALID_DELTA")
                byte = delta[pos]
                pos += 1
                value |= (byte & 0x7f) << shift
                if not byte & 0x80:
                    return value, pos
                shift += 7
                if shift > 63:
                    raise _GitError("INVALID_DELTA")
        source_size, pos = integer(0)
        target_size, pos = integer(pos)
        if source_size != len(base) or target_size > _GIT_LIMITS["object_bytes"]:
            raise _GitError("INVALID_DELTA")
        out = bytearray()
        while pos < len(delta):
            command = delta[pos]
            pos += 1
            if command & 0x80:
                offset = amount = 0
                for bit in range(4):
                    if command & (1 << bit):
                        if pos >= len(delta):
                            raise _GitError("INVALID_DELTA")
                        offset |= delta[pos] << (8 * bit)
                        pos += 1
                for bit in range(3):
                    if command & (1 << (4 + bit)):
                        if pos >= len(delta):
                            raise _GitError("INVALID_DELTA")
                        amount |= delta[pos] << (8 * bit)
                        pos += 1
                if amount == 0:
                    amount = 0x10000
                if offset + amount > len(base):
                    raise _GitError("INVALID_DELTA")
                out.extend(base[offset:offset + amount])
            elif command:
                if pos + command > len(delta):
                    raise _GitError("INVALID_DELTA")
                out.extend(delta[pos:pos + command])
                pos += command
            else:
                raise _GitError("INVALID_DELTA")
            if len(out) > target_size:
                raise _GitError("INVALID_DELTA")
        if len(out) != target_size:
            raise _GitError("INVALID_DELTA")
        self._spend(len(out))
        return bytes(out)

    def read(self, oid, depth=0):
        if not self._valid_oid(oid):
            raise _GitError("INVALID_OBJECT_ID")
        if oid in self.cache:
            return self.cache[oid]
        if depth > _GIT_LIMITS["delta_depth"]:
            raise _GitError("RESOURCE_LIMIT")
        found = False
        kind = data = None
        try:
            payload = self._loose(oid)
            header, separator, data = payload.partition(b"\0")
            if not separator:
                raise _GitError("INVALID_OBJECT")
            try:
                raw_kind, raw_size = header.split(b" ", 1)
                size = int(raw_size)
                kind = raw_kind.decode("ascii")
            except (ValueError, UnicodeDecodeError) as exc:
                raise _GitError("INVALID_OBJECT") from exc
            if str(size).encode("ascii") != raw_size or size != len(data):
                raise _GitError("INVALID_OBJECT")
            found = True
        except _GitError as exc:
            if exc.code != "OBJECT_NOT_FOUND":
                raise
        if not found:
            for idx_name, entries in self.packs.items():
                if oid not in entries:
                    continue
                prefix, offset, _crc = entries[oid]
                if not oid.startswith(prefix.hex()):
                    raise _GitError("INVALID_PACK_INDEX")
                kind, data = self._pack_data(idx_name, offset, depth)
                found = True
                break
        if not found:
            raise _GitError("OBJECT_NOT_FOUND")
        if kind not in ("commit", "tree", "blob", "tag"):
            raise _GitError("INVALID_OBJECT")
        expected = self._hash(kind.encode("ascii") + b" " + str(len(data)).encode("ascii")
                              + b"\0" + data).hex()
        if expected != oid:
            raise _GitError("OBJECT_HASH_MISMATCH")
        self.cache[oid] = (kind, data)
        return kind, data

    def resolve_head(self):
        path = os.path.join(self.gitdir, "HEAD")
        try:
            with open(path, "rb") as handle:
                value = handle.read(4096).decode("ascii").strip()
        except (OSError, UnicodeDecodeError) as exc:
            raise _GitError("HEAD_UNREADABLE") from exc
        if value.startswith("ref:"):
            ref = value[4:].strip()
            if not ref.startswith("refs/") or any(part in ("", ".", "..") for part in ref.split("/")):
                raise _GitError("INVALID_HEAD")
            path = os.path.join(self.commondir, *ref.split("/"))
            if not proof._within(os.path.realpath(path), os.path.realpath(self.commondir)):
                raise _GitError("UNSAFE_REF_PATH")
            try:
                with open(path, "rb") as handle:
                    value = handle.read(4096).decode("ascii").strip()
            except FileNotFoundError:
                value = self._packed_ref(ref)
            except (OSError, UnicodeDecodeError) as exc:
                raise _GitError("HEAD_UNREADABLE") from exc
        if not self._valid_oid(value):
            raise _GitError("HEAD_UNRESOLVED")
        return value

    def _packed_ref(self, wanted):
        path = os.path.join(self.commondir, "packed-refs")
        try:
            with open(path, "rb") as handle:
                data = handle.read(16 * 1024 * 1024).decode("utf-8")
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeDecodeError) as exc:
            raise _GitError("HEAD_UNREADABLE") from exc
        for line in data.splitlines():
            if not line or line[0] in "#^":
                continue
            parts = line.split(" ", 1)
            if len(parts) == 2 and parts[1] == wanted:
                return parts[0]
        return ""

    def commit(self, oid):
        kind, data = self.read(oid)
        if kind != "commit":
            raise _GitError("COMMIT_NOT_FOUND")
        header = data.split(b"\n\n", 1)[0]
        lines = header.split(b"\n")
        continuation = False
        tree = None
        parents = []
        for line in lines:
            if line.startswith(b" "):
                if not continuation:
                    raise _GitError("INVALID_COMMIT")
                continue
            continuation = False
            if line.startswith(b"tree "):
                if tree is not None:
                    raise _GitError("INVALID_COMMIT")
                try:
                    tree = line[5:].decode("ascii")
                except UnicodeDecodeError as exc:
                    raise _GitError("INVALID_COMMIT") from exc
            elif line.startswith(b"parent "):
                try:
                    parents.append(line[7:].decode("ascii"))
                except UnicodeDecodeError as exc:
                    raise _GitError("INVALID_COMMIT") from exc
                continuation = True
            elif line.startswith((b"author ", b"committer ", b"encoding ", b"gpgsig ")):
                continuation = True
        if not self._valid_oid(tree) or any(not self._valid_oid(item) for item in parents):
            raise _GitError("INVALID_COMMIT")
        return tree, parents

    def tree(self, oid):
        result = {}
        self._tree_into(oid, "", result, 0)
        return result

    def _tree_into(self, oid, prefix, result, depth):
        if depth > 64:
            raise _GitError("RESOURCE_LIMIT")
        kind, data = self.read(oid)
        if kind != "tree":
            raise _GitError("TREE_NOT_FOUND")
        pos = 0
        previous = None
        while pos < len(data):
            space = data.find(b" ", pos)
            nul = data.find(b"\0", space + 1) if space >= 0 else -1
            end = nul + 1 + self.oid_width
            if space < 0 or nul < 0 or end > len(data):
                raise _GitError("INVALID_TREE")
            try:
                mode = data[pos:space].decode("ascii")
                name = data[space + 1:nul].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _GitError("INVALID_TREE") from exc
            is_tree = mode in ("40000", "040000")
            sort_name = name + "/" if is_tree else name
            if (mode not in ("40000", "040000", "100644", "100755", "120000", "160000")
                    or not name or name in (".", "..") or "/" in name or "\0" in name
                    or (previous is not None and sort_name <= previous)):
                raise _GitError("INVALID_TREE")
            previous = sort_name
            raw_oid = data[nul + 1:end].hex()
            if not self._valid_oid(raw_oid):
                raise _GitError("INVALID_TREE")
            pos = end
            self.budget["tree_entries"] += 1
            self._spend(0)
            rel = prefix + name
            if is_tree:
                self._tree_into(raw_oid, rel + "/", result, depth + 1)
            else:
                result[rel] = (mode, raw_oid)

    def is_ancestor(self, older, newer):
        if older == newer:
            return True
        seen = set()
        queue = [newer]
        while queue:
            oid = queue.pop()
            if oid in seen:
                continue
            if len(seen) >= _GIT_LIMITS["ancestors"]:
                raise _GitError("RESOURCE_LIMIT")
            seen.add(oid)
            _tree, parents = self.commit(oid)
            for parent in parents:
                if parent == older:
                    return True
                queue.append(parent)
        return False

    def blob(self, oid):
        kind, data = self.read(oid)
        if kind != "blob":
            raise _GitError("BLOB_NOT_FOUND")
        return data


def _changed_files(before, after):
    return {path for path in set(before) | set(after) if before.get(path) != after.get(path)}


def _patch_path(raw):
    if not raw.startswith((b"a/", b"b/")):
        raise _GitError("UNSUPPORTED_PATCH")
    try:
        value = raw[2:].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _GitError("UNSUPPORTED_PATCH") from exc
    if (proof._safe_rel(value) is None or any(char.isspace() for char in value)
            or "\\" in value or '"' in value):
        raise _GitError("UNSAFE_PATCH_PATH")
    return value


def _diff_lines(data):
    rows = data.splitlines(keepends=True)
    result = []
    for row in rows:
        if row == b"\\ No newline at end of file\n":
            if not result:
                raise _GitError("INVALID_PATCH")
            result[-1] = result[-1].rstrip(b"\r\n")
        else:
            result.append(row)
    return result


def _apply_hunks(old, hunks):
    result = []
    cursor = 0
    for old_start, old_count, new_start, new_count, body in hunks:
        if old_count:
            pos = old_start - 1
        else:
            pos = old_start
        if pos < cursor or pos > len(old) or old_start < 0:
            raise _GitError("PATCH_HUNK_MISMATCH")
        if new_start != len(result) + pos - cursor + (1 if new_count else 0):
            raise _GitError("PATCH_HUNK_MISMATCH")
        result.extend(old[cursor:pos])
        for kind, payload in body:
            if kind in (" ", "-"):
                if pos >= len(old) or old[pos] != payload:
                    raise _GitError("PATCH_HUNK_MISMATCH")
                pos += 1
            if kind in (" ", "+"):
                result.append(payload)
        cursor = pos
    result.extend(old[cursor:])
    return b"".join(result)


def _parse_patch(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _GitError("UNSUPPORTED_PATCH") from exc
    if not text.endswith("\n"):
        raise _GitError("INVALID_PATCH")
    lines = text.splitlines(keepends=True)
    changes = {}
    index = 0
    while index < len(lines):
        match = __import__("re").fullmatch(r"diff --git a/(.+) b/(.+)\n", lines[index])
        if match is None:
            raise _GitError("UNSUPPORTED_PATCH")
        old_name = _patch_path(("a/" + match.group(1)).encode("utf-8"))
        new_name = _patch_path(("b/" + match.group(2)).encode("utf-8"))
        if old_name != new_name or old_name in changes:
            raise _GitError("UNSUPPORTED_PATCH")
        index += 1
        operation = "modify"
        mode_change = False
        while index < len(lines) and not lines[index].startswith("--- "):
            header = lines[index]
            if header.startswith("new file mode "):
                if header != "new file mode 100644\n":
                    raise _GitError("UNSUPPORTED_PATCH")
                operation = "add"
            elif header.startswith("deleted file mode "):
                if header != "deleted file mode 100644\n":
                    raise _GitError("UNSUPPORTED_PATCH")
                operation = "delete"
            elif header.startswith(("old mode ", "new mode ")):
                mode_change = True
            elif not header.startswith(("index ", "similarity index ", "dissimilarity index ")):
                raise _GitError("UNSUPPORTED_PATCH")
            index += 1
        if mode_change or index + 1 >= len(lines):
            raise _GitError("UNSUPPORTED_PATCH")
        old_header, new_header = lines[index], lines[index + 1]
        if old_header != "--- a/%s\n" % old_name or new_header != "+++ b/%s\n" % new_name:
            if not (operation == "add" and old_header == "--- /dev/null\n"
                    and new_header == "+++ b/%s\n" % new_name):
                if not (operation == "delete" and old_header == "--- a/%s\n" % old_name
                        and new_header == "+++ /dev/null\n"):
                    raise _GitError("UNSUPPORTED_PATCH")
        index += 2
        hunks = []
        while index < len(lines) and lines[index].startswith("@@ "):
            header = __import__("re").fullmatch(
                r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@[^\n]*\n", lines[index])
            if header is None:
                raise _GitError("UNSUPPORTED_PATCH")
            old_start = int(header.group(1))
            old_count = int(header.group(2) or "1")
            new_start = int(header.group(3))
            new_count = int(header.group(4) or "1")
            index += 1
            body = []
            consumed_old = consumed_new = 0
            while index < len(lines) and not lines[index].startswith(("@@ ", "diff --git ")):
                row = lines[index]
                if row == "\\ No newline at end of file\n":
                    if not body:
                        raise _GitError("INVALID_PATCH")
                    kind, payload = body[-1]
                    body[-1] = (kind, payload.rstrip("\r\n"))
                elif row.startswith((" ", "+", "-")):
                    kind, payload = row[0], row[1:].encode("utf-8")
                    body.append((kind, payload))
                    consumed_old += int(kind in (" ", "-"))
                    consumed_new += int(kind in (" ", "+"))
                else:
                    raise _GitError("UNSUPPORTED_PATCH")
                index += 1
            if consumed_old != old_count or consumed_new != new_count:
                raise _GitError("PATCH_HUNK_MISMATCH")
            hunks.append((old_start, old_count, new_start, new_count, body))
        if not hunks:
            raise _GitError("UNSUPPORTED_PATCH")
        changes[old_name] = (operation, hunks)
    if not changes:
        raise _GitError("INVALID_PATCH")
    return changes


def _apply_patch(data, before):
    if len(data) > _GIT_LIMITS["object_bytes"]:
        raise _GitError("RESOURCE_LIMIT")
    changes = _parse_patch(data)
    after = dict(before)
    for path, (operation, hunks) in changes.items():
        old = b"" if operation == "add" else before.get(path)
        if path not in before and operation != "add":
            raise _GitError("PATCH_PATH_MISMATCH")
        if path in before and operation == "add":
            raise _GitError("PATCH_PATH_MISMATCH")
        try:
            decoded = old.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _GitError("UNSUPPORTED_PATCH") from exc
        source_lines = _diff_lines(decoded.encode("utf-8"))
        new_data = _apply_hunks(source_lines, hunks)
        if operation == "delete":
            if new_data:
                raise _GitError("PATCH_HUNK_MISMATCH")
            after.pop(path, None)
        else:
            after[path] = new_data
    return changes, after


def _old_proof_shape_invalid(value):
    if proof._shape_invalid(value):
        return True
    if type(value.get("schema_version")) is not int or value["schema_version"] != proof.SCHEMA_VERSION:
        return True
    optional = {"schema_version", "record_id", "argv", "cwd", "timeout_seconds",
                "fixture_set_sha256"}
    if any(key not in value for key in proof.TOP_FIELDS - optional):
        return True
    containers = (
        ("confirmation", proof.CONFIRMATION_FIELDS),
        ("fix_locator", proof.FIX_FIELDS),
        ("command_source", proof.SOURCE_FIELDS),
        ("runtime", proof.RUNTIME_FIELDS - {"dependency_lock_sha256"}),
        ("oracle", proof.ORACLE_FIELDS),
        ("reverse_sample", proof.REVERSE_FIELDS),
        ("red_green_proof", proof.PROOF_FIELDS),
    )
    for key, required in containers:
        item = value.get(key)
        if not isinstance(item, dict) or not required <= set(item):
            return True
    for key in ("fixtures", "environment"):
        if not isinstance(value.get(key), list):
            return True
        allowed = proof.FIXTURE_FIELDS if key == "fixtures" else proof.ENV_FIELDS
        if any(not isinstance(item, dict) or set(item) != allowed for item in value[key]):
            return True
    artifacts = value["oracle"].get("artifacts")
    if (not isinstance(artifacts, list)
            or any(not isinstance(item, dict) or set(item) != proof.ARTIFACT_FIELDS
                   for item in artifacts)):
        return True
    return False


def _read_diff_records(data_dir):
    path = os.path.join(data_dir, "errors.jsonl")
    try:
        handle = open(path, "rb")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise proof.ProofFailure("RECORD_NOT_FOUND") from exc
    records = []
    with handle:
        for raw in handle:
            try:
                text = raw.decode("utf-8-sig").strip()
                if not text:
                    continue
                value = json.loads(text, object_pairs_hook=proof._pairs_no_duplicates,
                                   parse_constant=proof._reject_constant)
            except (UnicodeDecodeError, ValueError, TypeError) as exc:
                raise proof.ProofFailure("INVALID_RECORD") from exc
            if not isinstance(value, dict):
                raise proof.ProofFailure("INVALID_RECORD")
            records.append(value)
    return records


def _record_changes(old, root, data_dir, issues):
    record_id = old.get("record_id")
    if not isinstance(record_id, str) or not record_id:
        _add_issue(issues, "OLD_PROOF_RECORD_MISSING", pointer="/record_id")
        return []
    matches = [item for item in _read_diff_records(data_dir) if item.get("id") == record_id]
    if not matches:
        _add_issue(issues, "RECORD_NOT_FOUND", pointer="/record_id")
        return []
    if len(matches) != 1:
        _add_issue(issues, "AMBIGUOUS_IDENTITY", pointer="/record_id")
        return []
    record = matches[0]
    confirmation = old.get("confirmation")
    confirmation = confirmation if isinstance(confirmation, dict) else {}
    expected = {"status": "resolved", "command": None, "cwd": None,
                "confirmed": True, "evidence": confirmation.get("evidence"),
                "resolution": confirmation.get("resolution")}
    argv = old.get("argv")
    if isinstance(argv, list) and argv and all(isinstance(item, str) for item in argv):
        try:
            expected["command"] = shlex.join(argv)
        except ValueError:
            _add_issue(issues, "OLD_PROOF_ARGV_INVALID", pointer="/argv")
    else:
        _add_issue(issues, "OLD_PROOF_ARGV_INVALID", pointer="/argv")
    cwd = old.get("cwd")
    if proof._safe_rel(cwd, allow_dot=True) is not None:
        expected["cwd"] = os.path.realpath(os.path.join(root, *cwd.split("/")))
    else:
        _add_issue(issues, "OLD_PROOF_CWD_INVALID", pointer="/cwd")
    actual = {"status": record.get("status"), "command": record.get("command"),
              "cwd": record.get("cwd"), "confirmed": True,
              "evidence": record.get("evidence"), "resolution": record.get("resolution")}
    if isinstance(actual["cwd"], str):
        actual["cwd"] = os.path.realpath(actual["cwd"])
    if record.get("command_masked") is True:
        _add_issue(issues, "MASKED_COMMAND", pointer="/command")
    rows = []
    for key in sorted(expected):
        if expected[key] is None or expected[key] != actual[key] or type(expected[key]) is not type(actual[key]):
            rows.append(_change_row("/" + key, expected[key], actual[key]))
    return rows


def diff_proof(old, review, root, data_dir, proof_data):
    if not isinstance(old, dict):
        return _failed_diff("INVALID_SCHEMA", proof_data)
    if not isinstance(root, str) or not root.strip() or not os.path.isdir(root):
        return _failed_diff("INVALID_ROOT", proof_data)
    if not isinstance(data_dir, str) or not data_dir.strip():
        return _failed_diff("RECORD_NOT_FOUND", proof_data)
    if not _review_shape_valid(review):
        return _failed_diff("INVALID_SCHEMA", proof_data)
    if review["review"]["approved"] is not True:
        return _failed_diff("NOT_CONFIRMED", proof_data)
    try:
        proof._canonical(old)
        proof._canonical(review)
    except (TypeError, ValueError):
        return _failed_diff("INVALID_SCHEMA", proof_data)
    result = _diff_base(proof_data)
    issues = result["issues"]
    if _old_proof_shape_invalid(old):
        _add_issue(issues, "INVALID_PROOF_SHAPE")
    if proof._privacy_reason(proof._canonical(review), structured=True):
        _add_issue(issues, "NON_HERMETIC")
    try:
        before = proof._normalize(old)
    except (AttributeError, TypeError):
        before = copy.deepcopy(old)
        _add_issue(issues, "INVALID_PROOF_SHAPE")
    result["file_changes"] = _material_changes(old, review, root, issues)
    try:
        result["record_changes"] = _record_changes(old, root, data_dir, issues)
    except proof.ProofFailure as exc:
        _add_issue(issues, exc.code, pointer="/record_id")
    assembled = None
    try:
        assembled = _assemble(review, root, data_dir)
        after = proof._normalize(assembled)
        result["field_changes"] = _field_changes(before, after)
        validation = proof.validate_proof(assembled, root, data_dir)
        result["eligible"] = validation.get("ok") is True
        result["refusals"] = validation.get("refusals", [])
    except proof.ProofFailure as exc:
        result["refusals"] = [exc.code]
        _add_issue(issues, exc.code)
    except (KeyError, TypeError, ValueError):
        result["refusals"] = ["INVALID_SCHEMA"]
        _add_issue(issues, "INVALID_SCHEMA")
    result["issues"] = sorted(issues, key=lambda row: proof._canonical(row))
    result["field_changes"].sort(key=lambda row: row["pointer"])
    result["record_changes"].sort(key=lambda row: row["pointer"])
    result["file_changes"].sort(key=lambda row: (row["role"], row["path"], row["reason"]))
    result["complete"] = not issues
    result["same"] = (result["complete"] and result["eligible"]
                      and not result["field_changes"] and not result["record_changes"]
                      and not result["file_changes"] and not result["refusals"])
    result["ok"] = True
    if proof._privacy_reason(proof._canonical(result), structured=True):
        return _failed_diff("NON_HERMETIC", proof_data)
    return result


def _verify_base(proof_data=b""):
    return {
        "ok": False, "authentic": False, "complete": False, "eligible": False,
        "executed": False, "artifacts_written": [], "refusals": [], "failures": [],
        "checks": [], "issues": [], "proof_sha256": proof._sha(proof_data),
        "scope": {"repository_identity_verified": False, "runtime_execution_verified": False,
                  "historical_output_causation_verified": False},
    }


def _verify_check(result, name, passed, code=None, **details):
    row = {"name": name, "status": "pass" if passed else "fail"}
    if code and not passed:
        row["code"] = code
    row.update(details)
    result["checks"].append(row)
    if not passed:
        result["failures"].append(dict(row))
    return row


def _verify_materials(value, root, result):
    issues = result["issues"]
    declarations = _declared_materials(value, True, issues)
    grouped = {}
    for row in declarations:
        path = row["path"]
        if proof._safe_rel(path) is None:
            _add_issue(issues, "UNSAFE_PATH", role=row["role"], pointer=row["pointer"])
            continue
        key = (row["role"], path)
        grouped[key] = row
    green = value.get("red_green_proof")
    manifest_path = green.get("evidence_path") if isinstance(green, dict) else None
    manifest_data, _size, error = _read_material(root, manifest_path, _GIT_LIMITS["material_bytes"])
    manifest = None
    if error:
        _add_issue(issues, error, role="evidence_manifest")
    else:
        try:
            manifest = proof._loads_strict(manifest_data)
            proof._canonical(manifest)
        except (proof.ProofFailure, TypeError, ValueError):
            manifest = None
        if (not isinstance(manifest, dict) or set(manifest) != proof.EVIDENCE_FIELDS
                or type(manifest.get("schema_version")) is not int
                or manifest.get("schema_version") != proof.SCHEMA_VERSION
                or not isinstance(manifest.get("outputs"), list)):
            _add_issue(issues, "INVALID_EVIDENCE_MANIFEST", role="evidence_manifest")
            manifest = None
    if manifest is not None:
        seen = set()
        for index, item in enumerate(manifest["outputs"]):
            if not isinstance(item, dict) or set(item) != proof.OUTPUT_FIELDS:
                _add_issue(issues, "INVALID_EVIDENCE_MANIFEST",
                           pointer="/red_green_proof/evidence_path/outputs/%d" % index)
                continue
            phase, stream = item.get("phase"), item.get("stream")
            output_path = item.get("path")
            if (phase not in ("pre_fix", "post_fix", "reverse")
                    or stream not in ("stdout", "stderr") or (phase, stream) in seen
                    or not isinstance(output_path, str) or proof._safe_rel(output_path) is None
                    or proof._privacy_reason(output_path)
                    or type(item.get("size_bytes")) is not int or item["size_bytes"] < 0
                    or not proof._is_hash(item.get("sha256"))):
                _add_issue(issues, "INVALID_EVIDENCE_MANIFEST",
                           pointer="/red_green_proof/evidence_path/outputs/%d" % index)
                continue
            seen.add((phase, stream))
            role = "evidence_%s_%s" % (phase, stream)
            if (role, output_path) in grouped:
                _add_issue(issues, "INVALID_EVIDENCE_MANIFEST",
                           pointer="/red_green_proof/evidence_path/outputs/%d" % index)
                continue
            grouped[(role, output_path)] = {
                "role": role, "path": output_path,
                "expected_sha256": item["sha256"],
                "expected_size_bytes": item["size_bytes"],
            }
        for phase in ("pre_fix", "post_fix", "reverse"):
            for stream in ("stdout", "stderr"):
                if (phase, stream) not in seen:
                    _add_issue(issues, "MISSING_EVIDENCE_OUTPUT",
                               role="evidence_%s_%s" % (phase, stream))
    materials = {}
    for (role, path), row in sorted(grouped.items()):
        if proof._safe_rel(path) is None or proof._privacy_reason(path):
            _add_issue(issues, "UNSAFE_PATH", role=role)
            continue
        data, size, error = _read_material(root, path, _GIT_LIMITS["material_bytes"])
        name = "material:%s:%s" % (role, path)
        if error:
            _add_issue(issues, error, role=role)
            _verify_check(result, name, False, error, path=path, status_detail="unavailable")
            continue
        materials[(role, path)] = data
        actual_hash = proof._sha(data)
        expected_hash = row.get("expected_sha256")
        expected_size = row.get("expected_size_bytes")
        matched = ((expected_hash is None or expected_hash == actual_hash)
                   and (expected_size is None or expected_size == size))
        _verify_check(result, name, matched, None if matched else "MATERIAL_CHANGED",
                      path=path, expected_size_bytes=expected_size, actual_size_bytes=size,
                      expected_sha256=expected_hash, actual_sha256=actual_hash)
    return materials


def _worktree_parent_safe(repo, path):
    current = repo.root
    for part in path.split("/")[:-1]:
        current = os.path.join(current, part)
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            return True, None
        except OSError:
            return False, "FILE_UNREADABLE"
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return False, "UNSAFE_PATH"
    return True, None


def _worktree_data(repo, path, expected):
    safe, error = _worktree_parent_safe(repo, path)
    if not safe:
        return None, 0, error, False
    full = os.path.join(repo.root, *path.split("/"))
    if not proof._within(os.path.realpath(full), os.path.realpath(repo.root)):
        return None, 0, "UNSAFE_PATH", False
    try:
        info = os.lstat(full)
    except FileNotFoundError:
        return None, 0, "FILE_MISSING", False
    except OSError:
        return None, 0, "FILE_UNREADABLE", False
    if expected[0] == "160000":
        return None, 0, "WORKTREE_TYPE_UNSUPPORTED", False
    if stat.S_ISLNK(info.st_mode):
        if expected[0] != "120000":
            return None, 0, "", False
        try:
            data = os.fsencode(os.readlink(full))
        except OSError:
            return None, 0, "FILE_UNREADABLE", False
        return data, len(data), "", True
    if not stat.S_ISREG(info.st_mode) or expected[0] not in ("100644", "100755"):
        return None, 0, "", False
    actual_mode = "100755" if info.st_mode & 0o111 else "100644"
    data, size, error = _read_material(repo.root, path, _GIT_LIMITS["object_bytes"])
    return data, size, error, actual_mode == expected[0]


def verify_proof(value, root, repository, data_dir, proof_data):
    if not isinstance(value, dict):
        result = _verify_base(proof_data)
        result["issues"] = [{"code": "INVALID_PROOF_SHAPE"}]
        return result
    if not isinstance(root, str) or not root.strip() or not os.path.isdir(root):
        result = _verify_base(proof_data)
        result["issues"] = [{"code": "INVALID_ROOT"}]
        return result
    if not isinstance(data_dir, str) or not data_dir.strip():
        result = _verify_base(proof_data)
        result["refusals"] = ["RECORD_NOT_FOUND"]
        result["issues"] = [{"code": "RECORD_NOT_FOUND"}]
        return result
    result = _verify_base(proof_data)
    issues = result["issues"]
    try:
        proof._canonical(value)
    except (TypeError, ValueError):
        issues.append({"code": "INVALID_PROOF_SHAPE"})
        return result
    if _old_proof_shape_invalid(value):
        _add_issue(issues, "INVALID_PROOF_SHAPE")
    validation = proof.validate_proof(value, root, data_dir)
    result["eligible"] = validation.get("ok") is True
    result["refusals"] = validation.get("refusals", [])
    materials = _verify_materials(value, root, result)
    fix = value.get("fix_locator") if isinstance(value.get("fix_locator"), dict) else {}
    green = value.get("red_green_proof") if isinstance(value.get("red_green_proof"), dict) else {}
    post = fix.get("commit")
    pre = green.get("pre_fix_commit")
    files = fix.get("files")
    files_valid = (isinstance(files, list) and bool(files)
                   and all(isinstance(path, str) and proof._safe_rel(path) is not None
                           for path in files) and len(set(files)) == len(files))
    _verify_check(result, "commit_binding", isinstance(pre, str) and isinstance(post, str)
                  and pre != post and green.get("post_fix_commit") == post,
                  "COMMIT_BINDING_MISMATCH")
    if not files_valid:
        _add_issue(issues, "INVALID_FIX_FILES")
    patch_path = fix.get("patch_path")
    if not isinstance(patch_path, str):
        _add_issue(issues, "INVALID_PROOF_SHAPE", check="fix_patch")
    try:
        repo = _GitRepository(repository)
    except _GitError as exc:
        _add_issue(issues, exc.code, check="repository")
        repo = None
    before = after = None
    pre_tree = post_tree = None
    if repo is not None:
        if os.path.exists(os.path.join(repo.commondir, "shallow")):
            _add_issue(issues, "SHALLOW_REPOSITORY_UNSUPPORTED", check="ancestry_pre_post")
        for name, oid in (("pre_commit", pre), ("post_commit", post)):
            try:
                tree, _parents = repo.commit(oid)
                if name == "post_commit":
                    post_tree = tree
                else:
                    pre_tree = tree
                _verify_check(result, name, True, commit=oid)
            except _GitError as exc:
                _verify_check(result, name, False, exc.code, commit=oid if repo._valid_oid(oid) else None)
                _add_issue(issues, exc.code, check=name)
        try:
            head = repo.resolve_head()
            _verify_check(result, "head", True, commit=head)
        except _GitError as exc:
            _verify_check(result, "head", False, exc.code)
            _add_issue(issues, exc.code, check="head")
        if isinstance(pre, str) and isinstance(post, str) and repo._valid_oid(pre) and repo._valid_oid(post):
            try:
                _verify_check(result, "ancestry_pre_post", repo.is_ancestor(pre, post))
            except _GitError as exc:
                _verify_check(result, "ancestry_pre_post", False, exc.code)
                _add_issue(issues, exc.code, check="ancestry_pre_post")
            try:
                head = repo.resolve_head()
                _verify_check(result, "ancestry_head_post", repo.is_ancestor(post, head))
            except _GitError as exc:
                _verify_check(result, "ancestry_head_post", False, exc.code)
                _add_issue(issues, exc.code, check="ancestry_head_post")
        if pre_tree and post_tree:
            try:
                before = repo.tree(pre_tree)
                after = repo.tree(post_tree)
                changed = _changed_files(before, after)
                expected = set(files) if files_valid else set()
                _verify_check(result, "file_set", changed == expected,
                              "FILE_SET_MISMATCH", changed=sorted(changed), declared=sorted(expected))
            except _GitError as exc:
                _add_issue(issues, exc.code, check="file_set")
    patch_data = (materials.get(("fix_patch", patch_path))
                  if isinstance(patch_path, str) else None)
    if patch_data is not None and before is not None and after is not None:
        try:
            before_blobs = {path: repo.blob(meta[1]) for path, meta in before.items()}
            after_blobs = {path: repo.blob(meta[1]) for path, meta in after.items()}
            patch_changes, patched = _apply_patch(patch_data, before_blobs)
            changed = _changed_files(before, after)
            patch_names = set(patch_changes)
            set_ok = patch_names == changed
            content_ok = set_ok and all(patched.get(path) == after_blobs.get(path) for path in changed)
            _verify_check(result, "patch_semantics", content_ok,
                          None if content_ok else "PATCH_CONTENT_MISMATCH",
                          declared_files=sorted(patch_names))
            if not set_ok:
                _add_issue(issues, "PATCH_PATH_SET_MISMATCH", check="patch_semantics")
        except _GitError as exc:
            _verify_check(result, "patch_semantics", False, exc.code)
            _add_issue(issues, exc.code, check="patch_semantics")
    if files_valid and after is not None and repo is not None:
        for path in sorted(files):
            expected = after.get(path)
            if expected is None:
                full = os.path.join(repo.root, *path.split("/"))
                safe, error = _worktree_parent_safe(repo, path)
                if not safe or not proof._within(os.path.realpath(full), os.path.realpath(repo.root)):
                    code = error or "UNSAFE_PATH"
                    _verify_check(result, "worktree:" + path, False, code, path=path)
                    _add_issue(issues, code, check="worktree:" + path)
                    continue
                exists = os.path.lexists(full)
                _verify_check(result, "worktree:" + path, not exists,
                              "WORKTREE_MISMATCH", path=path)
                continue
            data, _size, error, metadata_ok = _worktree_data(repo, path, expected)
            if error:
                _verify_check(result, "worktree:" + path, False, error, path=path)
                _add_issue(issues, error, check="worktree:" + path)
                continue
            actual_hash = proof._sha(data)
            try:
                expected_hash = proof._sha(repo.blob(expected[1]))
            except _GitError as exc:
                _verify_check(result, "worktree:" + path, False, exc.code, path=path)
                _add_issue(issues, exc.code, check="worktree:" + path)
                continue
            matched = metadata_ok and actual_hash == expected_hash
            _verify_check(result, "worktree:" + path, matched,
                          None if matched else "WORKTREE_MISMATCH", path=path,
                          expected_mode=expected[0], expected_sha256=expected_hash,
                          actual_sha256=actual_hash)
    result["issues"] = sorted(issues, key=lambda row: proof._canonical(row))
    result["checks"].sort(key=lambda row: row["name"])
    result["failures"].sort(key=lambda row: row["name"])
    result["complete"] = not issues
    result["authentic"] = (result["complete"] and result["eligible"]
                           and not result["failures"] and not result["refusals"])
    result["ok"] = True
    if proof._privacy_reason(proof._canonical(result), structured=True):
        return _verify_base(proof_data)
    return result


def _failed_verify(code, proof_data=b""):
    result = _verify_base(proof_data)
    result["issues"] = [{"code": code}]
    return result


_AUDIT_REPOSITORY_CHECKS = {
    "commit_binding", "pre_commit", "post_commit", "head", "ancestry_pre_post",
    "ancestry_head_post", "file_set",
}
_AUDIT_MATERIAL_ROLES = {
    "fix_patch", "command_source", "reverse_patch", "fixture", "oracle_artifact",
    "evidence_manifest", "evidence_pre_fix_stdout", "evidence_pre_fix_stderr",
    "evidence_post_fix_stdout", "evidence_post_fix_stderr", "evidence_reverse_stdout",
    "evidence_reverse_stderr",
}


def _audit_base(issues=None):
    return {
        "ok": False, "all_authentic": False, "executed": False, "artifacts_written": [],
        "issues": list(issues or []),
        "scope": {"repository_identity_verified": False, "runtime_execution_verified": False,
                  "historical_output_causation_verified": False},
        "summary": {"total": 0, "current": 0, "expired": 0, "ineligible": 0,
                    "invalid": 0, "indeterminate": 0},
        "proofs": [],
    }


def _audit_reasons(verification):
    failed_checks = [row for row in verification.get("checks", [])
                     if isinstance(row, dict) and row.get("status") == "fail"]
    issues = [row for row in verification.get("issues", []) if isinstance(row, dict)]
    names = {row.get("name") for row in failed_checks}
    issue_checks = {row.get("check") for row in issues}
    reasons = []
    if (any(isinstance(name, str) and name.startswith("material:") for name in names)
            or any(row.get("role") in _AUDIT_MATERIAL_ROLES
                   or row.get("code") in {"INVALID_EVIDENCE_MANIFEST", "MISSING_EVIDENCE_OUTPUT"}
                   for row in issues)):
        reasons.append("material")
    if (any(isinstance(name, str) and name.startswith("worktree:") for name in names)
            or any(isinstance(name, str) and name.startswith("worktree:") for name in issue_checks)):
        reasons.append("worktree")
    if names & _AUDIT_REPOSITORY_CHECKS or issue_checks & _AUDIT_REPOSITORY_CHECKS:
        reasons.append("repository")
    return [reason for reason in ("repository", "material", "worktree") if reason in reasons]


def _audit_classify(verification):
    if verification.get("ok") is not True:
        return "invalid", []
    if any(row.get("code") == "INVALID_PROOF_SHAPE"
           for row in verification.get("issues", [])):
        return "invalid", []
    reasons = _audit_reasons(verification)
    if reasons:
        return "expired", reasons
    if verification.get("authentic") is True:
        return "current", []
    if verification.get("complete") is True:
        if verification.get("eligible") is False and not verification.get("failures"):
            return "ineligible", []
        return "invalid", []
    return "indeterminate", []


def audit_proofs(proof_dir, root, repository, data_dir):
    result = _audit_base()
    if not isinstance(proof_dir, str) or not proof_dir.strip() or not os.path.isdir(proof_dir):
        result["issues"] = [{"code": "INVALID_PROOF_DIR"}]
        return result
    try:
        with os.scandir(proof_dir) as entries:
            paths = sorted((entry.name for entry in entries
                            if entry.name.lower().endswith(".json")
                            and entry.is_file(follow_symlinks=False)))
    except OSError:
        result["issues"] = [{"code": "PROOF_DIR_UNREADABLE"}]
        return result
    if not paths:
        result["issues"] = [{"code": "NO_PROOF_FILES"}]
        return result
    for rel in paths:
        proof_data = b""
        try:
            proof_data = proof.load_json_bytes(os.path.join(proof_dir, rel))
            value = proof._loads_strict(proof_data)
            verification = verify_proof(value, root, repository, data_dir, proof_data)
        except proof.ProofFailure as exc:
            verification = _failed_verify(exc.code, proof_data)
        status, reasons = _audit_classify(verification)
        result["proofs"].append({"path": rel, "status": status, "reasons": reasons,
                                 "verification": verification})
        result["summary"]["total"] += 1
        result["summary"][status] += 1
    result["all_authentic"] = result["summary"]["current"] == result["summary"]["total"]
    result["ok"] = True
    if proof._privacy_reason(proof._canonical(result), structured=True):
        return _audit_base([{"code": "NON_HERMETIC"}])
    return result


_INDEX_LIMITS = {"files": 100000, "material_bytes": proof.MATERIAL_LIMIT_BYTES}


def _index_ref_key(root, path):
    return os.path.normcase(os.path.realpath(os.path.join(root, path)))


def _index_base(issues=None):
    return {
        "ok": False, "complete": False, "scan_complete": False,
        "executed": False, "artifacts_written": [], "issues": list(issues or []),
        "scope": {"repository_identity_verified": False, "runtime_execution_verified": False,
                  "historical_output_causation_verified": False},
        "summary": {"directories": 0, "proof_files": 0, "indexed_proofs": 0,
                    "groups": 0, "duplicate_proofs": 0, "orphaned_evidence": 0,
                    "missing_materials": 0},
        "groups": [], "duplicate_proofs": [], "orphaned_evidence": [], "missing_materials": [],
    }


def _index_material_rows(value, root, proof_path, result):
    rows = _declared_materials(value, True, [])
    referenced = set()
    manifest_data = None
    for row in rows:
        path = row["path"]
        if proof._safe_rel(path) is None or proof._privacy_reason(path):
            _add_issue(result["issues"], "UNSAFE_PATH", proof=proof_path,
                       role=row["role"], pointer=row["pointer"])
            result["missing_materials"].append({
                "proof": proof_path, "role": row["role"], "path": path,
                "pointer": row["pointer"], "reason": "UNSAFE_PATH",
            })
            continue
        data, _size, error = _read_material(root, path, _INDEX_LIMITS["material_bytes"])
        if error:
            _add_issue(result["issues"], error, proof=proof_path,
                       role=row["role"], path=path)
            result["missing_materials"].append({
                "proof": proof_path, "role": row["role"], "path": path,
                "pointer": row["pointer"], "reason": error,
            })
            continue
        referenced.add(_index_ref_key(root, path))
        if row["role"] == "evidence_manifest":
            manifest_data = data
    if manifest_data is None:
        return referenced
    try:
        manifest = proof._loads_strict(manifest_data)
        proof._canonical(manifest)
    except (proof.ProofFailure, TypeError, ValueError):
        manifest = None
    if (not isinstance(manifest, dict) or set(manifest) != proof.EVIDENCE_FIELDS
            or type(manifest.get("schema_version")) is not int
            or manifest.get("schema_version") != proof.SCHEMA_VERSION
            or not isinstance(manifest.get("outputs"), list)):
        _add_issue(result["issues"], "INVALID_EVIDENCE_MANIFEST", proof=proof_path,
                   pointer="/red_green_proof/evidence_path")
        return referenced
    seen = set()
    for index, item in enumerate(manifest["outputs"]):
        pointer = "/red_green_proof/evidence_path/outputs/%d/path" % index
        if not isinstance(item, dict) or set(item) != proof.OUTPUT_FIELDS:
            _add_issue(result["issues"], "INVALID_EVIDENCE_MANIFEST", proof=proof_path,
                       pointer=pointer)
            continue
        phase, stream = item.get("phase"), item.get("stream")
        path = item.get("path")
        if (phase not in ("pre_fix", "post_fix", "reverse")
                or stream not in ("stdout", "stderr") or (phase, stream) in seen
                or proof._safe_rel(path) is None or proof._privacy_reason(path)
                or type(item.get("size_bytes")) is not int or item["size_bytes"] < 0
                or not proof._is_hash(item.get("sha256"))):
            _add_issue(result["issues"], "INVALID_EVIDENCE_MANIFEST", proof=proof_path,
                       pointer=pointer)
            continue
        seen.add((phase, stream))
        role = "evidence_%s_%s" % (phase, stream)
        _data, _size, error = _read_material(root, path, _INDEX_LIMITS["material_bytes"])
        if error:
            _add_issue(result["issues"], error, proof=proof_path, role=role, path=path)
            result["missing_materials"].append({
                "proof": proof_path, "role": role, "path": path,
                "pointer": pointer, "reason": error,
            })
        else:
            referenced.add(_index_ref_key(root, path))
    for phase in ("pre_fix", "post_fix", "reverse"):
        for stream in ("stdout", "stderr"):
            if (phase, stream) not in seen:
                role = "evidence_%s_%s" % (phase, stream)
                _add_issue(result["issues"], "MISSING_EVIDENCE_OUTPUT", proof=proof_path,
                           role=role)
                result["missing_materials"].append({
                    "proof": proof_path, "role": role, "path": None,
                    "pointer": "/red_green_proof/evidence_path/outputs", "reason": "MISSING_EVIDENCE_OUTPUT",
                })
    return referenced


def _index_orphans(root, referenced, proof_paths, result):
    files = 0

    def walk_error(exc):
        path = os.path.relpath(exc.filename, root) if exc.filename else "."
        _add_issue(result["issues"], "FILE_UNREADABLE", path=path.replace(os.sep, "/"))
        result["scan_complete"] = False

    for directory, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
        dirs[:] = sorted(name for name in dirs
                         if not os.path.islink(os.path.join(directory, name)))
        for name in sorted(names):
            full = os.path.join(directory, name)
            try:
                info = os.lstat(full)
            except OSError:
                _add_issue(result["issues"], "FILE_UNREADABLE", path=os.path.relpath(full, root))
                result["scan_complete"] = False
                continue
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                continue
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            files += 1
            if files > _INDEX_LIMITS["files"]:
                _add_issue(result["issues"], "RESOURCE_LIMIT", path=".")
                result["scan_complete"] = False
                return
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if _index_ref_key(root, rel) in referenced or os.path.normcase(os.path.realpath(full)) in proof_paths:
                continue
            result["orphaned_evidence"].append({"path": rel, "size_bytes": info.st_size})
    result["orphaned_evidence"].sort(key=lambda row: row["path"])


def index_proofs(proof_dirs, root):
    result = _index_base()
    if not isinstance(root, str) or not root.strip() or not os.path.isdir(root):
        result["issues"] = [{"code": "INVALID_ROOT"}]
        return result
    if not isinstance(proof_dirs, list) or not proof_dirs:
        result["issues"] = [{"code": "INVALID_PROOF_DIRS"}]
        return result
    directories = []
    seen_dirs = set()
    for input_index, value in enumerate(proof_dirs, 1):
        alias = "d%d" % input_index
        if not isinstance(value, str) or not value.strip():
            result["issues"].append({"code": "INVALID_PROOF_DIR", "directory": alias})
            continue
        real = os.path.realpath(value)
        if real in seen_dirs:
            continue
        seen_dirs.add(real)
        directories.append((alias, value, real))
    if not directories:
        result["issues"] = [{"code": "INVALID_PROOF_DIRS"}]
        return result
    result["summary"]["directories"] = len(directories)
    discovered = []
    proof_paths = set()
    valid_dirs = 0
    for alias, original, real in directories:
        if not os.path.isdir(real):
            _add_issue(result["issues"], "INVALID_PROOF_DIR", directory=alias)
            result["scan_complete"] = False
            continue
        try:
            with os.scandir(real) as entries:
                names = sorted(entry.name for entry in entries
                               if entry.name.lower().endswith(".json")
                               and entry.is_file(follow_symlinks=False))
        except OSError:
            _add_issue(result["issues"], "PROOF_DIR_UNREADABLE", directory=alias)
            result["scan_complete"] = False
            continue
        valid_dirs += 1
        for name in names:
            discovered.append((alias, name, os.path.join(real, name)))
    if not valid_dirs:
        result["ok"] = False
        return result
    result["summary"]["proof_files"] = len(discovered)
    if not discovered:
        result["issues"] = [{"code": "NO_PROOF_FILES"}]
        return result
    groups = {}
    duplicates = {}
    referenced = set()
    for alias, name, full in discovered:
        proof_path = alias + "/" + name
        proof_paths.add(os.path.normcase(os.path.realpath(full)))
        try:
            value, proof_data = proof.load_json_file(full)
        except proof.ProofFailure as exc:
            _add_issue(result["issues"], exc.code, proof=proof_path)
            continue
        if not isinstance(value, dict) or _old_proof_shape_invalid(value):
            _add_issue(result["issues"], "INVALID_PROOF_SHAPE", proof=proof_path)
            continue
        fix = value.get("fix_locator")
        repository_id, commit = fix.get("repository_id"), fix.get("commit")
        if (not isinstance(repository_id, str) or not repository_id
                or not isinstance(commit, str) or not commit
                or not isinstance(value.get("record_id"), str)
                or proof._RECORD_ID.fullmatch(value["record_id"]) is None):
            _add_issue(result["issues"], "INVALID_PROOF_SHAPE", proof=proof_path)
            continue
        if os.path.isabs(repository_id):
            return _index_base([{"code": "NON_HERMETIC"}])
        proof_hash = proof._sha(proof_data)
        entry = {"path": proof_path, "proof_sha256": proof_hash,
                 "record_id": value.get("record_id")}
        groups.setdefault((repository_id, commit), []).append(entry)
        duplicates.setdefault(proof_hash, []).append({
            "path": proof_path, "repository_id": repository_id, "commit": commit,
        })
        referenced.update(_index_material_rows(value, root, proof_path, result))
    result["groups"] = [
        {"repository_id": repository_id, "commit": commit,
         "proofs": sorted(rows, key=lambda row: row["path"])}
        for (repository_id, commit), rows in sorted(groups.items())
    ]
    result["duplicate_proofs"] = [
        {"proof_sha256": proof_hash, "paths": sorted(row["path"] for row in rows),
         "repository_id": rows[0]["repository_id"], "commit": rows[0]["commit"]}
        for proof_hash, rows in sorted(duplicates.items()) if len(rows) > 1
    ]
    result["missing_materials"].sort(key=lambda row: proof._canonical(row))
    _index_orphans(root, referenced, proof_paths, result)
    result["summary"].update({
        "indexed_proofs": sum(len(group["proofs"]) for group in result["groups"]),
        "groups": len(result["groups"]),
        "duplicate_proofs": len(result["duplicate_proofs"]),
        "orphaned_evidence": len(result["orphaned_evidence"]),
        "missing_materials": len(result["missing_materials"]),
    })
    result["issues"].sort(key=lambda row: proof._canonical(row))
    result["complete"] = not result["issues"] and not result["missing_materials"]
    result["scan_complete"] = result["scan_complete"] or not any(
        row.get("code") in {"INVALID_PROOF_DIR", "PROOF_DIR_UNREADABLE", "FILE_UNREADABLE", "RESOURCE_LIMIT"}
        for row in result["issues"])
    result["ok"] = True
    if proof._privacy_reason(proof._canonical(result), structured=True):
        return _index_base([{"code": "NON_HERMETIC"}])
    return result


def _parser():
    parser = common.JsonArgumentParser(description="组装或只读核验修复证明；绝不执行任何命令")
    sub = parser.add_subparsers(dest="command", required=True)
    child = sub.add_parser("assemble")
    child.add_argument("--review", required=True)
    child.add_argument("--root", required=True)
    child.add_argument("--data-dir", required=True)
    child.add_argument("--output", required=True)
    child = sub.add_parser("diff")
    child.add_argument("--proof", required=True)
    child.add_argument("--review", required=True)
    child.add_argument("--root", required=True)
    child.add_argument("--data-dir", required=True)
    child = sub.add_parser("verify")
    child.add_argument("--proof", required=True)
    child.add_argument("--root", required=True)
    child.add_argument("--repository", required=True)
    child.add_argument("--data-dir", required=True)
    child = sub.add_parser("audit")
    child.add_argument("--proof-dir", required=True)
    child.add_argument("--root", required=True)
    child.add_argument("--repository", required=True)
    child.add_argument("--data-dir", required=True)
    child = sub.add_parser("index")
    child.add_argument("--proof-dir", required=True, action="append")
    child.add_argument("--root", required=True)
    return parser


def main(argv=None):
    common.force_utf8_output()
    args = _parser().parse_args(argv)
    proof_data = b""
    try:
        if args.command == "index":
            result = index_proofs(args.proof_dir, args.root)
        elif args.command == "audit":
            result = audit_proofs(args.proof_dir, args.root, args.repository, args.data_dir)
        elif args.command == "verify":
            proof_data = proof.load_json_bytes(args.proof)
            value = proof._loads_strict(proof_data)
            result = verify_proof(value, args.root, args.repository, args.data_dir, proof_data)
        else:
            review, _review_data = proof.load_json_file(args.review)
            if args.command == "assemble":
                result = assemble_proof(review, args.root, args.data_dir, args.output)
            else:
                proof_data = proof.load_json_bytes(args.proof)
                old = proof._loads_strict(proof_data)
                result = diff_proof(old, review, args.root, args.data_dir, proof_data)
    except proof.ProofFailure as exc:
        if args.command == "index":
            result = _index_base([{"code": exc.code}])
        elif args.command == "audit":
            result = _audit_base([{"code": exc.code}])
        elif args.command == "verify":
            result = _failed_verify(exc.code, proof_data)
        elif args.command == "diff":
            result = _failed_diff(exc.code, proof_data)
        else:
            result = proof._base_result([exc.code])
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(common.main_guard(main, "proof_assembly.py"))
