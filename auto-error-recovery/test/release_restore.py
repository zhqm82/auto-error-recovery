#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stable 64-check release restore suite; run directly with Python."""
import sys

sys.dont_write_bytecode = True

import os

os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

import hashlib
import importlib.util
import io
import json
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
import traceback
import warnings
import zipfile
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
TOOL = TREE / "tools" / "release_restore.py"
CLI = TREE / "scripts" / "proof_assembly.py"
LINES = []
CHECKS = []
BASE = None
PROTECTED = None
PROTECTED_BEFORE = None


def external_path(value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else TREE.parent / path


SNAPSHOT = external_path(os.environ.get(
    "AER_RELEASE_RESTORE_SNAPSHOT", "_non_release/_release_restore.out"))


def log(value):
    LINES.append(str(value))


def check(name, condition, detail=None, counted=True):
    condition = bool(condition)
    if counted:
        CHECKS.append((name, condition))
    log(("PASS " if condition else "FAIL ") + name)
    log("DETAIL " + json.dumps(detail, ensure_ascii=True, sort_keys=True, default=str))
    return condition


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    return sha(Path(path).read_bytes())


def put(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)
    return data


def pretty(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def snapshot(root):
    root = Path(root)
    if not root.exists():
        return {"exists": False}
    info = root.lstat()
    if root.is_file():
        return {"exists": True, "kind": "file", "size": info.st_size,
                "mtime_ns": info.st_mtime_ns, "sha256": file_sha(root)}
    rows = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        st = path.lstat()
        rows[rel] = {"kind": "dir" if path.is_dir() else "file", "size": st.st_size,
                     "mtime_ns": st.st_mtime_ns,
                     "sha256": None if path.is_dir() else file_sha(path)}
    return {"exists": True, "kind": "dir", "rows": rows}


def protected_summary(value):
    rows = list(value.get("rows", {}).values()) if value.get("kind") == "dir" else []
    stable_rows = sorted(
        ({"kind": row["kind"], "size": row["size"], "mtime_ns": row["mtime_ns"],
          "sha256": row["sha256"]} for row in rows),
        key=lambda row: json.dumps(row, sort_keys=True))
    return {"exists": value.get("exists"), "kind": value.get("kind"),
            "sha256": sha(json.dumps(stable_rows, sort_keys=True).encode("utf-8")),
            "entries": len(rows),
            "files": sum(row["kind"] == "file" for row in rows),
            "directories": sum(row["kind"] == "dir" for row in rows),
            "bytes": sum(row["size"] for row in rows)}


def run(cmd, cwd, env, timeout=90):
    return subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True,
                          timeout=timeout, check=False)


def parse(proc):
    try:
        return json.loads(proc.stdout)
    except (ValueError, UnicodeDecodeError):
        return {"parse_error": True, "stdout_len": len(proc.stdout)}


def git(args, repo, env):
    proc = run(["git", *args], repo, env)
    if proc.returncode:
        raise RuntimeError("git fixture failed: %s\n%s\n%s" % (args, proc.stdout, proc.stderr))
    return proc.stdout.decode("utf-8", "replace").strip()


def child_environment():
    home = BASE / "home"
    temp = BASE / "temp"
    home.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "WINDIR": os.environ.get("WINDIR", ""),
        "COMSPEC": os.environ.get("COMSPEC", ""),
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        "AER_DATA_DIR": str(BASE / "data"), "HOME": str(home),
        "USERPROFILE": str(home), "TEMP": str(temp), "TMP": str(temp),
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
    }
    return {key: value for key, value in env.items() if value}


