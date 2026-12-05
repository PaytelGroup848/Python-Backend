from app.core.queues.base_job_queue import BaseRedisJobQueue


class TrainingQueue(BaseRedisJobQueue):
    QUEUE_NAME = "training_jobs"
    PAYLOAD_KEY = "training_job_id"

    async def enqueue(self, training_job_id: int) -> None:
        await self.enqueue_id(training_job_id)


training_queue = TrainingQueue()
