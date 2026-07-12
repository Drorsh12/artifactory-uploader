"""Reusable functions for polling, validating, and promoting npm artifacts."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from config import get_settings

LOGGER = logging.getLogger(__name__)


# Build shared HTTP headers so every Artifactory call uses the same auth logic.
def _headers(content_type: str | None = None) -> dict[str, str]:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.artifactory_token}"}
    if content_type:
        headers["Content-Type"] = content_type
    return headers


# Normalize Artifactory path fields; root artifacts come as "." and need special handling.
def _item_path(path: str, name: str) -> str:
    return name if path == "." else f"{path}/{name}"


# Create one canonical artifact ID used for dedupe and processed-marking.
def _artifact_id(repo: str, path: str, name: str) -> str:
    return f"{repo}/{_item_path(path, name)}"


# Fetch candidate artifacts from source repo and filter out already processed IDs.
def get_new_artifacts(repo: str, processed_ids: set[str]) -> list[dict[str, Any]]:
    """Return source .tgz artifacts not already marked as promoted."""
    settings = get_settings()
    query = (
        f'items.find({{"repo":"{repo}","name":{{"$match":"*.tgz"}},'
        f'"@{settings.promotion_property_key}":{{"$ne":"{settings.promotion_property_value}"}}}})'
        f'.include("repo","path","name").limit({settings.aql_batch_limit})'
    )
    response = requests.post(
        f"{settings.artifactory_base_url}/api/search/aql",
        headers=_headers("text/plain"),
        data=query,
        timeout=settings.request_timeout_seconds,
        verify=settings.verify_tls,
    )
    response.raise_for_status()

    artifacts: list[dict[str, Any]] = []
    for item in response.json().get("results", []):
        repo_name = str(item["repo"])
        path = str(item["path"])
        name = str(item["name"])
        artifact_id = _artifact_id(repo_name, path, name)
        if artifact_id in processed_ids:
            continue
        artifact_path = _item_path(path, name)
        artifacts.append(
            {
                "id": artifact_id,
                "repo": repo_name,
                "path": path,
                "name": name,
                "artifact_path": artifact_path,
                "download_url": f"{settings.artifactory_base_url}/{quote(repo_name, safe='')}/{quote(artifact_path, safe='/')}",
            }
        )
    return artifacts


# Download the artifact locally because upload/promotion works with a local file.
def download_artifact(artifact_info: dict[str, Any], dest_dir: str) -> str:
    """Download one artifact into destination directory."""
    settings = get_settings()
    local_path = Path(dest_dir) / str(artifact_info["name"])
    response = requests.get(
        str(artifact_info["download_url"]),
        headers=_headers(),
        timeout=settings.request_timeout_seconds,
        verify=settings.verify_tls,
        stream=True,
    )
    response.raise_for_status()
    with local_path.open("wb") as output_file:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                output_file.write(chunk)
    return str(local_path)


# Read package metadata without installing, so we can choose install vs pack path.
def extract_package_json(tgz_path: str) -> dict[str, Any]:
    """Read package/package.json directly from a .tgz file."""
    with tarfile.open(tgz_path, "r:gz") as archive:
        member = next((m for m in archive.getmembers() if m.name.endswith("package/package.json")), None)
        if member is None:
            raise FileNotFoundError("package/package.json not found in package archive.")
        package_json_stream = archive.extractfile(member)
        if package_json_stream is None:
            raise FileNotFoundError("Could not extract package/package.json.")
        return json.load(package_json_stream)


# Primary OS gate: tells us if normal Linux install validation is allowed.
def is_linux_compatible(package_json: dict[str, Any]) -> bool:
    """Return True when package can be validated on Linux."""
    os_field = package_json.get("os")
    if os_field is None:
        return True
    if isinstance(os_field, str):
        os_field = [os_field]
    normalized = {str(value).strip().lower() for value in os_field}
    return "linux" in normalized


# Secondary heuristic for non-linux packages whose names clearly indicate Windows.
def _has_windows_name_hint(package_name: str) -> bool:
    """Return True when package name strongly suggests Windows-only usage."""
    lowered = package_name.lower()
    windows_hints = (
        "windows",
        "win32",
        "win64",
        "mswin",
        "msvc",
        "powershell",
    )
    return any(hint in lowered for hint in windows_hints)


# Secondary heuristic for names that still look Linux-oriented.
def _has_linux_name_hint(package_name: str) -> bool:
    """Return True when package name strongly suggests Linux usage."""
    lowered = package_name.lower()
    linux_hints = (
        "linux",
        "gnu",
        "ubuntu",
        "debian",
        "rhel",
        "centos",
        "alpine",
    )
    return any(hint in lowered for hint in linux_hints)


# Final branch decision used by script to choose install path or pack path.
def should_use_pack_validation(package_json: dict[str, Any], package_name: str) -> bool:
    """Decide whether this package should use npm pack instead of npm install."""
    if is_linux_compatible(package_json):
        return False

    # If package name looks Windows-specific, use pack path.
    if _has_windows_name_hint(package_name):
        return True

    # If name explicitly looks Linux-specific, prefer install path.
    if _has_linux_name_hint(package_name):
        return False

    # Default: os says not Linux, so keep pack path.
    return True


# Run strict validation path directly from package URL on Linux-compatible packages.
def run_npm_install(download_url: str, working_dir: str) -> tuple[bool, str]:
    """Run npm install directly from artifact download URL."""
    result = subprocess.run(
        ["npm", "install", download_url, "--no-audit", "--no-fund"],
        cwd=working_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    output = f"{result.stdout}\n{result.stderr}".strip()
    return result.returncode == 0, output


# Run lightweight validation path directly from package URL for non-linux packages.
def run_npm_pack(download_url: str, working_dir: str) -> tuple[bool, str]:
    """Run npm pack directly from artifact download URL."""
    result = subprocess.run(
        ["npm", "pack", download_url],
        cwd=working_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    output = f"{result.stdout}\n{result.stderr}".strip()
    return result.returncode == 0, output


# Small helper to keep calling code readable and explicit.
def is_validation_completed(result: tuple[bool, str]) -> bool:
    """Helper for readability in control flow."""
    return bool(result[0])


# Push validated artifact from local file into target Artifactory repository.
def upload_artifact(local_path: str, target_repo: str, target_path: str) -> bool:
    """Upload validated artifact to target repository."""
    settings = get_settings()
    target_url = f"{settings.artifactory_base_url}/{quote(target_repo, safe='')}/{quote(target_path, safe='/')}"
    with open(local_path, "rb") as artifact_file:
        response = requests.put(
            target_url,
            headers=_headers(),
            data=artifact_file,
            timeout=settings.request_timeout_seconds,
            verify=settings.verify_tls,
        )
    return response.status_code < 400


# Persist idempotency state in Artifactory itself (source artifact property).
def mark_as_processed(artifact_id: str) -> None:
    """Mark artifact in source repo with promoted=true property."""
    settings = get_settings()
    repo, path = artifact_id.split("/", 1)
    url = (
        f"{settings.artifactory_base_url}/api/storage/{quote(repo, safe='')}/"
        f"{quote(path, safe='/')}?properties="
        f"{quote(settings.promotion_property_key, safe='')}={quote(settings.promotion_property_value, safe='')}"
    )
    response = requests.put(
        url,
        headers=_headers(),
        timeout=settings.request_timeout_seconds,
        verify=settings.verify_tls,
    )
    response.raise_for_status()


# Keep per-run in-memory dedupe; long-term state is handled by artifact property.
def load_processed_artifacts() -> set[str]:
    """In-memory dedupe for one run. Persistent state is Artifactory property."""
    return set()


# Always remove temp workspace to avoid leaking disk usage between runs.
def cleanup_temp_dir(path: str) -> None:
    """Best-effort cleanup of temporary directory."""
    shutil.rmtree(path, ignore_errors=True)


# End-to-end per-artifact worker used by the orchestrator script.
def process_artifact(artifact_info: dict[str, Any], target_repo: str) -> bool:
    """Process one artifact: download, validate, upload, mark processed."""
    work_dir = tempfile.mkdtemp(prefix="artifactory-uploader-")
    artifact_id = str(artifact_info["id"])
    try:
        tgz_path = download_artifact(artifact_info, work_dir)
        package_json = extract_package_json(tgz_path)

        download_url = str(artifact_info["download_url"])
        if is_linux_compatible(package_json):
            validation_result = run_npm_install(download_url, work_dir)
            validation_method = "npm install"
        else:
            validation_result = run_npm_pack(download_url, work_dir)
            validation_method = "npm pack"

        if not is_validation_completed(validation_result):
            LOGGER.error(
                "Validation failed artifact=%s package=%s version=%s method=%s output=%s",
                artifact_id,
                package_json.get("name", "unknown"),
                package_json.get("version", "unknown"),
                validation_method,
                validation_result[1],
            )
            return False

        if not upload_artifact(tgz_path, target_repo, str(artifact_info["artifact_path"])):
            LOGGER.error("Upload failed artifact=%s", artifact_id)
            return False

        mark_as_processed(artifact_id)
        LOGGER.info("Promoted artifact=%s method=%s", artifact_id, validation_method)
        return True
    except (requests.RequestException, tarfile.TarError, OSError, KeyError, ValueError) as exc:
        LOGGER.error("Processing failed artifact=%s error=%s", artifact_id, exc)
        return False
    finally:
        cleanup_temp_dir(work_dir)
