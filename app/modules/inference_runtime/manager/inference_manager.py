from __future__ import annotations

import asyncio
import inspect
import time
from types import SimpleNamespace
from typing import Any, AsyncIterator

from fastapi import HTTPException, status

from app.modules.inference_runtime.schemas.inference_request import InferenceRequest
from app.modules.inference_runtime.schemas.inference_response import InferenceResponse
from app.modules.model_runtime.schemas.loaded_model import LoadedModel


def _format_context_prompt(request: InferenceRequest) -> str:
    return "\n".join(f"{m.role}: {m.content}" for m in request.context.messages)


class InferenceManager:
    """Executes synchronous and streaming inference against a LoadedModel container."""

    async def _run_model(self, runtime: LoadedModel, request: InferenceRequest) -> Any:
        engine = runtime.model
        if engine is None:
            raise RuntimeError("Loaded model engine is missing")

        custom_gen = getattr(engine, "generate_async", None)
        if callable(custom_gen):
            res = custom_gen(request=request)
            return await res if inspect.isawaitable(res) else res

        if runtime.tokenizer is not None and callable(getattr(engine, "generate", None)):
            prompt_text = _format_context_prompt(request)

            def _sync_infer() -> SimpleNamespace:
                encoded = runtime.tokenizer(prompt_text, return_tensors="pt")
                input_ids = encoded["input_ids"]
                prompt_tokens = int(input_ids.shape[-1])
                output_ids = engine.generate(
                    **encoded,
                    max_new_tokens=request.max_new_tokens,
                    temperature=request.temperature,
                    top_p=request.top_p,
                    top_k=request.top_k,
                    repetition_penalty=request.repetition_penalty,
                    do_sample=request.temperature > 0.0,
                )
                generated_ids = output_ids[0][prompt_tokens:]
                text = runtime.tokenizer.decode(generated_ids, skip_special_tokens=True)
                generated_tokens = int(generated_ids.shape[-1])
                return SimpleNamespace(
                    text=text,
                    finish_reason="stop" if generated_tokens < request.max_new_tokens else "length",
                    prompt_tokens=prompt_tokens,
                    generated_tokens=generated_tokens,
                    total_tokens=prompt_tokens + generated_tokens,
                )

            return await asyncio.to_thread(_sync_infer)

        raw_gen = getattr(engine, "generate", None)
        if callable(raw_gen):
            res = raw_gen(request=request)
            return await res if inspect.isawaitable(res) else res

        raise RuntimeError(f"Runtime model '{runtime.model_name}' does not support text generation")

    async def generate(
        self,
        runtime: LoadedModel,
        request: InferenceRequest,
    ) -> InferenceResponse:
        if runtime is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Model runtime is not available",
            )

        start_time = time.perf_counter()
        try:
            result = await self._run_model(runtime, request)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Inference failed: {str(exc)}",
            )

        latency_ms = int((time.perf_counter() - start_time) * 1000)
        return InferenceResponse(
            text=str(getattr(result, "text", "")),
            finish_reason=str(getattr(result, "finish_reason", "stop")),
            prompt_tokens=int(getattr(result, "prompt_tokens", 0)),
            generated_tokens=int(getattr(result, "generated_tokens", 0)),
            total_tokens=int(getattr(result, "total_tokens", 0)),
            latency_ms=latency_ms,
        )

    async def generate_stream(
        self,
        runtime: LoadedModel,
        request: InferenceRequest,
    ) -> AsyncIterator[str]:
        response = await self.generate(runtime=runtime, request=request)
        if response.text:
            yield response.text


inference_manager = InferenceManager()