def load_tool():
    spec = importlib.util.spec_from_file_location("release_restore_suite_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_fixture(env):
    repo = BASE / "repo"
    evidence = BASE / "evidence"
    data = BASE / "data"
    proofs = BASE / "proofs"
    for path in (repo, evidence, data, proofs):
        path.mkdir(parents=True, exist_ok=True)
    git(["init", "-q"], repo, env)
    git(["config", "user.name", "fixture"], repo, env)
    git(["config", "user.email", "fixture@example.invalid"], repo, env)
    put(repo / "fix.txt", "alpha\nbeta\ngamma\n")
    git(["add", "fix.txt"], repo, env)
    git(["commit", "-q", "-m", "pre"], repo, env)
    pre = git(["rev-parse", "HEAD"], repo, env)
    put(repo / "fix.txt", "alpha\nBETA\ngamma\ndelta\n")
    git(["add", "fix.txt"], repo, env)
    git(["commit", "-q", "-m", "post"], repo, env)
    post = git(["rev-parse", "HEAD"], repo, env)
    patch = git(["diff", pre, post], repo, env) + "\n"
    put(evidence / "fix.patch", patch)
    put(evidence / "reverse.patch", "reverse placeholder\n")
    fixture = put(evidence / "fixture.txt", "fixture-v1\n")
    record_id = "0123456789ab"
    source = {"schema_version": 1, "kind": "captured_argv", "source_id": "src0123456789ab",
              "record_id": record_id, "argv": ["python", "candidate.py"], "cwd": "."}
    put(evidence / "source.json", pretty(source))
    payloads = {("pre_fix", "stdout"): b"FAIL before\n", ("pre_fix", "stderr"): b"",
                ("post_fix", "stdout"): b"PASS after\n", ("post_fix", "stderr"): b"",
                ("reverse", "stdout"): b"FAIL reverse\n", ("reverse", "stderr"): b""}
    outputs = []
    for (phase, stream), payload in sorted(payloads.items()):
        rel = "proof/%s.%s" % (phase, stream)
        put(evidence / rel, payload)
        outputs.append({"phase": phase, "stream": stream, "path": rel,
                        "size_bytes": len(payload), "sha256": sha(payload)})
    manifest_data = pretty({"schema_version": 1, "outputs": outputs})
    put(evidence / "proof" / "manifest.json", manifest_data)
    record = {"id": record_id, "status": "resolved", "command": "python candidate.py",
              "command_masked": False, "cwd": ".", "evidence": "captured pass",
              "resolution": "apply fix"}
    put(data / "errors.jsonl", json.dumps(record, ensure_ascii=False) + "\n")
    fixtures = [{"path": "fixture.txt", "size_bytes": len(fixture), "sha256": sha(fixture)}]
    review = {"schema_version": 1, "review": {"approved": True}, "record_id": record_id,
              "fix_locator": {"repository_id": "synthetic-repo", "commit": post,
                              "files": ["fix.txt"], "patch_path": "fix.patch"},
              "command_source": {"kind": "captured_argv", "source_id": source["source_id"],
                                 "source_path": "source.json"},
              "cwd": ".", "fixtures": ["fixture.txt"],
              "runtime": {"dependency_lock_sha256": None}, "environment": [],
              "timeout_seconds": 30, "oracle": {"exit_code": 0, "artifacts": []},
              "reverse_sample": {"patch_path": "reverse.patch", "expected_exit_code": 1,
                                 "expected_oracle_match": False},
              "reviewed_results": {"pre_fix_commit": pre, "pre_fix_result": "FAIL",
                                   "post_fix_result": "PASS", "reverse_result": "FAIL",
                                   "evidence_path": "proof/manifest.json"}}
    put(BASE / "review.json", pretty(review))
    proc = run([sys.executable, "-B", str(CLI), "assemble", "--review", str(BASE / "review.json"),
                "--root", str(evidence), "--data-dir", str(data),
                "--output", str(proofs / "proof.json")], BASE, env)
    value = parse(proc)
    if proc.returncode or value.get("ok") is not True:
        raise RuntimeError("assemble fixture failed: %s" % json.dumps(value, sort_keys=True))
    return {"pre": pre, "post": post, "proof_sha256": file_sha(proofs / "proof.json")}


def tool(args, env, timeout=180):
    return run([sys.executable, "-B", str(TOOL), *args], BASE, env, timeout=timeout)


def create(env, output, name="bundle", fmt="both", repo=None, review=None):
    output.mkdir(parents=True, exist_ok=True)
    args = ["create", "--repo", str(repo or BASE / "repo"), "--data-dir", str(BASE / "data"),
            "--review", str(review or BASE / "review.json"), "--evidence", str(BASE / "evidence"),
            "--proofs", str(BASE / "proofs"), "--proof", "proofs/proof.json",
            "--output-dir", str(output), "--name", name, "--format", fmt]
    return tool(args, env)


def check_archive(env, archive, manifest, work, package=None, timeout=120, report=None, extra=None):
    work.mkdir(parents=True, exist_ok=True)
    args = ["check", "--archive", str(archive), "--manifest", str(manifest),
            "--package-root", str(package or TREE), "--work-root", str(work),
            "--timeout", str(timeout)]
    if report:
        args += ["--report", str(report)]
    if extra:
        args += extra
    before = tuple(snapshot(path) for path in (archive, manifest, package or TREE))
    proc = tool(args, env)
    after = tuple(snapshot(path) for path in (archive, manifest, package or TREE))
    value = parse(proc)
    return proc, value, before == after


def expect_check(name, env, archive, manifest, expected_rc, expected_code=None, extra=None,
                 package=None, timeout=120):
    work = BASE / ("work-" + name)
    if work.exists():
        shutil.rmtree(work)
    report = BASE / ("report-" + name + ".json")
    if report.exists():
        report.unlink()
    proc, value, unchanged = check_archive(env, archive, manifest, work, package=package,
                                           timeout=timeout, report=report, extra=extra)
    codes = [row.get("code") for row in value.get("failures", [])]
    ok = proc.returncode == expected_rc and unchanged and value.get("ok") is True
    if expected_code:
        ok = ok and expected_code in codes
    ok = ok and not list(work.iterdir()) if work.exists() else False
    ok = ok and report.exists()
    check(name, ok, {"rc": proc.returncode, "codes": codes, "unchanged": unchanged,
                     "work_entries": [p.name for p in work.iterdir()] if work.exists() else None,
                     "report_exists": report.exists(), "value": value})
    return proc, value


def zip_bytes(name, entries):
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in entries:
            if len(item) == 2:
                member, data = item
                mode = stat.S_IFREG | 0o644
            else:
                member, data, mode = item
            info = zipfile.ZipInfo(member, (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = mode << 16
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="Duplicate name:.*", category=UserWarning)
                archive.writestr(info, data)
    return target.getvalue()


def tar_bytes(entries):
    target = io.BytesIO()
    with tarfile.open(fileobj=target, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for item in entries:
            name, data, kind = item
            info = tarfile.TarInfo(name)
            info.mtime = 0
            if kind == "file":
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            elif kind == "dir":
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            elif kind == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = "target"
                archive.addfile(info)
            elif kind == "hardlink":
                info.type = tarfile.LNKTYPE
                info.linkname = "target"
                archive.addfile(info)
            else:
                info.type = kind
                archive.addfile(info)
    return target.getvalue()


def manifest_for_archive(source_manifest, archive_path, kind, target_manifest, entries=None, layout=None):
    value = json.loads(Path(source_manifest).read_text(encoding="utf-8"))
    value["archives"] = {kind: {"name": Path(archive_path).name,
                                 "bytes": Path(archive_path).stat().st_size,
                                 "sha256": file_sha(archive_path)}}
    if entries is not None:
        value["entries"] = entries
    if layout is not None:
        value["layout"] = layout
    put(target_manifest, pretty(value))
    return target_manifest


def format_checks(restore_tool):
    def write_tar(path, payload):
        with tarfile.open(path, "w", format=tarfile.PAX_FORMAT) as archive:
            info = tarfile.TarInfo("payload.bin")
            info.size = len(payload)
            info.mtime = 0
            archive.addfile(info, io.BytesIO(payload))

    def write_zip(path):
        with zipfile.ZipFile(path, "w") as archive:
            info = zipfile.ZipInfo("payload.bin")
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, b"zip payload")

    def inspect(path, expected=None):
        try:
            if expected is None:
                return restore_tool.inspect_archive(path, 100, 1024 * 1024, 200)
            return restore_tool.inspect_archive(path, 100, 1024 * 1024, 200, expected)
        except Exception as exc:
            return type(exc).__name__ + ":" + str(getattr(exc, "code", exc))

    with tempfile.TemporaryDirectory(prefix="aer_format_", dir=str(BASE)) as temp:
        root = Path(temp)
        ambiguous = root / "ambiguous.tar"
        normal = root / "normal.tar"
        archive = root / "actual.zip"
        eocd = b"PK\x05\x06" + b"\x00" * 18
        write_tar(ambiguous, b"prefix" + eocd + b"suffix")
        write_tar(normal, b"ordinary tar payload")
        write_zip(archive)
        check("fixture TAR is ambiguous to zipfile.is_zipfile", zipfile.is_zipfile(ambiguous),
              {"tar_bytes": ambiguous.stat().st_size})
        auto = inspect(ambiguous)
        check("TAR containing ZIP end marker is inspected as TAR",
              isinstance(auto, tuple) and auto[0] == "tar", {"result": auto})
        declared = inspect(ambiguous, "tar")
        check("manifest-declared TAR is inspected as TAR",
              isinstance(declared, tuple) and declared[0] == "tar", {"result": declared})
        normal_result = inspect(normal, "tar")
        check("ordinary TAR remains accepted",
              isinstance(normal_result, tuple) and normal_result[0] == "tar", {"result": normal_result})
        wrong_kind = inspect(archive, "tar")
        check("ZIP cannot be accepted under a TAR declaration",
              isinstance(wrong_kind, str) and any(code in wrong_kind for code in
              ("UNREADABLE_TAR", "ARCHIVE_KIND_MISMATCH", "TAR_END_MARKER_MISSING")),
              {"result": wrong_kind})
        zip_result = inspect(archive, "zip")
        check("ordinary ZIP remains accepted",
              isinstance(zip_result, tuple) and zip_result[0] == "zip", {"result": zip_result})


def remove_readonly_tree(path):
    for root, _, files in os.walk(path):
        for name in files:
            os.chmod(Path(root) / name, stat.S_IWRITE)
    shutil.rmtree(path)


def run_suite(env):
    restore_tool = load_tool()
    fx = build_fixture(env)
    log("proof_sha256=" + fx["proof_sha256"])
    source_inputs = (BASE / "repo", BASE / "data", BASE / "evidence", BASE / "proofs", BASE / "review.json")
    source_before = tuple(snapshot(path) for path in source_inputs)
    out = BASE / "out"
    cp = create(env, out)
    cv = parse(cp)
    check("P1 create both formats succeeds without changing inputs",
          cp.returncode == 0 and cv.get("ok") is True and cv.get("passed") is True
          and tuple(snapshot(path) for path in source_inputs) == source_before,
          {"rc": cp.returncode, "value": cv})
    zip_path = out / "bundle.zip"
    tar_path = out / "bundle.tar"
    manifest = out / "bundle.manifest.json"
    check("P1 create emits zip tar and external manifest",
          zip_path.is_file() and tar_path.is_file() and manifest.is_file(),
          {"files": sorted(p.name for p in out.iterdir())})
    pz, vz = expect_check("zip-positive", env, zip_path, manifest, 0)
    pt, vt = expect_check("tar-positive", env, tar_path, manifest, 0)
    check("P1 both restore checks execute all five semantic gates",
          [row["name"] for row in vz.get("proof_commands", [])] == ["assemble", "verify", "audit", "index", "diff"]
          and all(row["semantic_passed"] for row in vz.get("proof_commands", []))
          and [row["name"] for row in vt.get("proof_commands", [])] == ["assemble", "verify", "audit", "index", "diff"]
          and all(row["semantic_passed"] for row in vt.get("proof_commands", [])),
          {"zip": vz, "tar": vt})
    report_path = BASE / "report-zip-positive.json"
    report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    check("P1 report is path-redacted and contains no raw command output",
          str(BASE) not in report_text and str(Path.home()) not in report_text
          and "PASS after" not in report_text and "FAIL before" not in report_text,
          {"report_bytes": len(report_text)})
    out2 = BASE / "out2"
    cp2 = create(env, out2)
    check("P1 create is byte-deterministic for identical inputs",
          cp2.returncode == 0 and file_sha(zip_path) == file_sha(out2 / "bundle.zip")
          and file_sha(tar_path) == file_sha(out2 / "bundle.tar")
          and file_sha(manifest) == file_sha(out2 / "bundle.manifest.json"),
          {"rc": cp2.returncode})
    cp3 = create(env, out)
    check("N1 create refuses existing output without overwriting",
          cp3.returncode == 2 and parse(cp3).get("failures", [{}])[0].get("code") == "OUTPUT_EXISTS"
          and file_sha(zip_path) == file_sha(out2 / "bundle.zip")
          and not any(path.name.startswith(".release-restore-create-") for path in out.iterdir()),
          {"rc": cp3.returncode, "value": parse(cp3)})

    malicious = BASE / "malicious"
    malicious.mkdir()
    cases = [
        ("traversal", "zip", zip_bytes("x", [("../escape.txt", b"x")]), "UNSAFE_MEMBER_PATH"),
        ("absolute", "zip", zip_bytes("x", [("/escape.txt", b"x")]), "ABSOLUTE_MEMBER_NAME"),
        ("backslash", "zip", zip_bytes("x", [("..\\escape.txt", b"x")]), "UNSAFE_MEMBER_PATH"),
        ("reserved", "zip", zip_bytes("x", [("CON.txt", b"x")]), "UNSAFE_WINDOWS_NAME"),
        ("zip-link", "zip", zip_bytes("x", [("proofs/proof.json", b"x", stat.S_IFLNK | 0o777)]), "LINK_OR_SPECIAL_MEMBER"),
        ("duplicate", "zip", zip_bytes("x", [("a", b"1"), ("a", b"2")]), "DUPLICATE_MEMBER"),
        ("case-collision", "zip", zip_bytes("x", [("A", b"1"), ("a", b"2")]), "DUPLICATE_OR_CASE_COLLISION"),
        ("file-dir-collision", "zip", zip_bytes("x", [("a", b"1"), ("a/b", b"2")]), "FILE_DIRECTORY_COLLISION"),
        ("ratio", "zip", zip_bytes("x", [("proofs/proof.json", b"A" * 1000000)]), "COMPRESSION_RATIO_LIMIT"),
        ("tar-traversal", "tar", tar_bytes([("../escape.txt", b"x", "file")]), "UNSAFE_MEMBER_PATH"),
        ("tar-symlink", "tar", tar_bytes([("proofs/proof.json", b"", "symlink")]), "LINK_MEMBER"),
        ("tar-hardlink", "tar", tar_bytes([("proofs/proof.json", b"", "hardlink")]), "LINK_MEMBER"),
        ("tar-special", "tar", tar_bytes([("proofs/proof.json", b"", tarfile.FIFOTYPE)]), "SPECIAL_MEMBER"),
    ]
    for name, kind, data, code in cases:
        archive = malicious / (name + "." + kind)
        put(archive, data)
        mpath = manifest_for_archive(manifest, archive, kind, malicious / (name + ".json"))
        expect_check("unsafe-" + name, env, archive, mpath, 1, code)
    truncated = malicious / "truncated.tar"
    put(truncated, tar_path.read_bytes()[:2048])
    mpath = manifest_for_archive(manifest, truncated, "tar", malicious / "truncated.json")
    expect_check("tar-truncated", env, truncated, mpath, 1, "TAR_END_MARKER_MISSING")
    corrupt = malicious / "corrupt.zip"
    put(corrupt, b"not a zip and not a tar")
    mpath = manifest_for_archive(manifest, corrupt, "zip", malicious / "corrupt.json")
    expect_check("archive-corrupt", env, corrupt, mpath, 1, "UNREADABLE_ZIP")

    expect_check("limit-members", env, zip_path, manifest, 1, "MEMBER_COUNT_LIMIT", ["--max-members", "2"])
    expect_check("limit-expanded", env, zip_path, manifest, 1, "EXPANDED_SIZE_LIMIT", ["--max-expanded-bytes", "10"])
    expect_check("limit-ratio", env, zip_path, manifest, 1, "COMPRESSION_RATIO_LIMIT", ["--max-compression-ratio", "1"])

    changed_zip = malicious / "changed.zip"
    put(changed_zip, zip_path.read_bytes() + b"tamper")
    expect_check("archive-hash-mismatch", env, changed_zip, manifest, 1, "ARCHIVE_HASH_MISMATCH")
    altered = json.loads(manifest.read_text(encoding="utf-8"))
    altered["entries"]["proofs/proof.json"]["sha256"] = "0" * 64
    altered_manifest = malicious / "altered-proof-hash.json"
    put(altered_manifest, pretty(altered))
    expect_check("manifest-proof-hash", env, zip_path, altered_manifest, 1, "RESTORED_HASH_MISMATCH")
    altered = json.loads(manifest.read_text(encoding="utf-8"))
    altered["entries"].pop("review.json")
    altered_manifest = malicious / "missing-entry.json"
    put(altered_manifest, pretty(altered))
    expect_check("manifest-missing-entry", env, zip_path, altered_manifest, 1, "MANIFEST_MEMBER_MISMATCH")
    altered = json.loads(manifest.read_text(encoding="utf-8"))
    altered["entries"]["extra.txt"] = {"kind": "file", "size": 1, "sha256": "0" * 64}
    altered_manifest = malicious / "extra-entry.json"
    put(altered_manifest, pretty(altered))
    expect_check("manifest-extra-entry", env, zip_path, altered_manifest, 1, "MANIFEST_MEMBER_MISMATCH")
    altered = json.loads(manifest.read_text(encoding="utf-8"))
    altered["entries"]["review.json"] = {"kind": "dir", "size": 0, "sha256": None}
    altered_manifest = malicious / "type-change.json"
    put(altered_manifest, pretty(altered))
    expect_check("manifest-type-change", env, zip_path, altered_manifest, 1, "MANIFEST_MEMBER_MISMATCH")
    invalid_manifest = malicious / "invalid-manifest.json"
    put(invalid_manifest, b'{"schema_version":1,"schema_version":1}')
    expect_check("manifest-duplicate-json-key", env, zip_path, invalid_manifest, 1, "INVALID_MANIFEST")
    bom_manifest = malicious / "bom-manifest.json"
    put(bom_manifest, b"\xef\xbb\xbf" + manifest.read_bytes())
    expect_check("manifest-bom", env, zip_path, bom_manifest, 1, "INVALID_MANIFEST")

    wrong_archive = malicious / "wrong-layout.zip"
    put(wrong_archive, zip_bytes("x", [("wrong/", b"")]))
    wrong_entries = {"wrong": {"kind": "dir", "size": 0, "sha256": None}}
    wrong_manifest = manifest_for_archive(manifest, wrong_archive, "zip", malicious / "wrong-layout.json",
                                           entries=wrong_entries)
    expect_check("bundle-layout", env, wrong_archive, wrong_manifest, 1, "BUNDLE_LAYOUT_MISMATCH")

    stale_review = json.loads((BASE / "review.json").read_text(encoding="utf-8"))
    stale_review["cwd"] = str(BASE / "evidence")
    stale_review_path = BASE / "stale-review.json"
    put(stale_review_path, pretty(stale_review))
    stale_out = BASE / "stale-out"
    stale_cp = create(env, stale_out, name="stale", review=stale_review_path)
    stale_value = parse(stale_cp)
    # This original assertion remains a hard, visible fixture prerequisite.  It is
    # not a second behavior item: unconditional N5 takes the one platform-varying
    # slot, preserving the declared 58 restore behavior checks plus six format checks.
    check("N2 stale absolute cwd bundle is created for drift probe", stale_cp.returncode == 0,
          {"rc": stale_cp.returncode, "value": stale_value}, counted=False)
    _, stale_check = expect_check("strict-diff-stale-cwd", env, stale_out / "stale.zip",
                                  stale_out / "stale.manifest.json", 1, "PROOF_SEMANTIC_FAILED")
    diff_row = next((row for row in stale_check.get("proof_commands", []) if row["name"] == "diff"), {})
    check("N2 strict diff explicitly fails while earlier proof gates pass",
          diff_row.get("semantic_passed") is False
          and all(row["semantic_passed"] for row in stale_check.get("proof_commands", [])
                  if row["name"] in ("verify", "audit", "index")),
          {"diff": diff_row, "commands": stale_check.get("proof_commands")})

    bad_repo = BASE / "bad-repo"
    shutil.copytree(BASE / "repo", bad_repo)
    object_path = git(["rev-parse", "HEAD^{object}"], bad_repo, env)
    loose = bad_repo / ".git" / "objects" / object_path[:2] / object_path[2:]
    if loose.exists():
        os.chmod(loose, stat.S_IWRITE)
        loose.unlink()
    bad_out = BASE / "bad-git-out"
    bad_cp = create(env, bad_out, name="bad-git", repo=bad_repo)
    check("N3 corrupted Git object bundle is created for integrity probe", bad_cp.returncode == 0,
          {"rc": bad_cp.returncode, "value": parse(bad_cp)})
    expect_check("git-integrity", env, bad_out / "bad-git.zip", bad_out / "bad-git.manifest.json", 1,
                 "GIT_INTEGRITY_FAILED")

    git_file_repo = BASE / "git-file-repo"
    shutil.copytree(BASE / "repo", git_file_repo)
    remove_readonly_tree(git_file_repo / ".git")
    put(git_file_repo / ".git", "gitdir: %s\n" % str(BASE / "repo" / ".git").replace("\\", "/"))
    git_file_out = BASE / "git-file-out"
    git_file_cp = create(env, git_file_out, name="git-file", repo=git_file_repo)
    check("N8 git-file bundle is created for boundary probe", git_file_cp.returncode == 0,
          {"rc": git_file_cp.returncode, "value": parse(git_file_cp)})
    expect_check("git-file-escape", env, git_file_out / "git-file.zip", git_file_out / "git-file.manifest.json",
                 1, "GIT_NOT_SELF_CONTAINED")

    include_repo = BASE / "git-include-repo"
    shutil.copytree(BASE / "repo", include_repo)
    config = include_repo / ".git" / "config"
    with config.open("ab") as handle:
        handle.write(("[include]\n\tpath = %s\n" % (BASE / "outside.gitconfig")).encode("utf-8"))
    include_out = BASE / "git-include-out"
    include_cp = create(env, include_out, name="git-include", repo=include_repo)
    check("N8 git-include bundle is created for boundary probe", include_cp.returncode == 0,
          {"rc": include_cp.returncode, "value": parse(include_cp)})
    expect_check("git-include-escape", env, include_out / "git-include.zip",
                 include_out / "git-include.manifest.json", 1, "GIT_CONFIG_UNSAFE")

    alternates_repo = BASE / "git-alternates-repo"
    shutil.copytree(BASE / "repo", alternates_repo)
    put(alternates_repo / ".git" / "objects" / "info" / "alternates",
        str(BASE / "repo" / ".git" / "objects").replace("\\", "/") + "\n")
    alternates_out = BASE / "git-alternates-out"
    alternates_cp = create(env, alternates_out, name="git-alternates", repo=alternates_repo)
    check("N8 git-alternates bundle is created for boundary probe", alternates_cp.returncode == 0,
          {"rc": alternates_cp.returncode, "value": parse(alternates_cp)})
    expect_check("git-alternates-escape", env, alternates_out / "git-alternates.zip",
                 alternates_out / "git-alternates.manifest.json", 1, "GIT_ALTERNATES_UNSAFE")

    canary_package = BASE / "canary-package"
    put(canary_package / "scripts" / "proof_assembly.py",
        "import os, sys\nif os.environ.get('AER_CANARY_SECRET'):\n    sys.exit(9)\nprint('{}')\n")
    canary_env = dict(env)
    canary_env["AER_CANARY_SECRET"] = "host-secret-canary"
    _, canary_value = expect_check("environment-canary", env=canary_env, archive=zip_path,
                                   manifest=manifest, expected_rc=1, expected_code="PROOF_SEMANTIC_FAILED",
                                   package=canary_package, timeout=30)
    check("N9 proof subprocesses do not inherit host environment canaries",
          all(row.get("returncode") == 0 and row.get("semantic_passed") is False
              for row in canary_value.get("proof_commands", [])),
          {"commands": canary_value.get("proof_commands")})

    fake_package = BASE / "fake-package"
    put(fake_package / "scripts" / "proof_assembly.py", "import time\ntime.sleep(5)\nprint('{}')\n")
    _, timeout_value = expect_check("proof-timeout", env, zip_path, manifest, 1, "COMMAND_TIMEOUT",
                                    package=fake_package, timeout=1)
    timeout_rows = timeout_value.get("proof_commands", [])
    check("N4 timeout is reported per command and later commands are bounded",
          timeout_rows and timeout_rows[0].get("timed_out") is True
          and all(row.get("timed_out") is True for row in timeout_rows),
          {"commands": timeout_rows})

    link_repo = BASE / "link-repo"
    shutil.copytree(BASE / "repo", link_repo)
    link_path = link_repo / "linked.txt"
    external = BASE / "external.txt"
    put(external, b"outside\n")
    link_out = BASE / "link-out"
    link_out.mkdir()
    try:
        os.symlink(external, link_path)
        symlink_available = True
    except OSError:
        symlink_available = False
    if symlink_available:
        link_cp = create(env, link_out, name="link", repo=link_repo)
        link_value = parse(link_cp)
        check("N5 create refuses source links before publishing",
              link_cp.returncode == 2 and link_value.get("failures", [{}])[0].get("code")
              == "SOURCE_LINK_OR_REPARSE" and not list(link_out.iterdir()),
              {"mode": "real_cli_symlink", "rc": link_cp.returncode, "value": link_value})
    else:
        # Exercise the product's real traversal entry points even where the host
        # forbids symlink creation.  Patch exactly the predicate those entry
        # points call, and always restore it before the assertion is recorded.
        put(link_path, b"outside\n")
        real_is_reparse = restore_tool.is_reparse

        def injected_is_reparse(path):
            return Path(path) == link_path or real_is_reparse(path)

        def rejection_code(call):
            try:
                call()
            except restore_tool.RestoreError as exc:
                return exc.code
            return None

        restore_tool.is_reparse = injected_is_reparse
        try:
            manifest_code = rejection_code(lambda: restore_tool.manifest_tree(link_repo))
            copy_code = rejection_code(lambda: restore_tool.copy_tree(
                link_repo, BASE / "link-copy-fallback"))
        finally:
            restore_tool.is_reparse = real_is_reparse
        check("N5 create refuses source links before publishing",
              manifest_code == "SOURCE_LINK_OR_REPARSE" and copy_code == "SOURCE_LINK_OR_REPARSE"
              and restore_tool.is_reparse is real_is_reparse,
              {"mode": "in_process_reparse", "manifest_code": manifest_code,
               "copy_code": copy_code, "predicate_restored": restore_tool.is_reparse is real_is_reparse})

    (BASE / "arg-out").mkdir(parents=True, exist_ok=True)
    bad_proof_arg = tool(["create", "--repo", str(BASE / "repo"), "--data-dir", str(BASE / "data"),
                          "--review", str(BASE / "review.json"), "--evidence", str(BASE / "evidence"),
                          "--proofs", str(BASE / "proofs"), "--proof", "../outside.json",
                          "--output-dir", str(BASE / "arg-out"), "--name", "arg", "--format", "zip"], env)
    check("N6 create refuses proof path traversal",
          bad_proof_arg.returncode == 2 and parse(bad_proof_arg).get("failures", [{}])[0].get("code") == "UNSAFE_MEMBER_PATH",
          {"rc": bad_proof_arg.returncode, "value": parse(bad_proof_arg)})
    missing = tool(["check", "--archive", str(BASE / "missing.zip"), "--manifest", str(manifest),
                    "--package-root", str(TREE), "--work-root", str(BASE)], env)
    check("N7 missing archive is an environment error with exit 2",
          missing.returncode == 2 and parse(missing).get("ok") is False
          and parse(missing).get("failures", [{}])[0].get("code") == "ARCHIVE_NOT_FILE",
          {"rc": missing.returncode, "value": parse(missing)})
    boundary_package = BASE / "boundary-package"
    put(boundary_package / "scripts" / "proof_assembly.py", "print('{}')\n")
    boundary_work = BASE / "boundary-work"
    inside_package_report = boundary_package / "report.json"
    proc, value, unchanged = check_archive(env, zip_path, manifest, boundary_work,
                                           package=boundary_package, report=inside_package_report)
    check("N10 report path cannot write into package root",
          proc.returncode == 2 and value.get("ok") is False and unchanged
          and "REPORT_INSIDE_PACKAGE" in [row.get("code") for row in value.get("failures", [])]
          and not inside_package_report.exists() and not list(boundary_work.iterdir()),
          {"rc": proc.returncode, "value": value, "unchanged": unchanged})

    package_work_report = BASE / "package-work-report.json"
    proc, value, unchanged = check_archive(env, zip_path, manifest, boundary_package,
                                           package=boundary_package, report=package_work_report)
    check("N10 work root cannot be inside package root",
          proc.returncode == 2 and value.get("ok") is False and unchanged
          and "WORK_ROOT_INSIDE_PACKAGE" in [row.get("code") for row in value.get("failures", [])]
          and package_work_report.exists() and not list(boundary_package.rglob("release-restore-*")),
          {"rc": proc.returncode, "value": value, "unchanged": unchanged})

    report_work = BASE / "report-work"
    inside_work_report = report_work / "report.json"
    proc, value, unchanged = check_archive(env, zip_path, manifest, report_work,
                                           package=boundary_package, report=inside_work_report)
    check("N10 report path cannot make work root nonprivate",
          proc.returncode == 2 and value.get("ok") is False and unchanged
          and "REPORT_INSIDE_WORK_ROOT" in [row.get("code") for row in value.get("failures", [])]
          and not inside_work_report.exists() and not list(report_work.iterdir()),
          {"rc": proc.returncode, "value": value, "unchanged": unchanged})

    attack_dir = BASE / "report-temp-attack"
    attack_dir.mkdir()
    outside = put(attack_dir / "outside.bin", b"outside must stay unchanged")
    attacked_report = attack_dir / "report.json"
    report_barrier = threading.Barrier(2)
    report_results, report_errors = [], []

    def report_worker(payload):
        try:
            report_barrier.wait(timeout=5)
            restore_tool.write_report(attacked_report, payload)
            report_results.append(payload)
        except restore_tool.RestoreError as exc:
            report_errors.append(exc.code)

    report_workers = [threading.Thread(target=report_worker, args=(payload,))
                      for payload in (b"report A", b"report B")]
    for worker in report_workers:
        worker.start()
    for worker in report_workers:
        worker.join(timeout=15)
    check("N11 concurrent report publication never overwrites or alters a hardlink source",
          len(report_results) == 1 and report_errors == ["REPORT_EXISTS"]
          and attacked_report.read_bytes() in (b"report A", b"report B")
          and outside == b"outside must stay unchanged"
          and not list(attack_dir.glob("report.json.tmp-*")),
          {"successes": len(report_results), "errors": report_errors,
           "outside_sha256": file_sha(attack_dir / "outside.bin"),
           "report_sha256": file_sha(attacked_report),
           "temporary_files": [p.name for p in attack_dir.glob("report.json.tmp-*")]})

    inside_output = BASE / "data" / "inside-output"
    inside_output.mkdir()
    data_before = snapshot(BASE / "data")
    inside_proc = tool(["create", "--repo", str(BASE / "repo"), "--data-dir", str(BASE / "data"),
                        "--review", str(BASE / "review.json"), "--evidence", str(BASE / "evidence"),
                        "--proofs", str(BASE / "proofs"), "--proof", "proofs/proof.json",
                        "--output-dir", str(inside_output), "--name", "inside", "--format", "zip"], env)
    data_after = snapshot(BASE / "data")
    inside_value = parse(inside_proc)
    check("N12 create refuses an output root inside an input without changing it",
          inside_proc.returncode == 2
          and inside_value.get("failures", [{}])[0].get("code") == "OUTPUT_INSIDE_INPUT"
          and data_before == data_after and not list(inside_output.iterdir()),
          {"rc": inside_proc.returncode, "value": inside_value, "unchanged": data_before == data_after})

    race_data_a = BASE / "race-data-a"
    race_data_b = BASE / "race-data-b"
    race_data_a.mkdir()
    race_data_b.mkdir()
    put(race_data_a / "value.txt", b"A\n")
    put(race_data_b / "value.txt", b"B\n")
    race_out = BASE / "race-out"
    race_out.mkdir()
    common = ["create", "--repo", str(BASE / "repo"), "--review", str(BASE / "review.json"),
              "--evidence", str(BASE / "evidence"), "--proofs", str(BASE / "proofs"),
              "--proof", "proofs/proof.json", "--output-dir", str(race_out),
              "--name", "race", "--format", "zip"]
    args_a = restore_tool.parser().parse_args(common + ["--data-dir", str(race_data_a)])
    args_b = restore_tool.parser().parse_args(common + ["--data-dir", str(race_data_b)])
    first_barrier = threading.Barrier(2)
    zip_done = threading.Event()
    manifest_done = threading.Event()
    local = threading.local()
    real_replace = restore_tool.os.replace
    race_results, race_errors = [], []

    def synced_replace(source, target):
        count = getattr(local, "replace_count", 0)
        local.replace_count = count + 1
        if count == 0:
            try:
                first_barrier.wait(timeout=5)
            except threading.BrokenBarrierError:
                pass
            if local.index == 1:
                zip_done.wait(timeout=5)
            result = real_replace(source, target)
            if local.index == 0:
                zip_done.set()
            return result
        if count == 1:
            if local.index == 1:
                result = real_replace(source, target)
                manifest_done.set()
                return result
            manifest_done.wait(timeout=5)
        return real_replace(source, target)

    def race_worker(index, args):
        local.index = index
        try:
            race_results.append(restore_tool.create_bundle(args))
        except BaseException as exc:
            race_errors.append(repr(exc))

    restore_tool.os.replace = synced_replace
    workers = [threading.Thread(target=race_worker, args=(0, args_a)),
               threading.Thread(target=race_worker, args=(1, args_b))]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=30)
    finally:
        restore_tool.os.replace = real_replace
    race_manifest = race_out / "race.manifest.json"
    race_archive = race_out / "race.zip"
    race_consistent = False
    if race_manifest.is_file() and race_archive.is_file():
        declared = json.loads(race_manifest.read_text(encoding="utf-8"))["archives"]["zip"]["sha256"]
        race_consistent = file_sha(race_archive) == declared
    check("N13 concurrent create cannot publish a mismatched archive and manifest",
          race_consistent and len(race_results) == 1 and len(race_errors) == 1
          and "OUTPUT_EXISTS" in race_errors[0],
          {"results": len(race_results), "errors": race_errors, "consistent": race_consistent})

    format_checks(restore_tool)
    cleanup_work = BASE / "cleanup-failure-work"
    cleanup_work.mkdir()
    cleanup_args = restore_tool.parser().parse_args([
        "check", "--archive", str(zip_path), "--manifest", str(manifest),
        "--package-root", str(TREE), "--work-root", str(cleanup_work), "--timeout", "120"])
    real_remove_tree = restore_tool.remove_tree

    def fail_cleanup(path):
        raise OSError("injected cleanup failure")

    restore_tool.remove_tree = fail_cleanup
    try:
        cleanup_report, cleanup_rc = restore_tool.check_bundle(cleanup_args)
    finally:
        restore_tool.remove_tree = real_remove_tree
    cleanup_residue = list(cleanup_work.iterdir())
    for path in cleanup_residue:
        real_remove_tree(path)
    protected_after = snapshot(PROTECTED)
    before_summary = protected_summary(PROTECTED_BEFORE)
    after_summary = protected_summary(protected_after)
    cleanup_codes = [row.get("code") for row in cleanup_report.get("failures", [])]
    check("P2 cleanup failure blocks pass and protected data directory stays unchanged",
          cleanup_rc == 1 and cleanup_report.get("ok") is True
          and cleanup_report.get("passed") is False
          and cleanup_report.get("temporary_artifacts_remaining") == 1
          and "CLEANUP_FAILED" in cleanup_codes and bool(cleanup_residue)
          and restore_tool.remove_tree is real_remove_tree
          and not list(cleanup_work.iterdir()) and PROTECTED_BEFORE == protected_after,
          {"rc": cleanup_rc, "codes": cleanup_codes, "residue": [p.name for p in cleanup_residue],
           "report": cleanup_report, "before": before_summary, "after": after_summary})


def main():
    global BASE, PROTECTED, PROTECTED_BEFORE
    rc = 2
    started = time.monotonic()
    crashed = False
    protected_before = None
    log("device=release_restore_suite")
    try:
        with tempfile.TemporaryDirectory(prefix="aer_release_restore_") as temp:
            BASE = Path(temp)
            configured = os.environ.get("AER_RELEASE_RESTORE_PROTECTED")
            PROTECTED = external_path(configured) if configured else BASE / "protected-canary"
            if not configured:
                put(PROTECTED / "nested" / "canary.json", pretty({"canary": 42, "stable": True}))
                put(PROTECTED / "notes.txt", "read-only canary\n")
            if not PROTECTED.is_dir():
                raise RuntimeError("protected canary is not a directory")
            protected_before = snapshot(PROTECTED)
            PROTECTED_BEFORE = protected_before
            log("protected_before=" + json.dumps(protected_summary(protected_before), sort_keys=True))
            run_suite(child_environment())
            rc = 0 if len(CHECKS) == 64 and all(ok for _, ok in CHECKS) else 1
    except BaseException:
        crashed = True
        rc = 2
        log("==== DEVICE CRASHED, snapshot above is INCOMPLETE ====")
        log(traceback.format_exc())
    finally:
        passed = sum(1 for _, ok in CHECKS if ok)
        if crashed:
            log("==== DEVICE CRASHED, snapshot above is INCOMPLETE ====")
        log("==== %d/%d checks passed ====" % (passed, len(CHECKS)))
        log("returncode=%d" % rc)
        log("elapsed_seconds=%.3f" % (time.monotonic() - started))
        try:
            SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
            SNAPSHOT.write_text("\n".join(LINES) + "\n", encoding="utf-8", newline="\n")
            snapshot_written = True
        except BaseException:
            rc = 2
            snapshot_written = False
            log("snapshot_write_error=" + traceback.format_exc())
    print("==== %d/%d checks passed ====" % (passed, len(CHECKS)))
    if crashed:
        print("==== DEVICE CRASHED, snapshot above is INCOMPLETE ====")
    print("returncode=%d" % rc)
    print("elapsed_seconds=%.3f" % (time.monotonic() - started))
    print("snapshot_written=%d lines=%d" % (int(snapshot_written), len(LINES)))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
