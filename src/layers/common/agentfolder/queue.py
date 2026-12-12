"""제작 대기열(SQS)에 작업을 넣는다.

왜 대기열인가: API Gateway 는 30초가 지나면 응답을 끊는다. 생성은 AI 응답을
기다려야 해서 그 선을 넘을 수 있고, 몰릴수록 넘기 쉽다. 접수와 제작을 나누면
접수는 1초 안에 끝나고, 제작은 대기열에 쌓인 만큼 천천히 처리된다.

메시지에는 `requestId` 와 `version` 만 넣는다. 설문 원문은 넣지 않는다.
SQS 메시지 크기 한도(256KB)를 넘길 수 있고, 대기열과 로그에 설문이 남기 때문이다.
제작 쪽은 S3 에 저장된 입력 JSON 을 읽는다.
"""

from __future__ import annotations

import json
from typing import Any

try:
    import boto3
    from botocore.config import Config as BotoConfig
    from botocore.exceptions import BotoCoreError, ClientError
except ImportError:  # pragma: no cover - 로컬 개발용
    boto3 = None
    BotoConfig = None

    class ClientError(Exception):
        pass

    class BotoCoreError(Exception):
        pass

from . import errors, obs
from .config import Config


def _client():
    if boto3 is None:  # pragma: no cover
        raise errors.StorageError("boto3 를 쓸 수 없습니다.")
    return boto3.client(
        "sqs",
        config=BotoConfig(
            connect_timeout=2,
            read_timeout=5,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


class BuildQueue:
    """제작 대기열. 시험에서는 client 를 가짜로 바꿔 끼운다."""

    def __init__(self, cfg: Config, *, client: Any = None) -> None:
        self.cfg = cfg
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = _client()
        return self._client

    def enqueue(self, request_id: str, version: int) -> str:
        """제작 한 건을 대기열에 넣고 메시지 id 를 돌려준다."""
        if not self.cfg.build_queue_url:
            raise errors.StorageError("제작 대기열 주소가 설정되지 않았습니다.")
        body = json.dumps({"requestId": request_id, "version": int(version)}, ensure_ascii=False)
        try:
            sent = self.client.send_message(QueueUrl=self.cfg.build_queue_url, MessageBody=body)
        except (ClientError, BotoCoreError) as exc:
            raise errors.StorageError("제작 대기열에 넣지 못했습니다.") from exc
        message_id = str((sent or {}).get("MessageId") or "")
        obs.log("build_enqueued", requestId=request_id, version=int(version))
        obs.metric("BuildEnqueued", 1)
        return message_id
