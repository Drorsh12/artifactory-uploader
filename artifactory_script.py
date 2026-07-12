"""Entrypoint for one pass of validation and promotion flow."""

from __future__ import annotations

import logging
import sys
import tempfile

import requests

from config import get_settings
from functions import (
    cleanup_temp_dir,
    download_artifact,
    extract_package_json,
    get_new_artifacts,
    is_validation_completed,
    load_processed_artifacts,
    mark_as_processed,
    run_npm_install,
    run_npm_pack,
    should_use_pack_validation,
    upload_artifact,
)


def run_once() -> int:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger(__name__)

    processed_ids = load_processed_artifacts()
    artifacts = get_new_artifacts(settings.source_repo, processed_ids)

    succeeded = 0
    failed = 0
    skipped = 0
    for artifact in artifacts:
        artifact_id = str(artifact["id"])
        if artifact_id in processed_ids:
            skipped += 1
            continue

        work_dir = tempfile.mkdtemp(prefix="artifactory-uploader-")
        try:
            # 1) Download artifact from source repo.
            tgz_path = download_artifact(artifact, work_dir)

            # 2) Read package.json to decide validation path.
            package_json = extract_package_json(tgz_path)
            download_url = str(artifact["download_url"])
            package_name = str(package_json.get("name", artifact.get("name", "")))

            # 3) Validate using npm install for Linux packages, npm pack otherwise.
            if should_use_pack_validation(package_json, package_name):
                validation_result = run_npm_pack(download_url, work_dir)
                validation_method = "npm pack"
            else:
                validation_result = run_npm_install(download_url, work_dir)
                validation_method = "npm install"

            # 4) If validation failed, do not upload.
            if not is_validation_completed(validation_result):
                failed += 1
                logger.error(
                    "Validation failed artifact=%s method=%s output=%s",
                    artifact_id,
                    validation_method,
                    validation_result[1],
                )
                continue

            # 5) Upload to target repo and mark as processed when successful.
            if not upload_artifact(tgz_path, settings.target_repo, str(artifact["artifact_path"])):
                failed += 1
                logger.error("Upload failed artifact=%s", artifact_id)
                continue

            mark_as_processed(artifact_id)
            succeeded += 1
            logger.info("Promoted artifact=%s method=%s", artifact_id, validation_method)
        except (requests.RequestException, OSError, KeyError, ValueError) as exc:
            failed += 1
            logger.error("Processing failed artifact=%s error=%s", artifact_id, exc)
        finally:
            cleanup_temp_dir(work_dir)
            processed_ids.add(artifact_id)

    logger.info(
        "Run summary fetched=%s succeeded=%s failed=%s skipped=%s",
        len(artifacts),
        succeeded,
        failed,
        skipped,
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(run_once())
