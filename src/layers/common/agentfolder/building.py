"""폴더 한 벌을 실제로 만드는 부분.

접수(generate-folder)와 제작(build-folder)을 나누면서 이리로 옮겼다. 이 파일은
AI 를 부르고, 실패하면 팀이 쓴 기본 폴더로 채우고, ZIP 을 만들어 S3 에 올리고,
마지막에 DynamoDB 를 COMPLETED 로 바꾼다.

순서가 중요하다. 산출물을 먼저 올리고 상태를 마지막에 바꾼다. 그래야 COMPLETED
인 버전 뒤에는 반드시 ZIP 이 있고, 서명 URL 이 없는 파일을 가리키는 일이 없다.
"""

from __future__ import annotations

from typing import Any, Callable

from . import ai, errors, obs, objects, packaging, references, store, templates
from .config import Config

FALLBACK_NOTICE = (
    "AI 생성에 실패해 팀이 작성한 기본 폴더를 내려드립니다. "
    "GUIDE.md 의 내용을 직접 다듬어 쓰시거나, 잠시 후 재생성을 눌러 주세요."
)


def build_version(
    *,
    cfg: Config,
    model: ai.ModelClient,
    object_store: objects.ObjectStore,
    request_store: store.RequestStore,
    survey: dict[str, Any],
    request_id: str,
    version: int,
    remaining_ms: Callable[[], int],
    input_key: str | None = None,
) -> tuple[dict[str, Any], str | None]:
    """AI(또는 기본 폴더) → ZIP → S3 → COMPLETED.

    `input_key` 가 주어지면 입력 JSON 은 이미 저장된 것으로 보고 다시 쓰지 않는다.
    접수 단계에서 먼저 저장하기 때문이다.
    """
    created_at = templates.utc_now_iso()
    notice: str | None = None
    error_class: str | None = None

    # X-5: 올린 참고 자료의 실제 바이트를 여기서 읽는다. 설문에는 업로드ID 만
    # 들어 있다. `survey` 는 그대로 두고 사본을 쓴다. 입력 JSON 에 원본 바이트가
    # 섞이면 같은 자료를 두 번 저장하게 된다.
    # 프롬프트에 들어가는 자료 분량은 입력 한도의 1/4 로 묶는다. 설문 글은 접수
    # 단계에서 이미 한도 안에 있는지 확인했고, 자료가 그 나머지를 다 먹으면
    # 안 된다. 잘려도 폴더 안의 원본과 글자본은 온전하다.
    filled = references.with_contents(
        object_store, survey, prompt_tokens=max(cfg.max_input_tokens // 4, 400)
    )

    with obs.Timer() as total:
        try:
            instructions, model_meta = model.generate(filled, remaining_ms=remaining_ms)
            mode = store.MODE_AI
            # 두 번째 AI 가 만들었으면 그 모델을 적는다 (2026-12-06).
            model_id = model_meta.get("modelId") or cfg.model_id
        except errors.ModelError as exc:
            # 두 번째 실패이거나, 다시 시도할 수 없는 실패이거나, 남은 시간이 없다.
            instructions = templates.fallback_instructions(filled)
            model_meta = {}
            mode = store.MODE_FALLBACK
            model_id = "-"
            error_class = exc.error_class
            notice = FALLBACK_NOTICE
            obs.log_error(
                "fallback_used", requestId=request_id, version=version, errorClass=error_class
            )
            obs.metric("FallbackCount", 1, dimensions={"ErrorClass": error_class})

        meta = {
            "requestId": request_id,
            "version": version,
            "mode": mode,
            "createdAt": created_at,
            "modelId": model_id,
            "promptVersion": cfg.prompt_version,
            "retentionDays": cfg.retention_days,
            # ZIP 안의 acp-term 이 어느 사이트에서 오는 연결을 받을지 정하는 값
            "allowedOrigins": cfg.allowed_origins,
        }
        files = templates.build_files(filled, instructions, meta)
        preview = templates.build_preview(filled, instructions, files)

        try:
            zip_bytes = packaging.build_zip(files)
        except ValueError as exc:
            request_store.fail_version(request_id, version, error_class="zip_too_large")
            raise errors.StorageError("결과 ZIP이 너무 큽니다.") from exc

        try:
            if input_key is None:
                input_key = object_store.put_input(
                    request_id, version, packaging.input_snapshot(survey, meta)
                )
            zip_key = object_store.put_zip(request_id, version, zip_bytes)
        except errors.StorageError:
            request_store.fail_version(request_id, version, error_class="storage_put")
            obs.metric("ProcessingFailure", 1, dimensions={"ErrorClass": "storage_put"})
            raise

        try:
            completed = request_store.complete_version(
                request_id,
                version,
                mode=mode,
                model_id=model_id,
                prompt_version=cfg.prompt_version,
                input_key=input_key,
                zip_key=zip_key,
                zip_bytes=len(zip_bytes),
                preview=preview,
                error_class=error_class,
                duplicate_references=int(filled.get("referenceDuplicates") or 0),
            )
        except errors.AppError:
            request_store.fail_version(request_id, version, error_class="storage_db")
            obs.metric("ProcessingFailure", 1, dimensions={"ErrorClass": "storage_db"})
            raise

    obs.log(
        "version_completed",
        requestId=request_id,
        version=version,
        mode=mode,
        durationMs=total.ms,
        provider=cfg.provider,
        modelId=model_id,
        promptVersion=cfg.prompt_version,
        zipBytes=len(zip_bytes),
        referenceCount=len(filled.get("references") or []),
        toolCount=len(survey["tools"]),
        errorClass=error_class,
        inputTokens=model_meta.get("inputTokens"),
        outputTokens=model_meta.get("outputTokens"),
    )
    obs.metric("GenerationLatencyMs", total.ms, unit="Milliseconds", dimensions={"Mode": mode})
    obs.metric("GenerationCompleted", 1, dimensions={"Mode": mode})
    return completed, notice
