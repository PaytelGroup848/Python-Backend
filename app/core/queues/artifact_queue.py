from app.core.queues.base_job_queue import BaseRedisJobQueue


class ArtifactQueue(BaseRedisJobQueue):
    QUEUE_NAME = "artifact_jobs"
    PAYLOAD_KEY = "artifact_id"

    async def enqueue(self, artifact_id: int) -> None:
        await self.enqueue_id(artifact_id)


artifact_queue = ArtifactQueue()
