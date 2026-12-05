from app.core.queues.base_job_queue import BaseRedisJobQueue


class EvaluationQueue(BaseRedisJobQueue):
    QUEUE_NAME = "evaluation_jobs"
    PAYLOAD_KEY = "evaluation_job_id"

    async def enqueue(self, evaluation_job_id: int) -> None:
        await self.enqueue_id(evaluation_job_id)


evaluation_queue = EvaluationQueue()
