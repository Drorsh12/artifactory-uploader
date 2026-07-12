"""Unit tests for validation/promotion functions."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import functions


def _artifact() -> dict[str, str]:
    return {
        "id": "dev-upload-local/pkg/pkg-1.0.0.tgz",
        "repo": "dev-upload-local",
        "path": "pkg",
        "name": "pkg-1.0.0.tgz",
        "artifact_path": "pkg/pkg-1.0.0.tgz",
        "download_url": "https://artifactory.example.com/artifactory/dev-upload-local/pkg/pkg-1.0.0.tgz",
    }


def _download_url() -> str:
    return _artifact()["download_url"]


@patch("functions.cleanup_temp_dir")
@patch("functions.mark_as_processed")
@patch("functions.upload_artifact", return_value=True)
@patch("functions.run_npm_install", return_value=(True, "ok"))
@patch("functions.is_linux_compatible", return_value=True)
@patch("functions.extract_package_json", return_value={"name": "pkg", "version": "1.0.0"})
@patch("functions.download_artifact", return_value="/tmp/pkg-1.0.0.tgz")
@patch("functions.tempfile.mkdtemp", return_value="/tmp/work")
def test_linux_package_uses_install_path(
    _mkdtemp,
    _download,
    _extract,
    _is_linux,
    run_npm_install,
    upload_artifact,
    mark_as_processed,
    _cleanup,
) -> None:
    assert functions.process_artifact(_artifact(), "dev-prod-local") is True
    run_npm_install.assert_called_once_with(_download_url(), "/tmp/work")
    upload_artifact.assert_called_once()
    mark_as_processed.assert_called_once()


@patch("functions.cleanup_temp_dir")
@patch("functions.mark_as_processed")
@patch("functions.upload_artifact", return_value=True)
@patch("functions.run_npm_pack", return_value=(True, "ok"))
@patch("functions.run_npm_install")
@patch("functions.is_linux_compatible", return_value=False)
@patch("functions.extract_package_json", return_value={"name": "pkg", "version": "1.0.0", "os": ["win32"]})
@patch("functions.download_artifact", return_value="/tmp/pkg-1.0.0.tgz")
@patch("functions.tempfile.mkdtemp", return_value="/tmp/work")
def test_win32_package_uses_pack_path(
    _mkdtemp,
    _download,
    _extract,
    _is_linux,
    run_npm_install,
    run_npm_pack,
    upload_artifact,
    mark_as_processed,
    _cleanup,
) -> None:
    assert functions.process_artifact(_artifact(), "dev-prod-local") is True
    run_npm_pack.assert_called_once_with(_download_url(), "/tmp/work")
    run_npm_install.assert_not_called()
    upload_artifact.assert_called_once()
    mark_as_processed.assert_called_once()


@patch("functions.cleanup_temp_dir")
@patch("functions.mark_as_processed")
@patch("functions.upload_artifact")
@patch("functions.run_npm_install", return_value=(False, "install failed"))
@patch("functions.is_linux_compatible", return_value=True)
@patch("functions.extract_package_json", return_value={"name": "pkg", "version": "1.0.0"})
@patch("functions.download_artifact", return_value="/tmp/pkg-1.0.0.tgz")
@patch("functions.tempfile.mkdtemp", return_value="/tmp/work")
def test_failed_install_not_promoted(
    _mkdtemp,
    _download,
    _extract,
    _is_linux,
    _run_install,
    upload_artifact,
    mark_as_processed,
    _cleanup,
) -> None:
    assert functions.process_artifact(_artifact(), "dev-prod-local") is False
    upload_artifact.assert_not_called()
    mark_as_processed.assert_not_called()


@patch("functions.cleanup_temp_dir")
@patch("functions.mark_as_processed")
@patch("functions.upload_artifact")
@patch("functions.run_npm_pack", return_value=(False, "pack failed"))
@patch("functions.is_linux_compatible", return_value=False)
@patch("functions.extract_package_json", return_value={"name": "pkg", "version": "1.0.0", "os": ["win32"]})
@patch("functions.download_artifact", return_value="/tmp/pkg-1.0.0.tgz")
@patch("functions.tempfile.mkdtemp", return_value="/tmp/work")
def test_failed_pack_not_promoted(
    _mkdtemp,
    _download,
    _extract,
    _is_linux,
    _run_pack,
    upload_artifact,
    mark_as_processed,
    _cleanup,
) -> None:
    assert functions.process_artifact(_artifact(), "dev-prod-local") is False
    upload_artifact.assert_not_called()
    mark_as_processed.assert_not_called()


@patch("functions.requests.post")
@patch("functions.get_settings")
def test_get_new_artifacts_skips_processed(get_settings, post) -> None:
    get_settings.return_value = SimpleNamespace(
        artifactory_base_url="https://artifactory.example.com/artifactory",
        promotion_property_key="promoted",
        promotion_property_value="true",
        aql_batch_limit=100,
        request_timeout_seconds=30,
        verify_tls=True,
        artifactory_token="token",
    )
    response = SimpleNamespace()
    response.raise_for_status = lambda: None
    response.json = lambda: {
        "results": [
            {"repo": "dev-upload-local", "path": "pkg", "name": "a.tgz"},
            {"repo": "dev-upload-local", "path": "pkg", "name": "b.tgz"},
        ]
    }
    post.return_value = response

    artifacts = functions.get_new_artifacts("dev-upload-local", {"dev-upload-local/pkg/a.tgz"})
    assert len(artifacts) == 1
    assert artifacts[0]["id"] == "dev-upload-local/pkg/b.tgz"
