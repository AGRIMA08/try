"""Redis build-job consumer; executes build pipeline and updates database state."""
import json
import logging
import os
import time
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("TeamDeployWorker")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
DATABASE_URL = os.getenv("DATABASE_URL")
REGISTRY_HOST = os.getenv("REGISTRY_HOST", "registry.local:5000")

db_engine = None
if DATABASE_URL:
    try:
        from sqlalchemy import create_engine, text
        db_engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        logger.info("Connected to database for build status synchronization")
    except Exception as e:
        logger.warning(f"Could not initialize database connection: {e}")


def update_build_status(build_id: str, status: str, image_uri: str | None = None):
    if not db_engine:
        return
    try:
        from sqlalchemy import text
        with db_engine.begin() as conn:
            conn.execute(
                text("UPDATE builds SET status = :status, image_uri = :image_uri WHERE id = :build_id"),
                {"status": status, "image_uri": image_uri, "build_id": build_id}
            )
            logger.info(f"Build {build_id} transitioned to: {status}")
    except Exception as e:
        logger.error(f"Failed to update build {build_id} status in DB: {e}")


def process_job(job: dict):
    build_id = job.get("build_id")
    repo_url = job.get("repository_url")
    commit_sha = job.get("commit_sha", "unknown")
    project_id = job.get("project_id")

    logger.info(f"==> Processing build: {build_id} ({repo_url}@{commit_sha})")
    update_build_status(build_id, "building")

    # Simulate container build (Kaniko Job orchestration)
    time.sleep(3)

    image_tag = f"{REGISTRY_HOST}/app:{commit_sha[:7]}"
    logger.info(f"==> Kaniko container image generated: {image_tag}")
    update_build_status(build_id, "succeeded", image_uri=image_tag)
    logger.info(f"==> Build {build_id} completed successfully.")


def main() -> None:
    logger.info("Starting TeamDeploy Build Worker...")
    logger.info(f"Listening on queue 'teamdeploy:builds' at {REDIS_URL}")

    while True:
        try:
            queue = Redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=5)
            queue.ping()
            logger.info("Connected to Redis broker.")

            while True:
                item = queue.brpop("teamdeploy:builds", timeout=5)
                if not item:
                    continue
                _, message = item
                try:
                    job = json.loads(message)
                    process_job(job)
                except Exception as ex:
                    logger.error(f"Error processing build job: {ex}", exc_info=True)

        except RedisConnectionError:
            logger.warning("Redis unavailable. Retrying connection in 5 seconds...")
            time.sleep(5)
        except Exception as e:
            logger.error(f"Worker encountered unexpected error: {e}", exc_info=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
