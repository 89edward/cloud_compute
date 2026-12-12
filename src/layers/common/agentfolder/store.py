"""DynamoDB access.

One table, three item shapes, all keyed by (pk, sk):

    pk = REQ#<requestId>   sk = META        request record: token hash, latest version, expiry
    pk = REQ#<requestId>   sk = V#00001     one generated version
    pk = IDEM#<key>        sk = IDEM        idempotency claim -> (requestId, version)
    pk = QUOTA#<yyyymmdd>  sk = QUOTA       daily generation counter

Only the SHA-256 digest of a management token is stored; the token itself never
reaches DynamoDB, a log line or a URL.
"""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from . import errors, obs
from .config import Config

STATUS_PROCESSING = "PROCESSING"
STATUS_COMPLETED = "COMPLETED"
STATUS_FAILED = "FAILED"

MODE_AI = "ai"
MODE_FALLBACK = "fallback"


def _resource():
    return boto3.resource(
        "dynamodb",
        config=BotoConfig(
            connect_timeout=2, read_timeout=5, retries={"max_attempts": 3, "mode": "standard"}
        ),
    )


def request_pk(request_id: str) -> str:
    return f"REQ#{request_id}"


def version_sk(version: int) -> str:
    return f"V#{version:05d}"


def _plain(value: Any) -> Any:
    """Convert DynamoDB Decimals back into ints/floats for JSON output."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


class RequestStore:
    def __init__(self, cfg: Config, *, table: Any = None) -> None:
        self.cfg = cfg
        self._table = table if table is not None else _resource().Table(cfg.table_name)

    # ---------- expiry ----------

    def expires_at(self, now: int | None = None) -> int:
        return int(now or time.time()) + self.cfg.retention_seconds

    @staticmethod
    def is_expired(item: dict[str, Any], now: int | None = None) -> bool:
        """Checked in code as well as by the table TTL, which is not immediate."""
        expires = item.get("expiresAt")
        if expires is None:
            return False
        return int(expires) <= int(now or time.time())

    # ---------- daily limit ----------

    def claim_daily_slot(self, day: str) -> int:
        """Conditional counter increment; raises when the daily limit is used up."""
        limit = self.cfg.daily_generation_limit
        try:
            response = self._table.update_item(
                Key={"pk": f"QUOTA#{day}", "sk": "QUOTA"},
                UpdateExpression="SET #c = if_not_exists(#c, :zero) + :one, expiresAt = :exp",
                ConditionExpression="attribute_not_exists(#c) OR #c < :limit",
                ExpressionAttributeNames={"#c": "count"},
                ExpressionAttributeValues={
                    ":zero": 0,
                    ":one": 1,
                    ":limit": limit,
                    ":exp": self.expires_at(),
                },
                ReturnValues="UPDATED_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                obs.metric("DailyLimitRejected", 1)
                raise errors.RateLimitError(
                    f"오늘 생성 한도 {limit}건을 모두 사용했습니다. 내일 다시 시도해 주세요."
                ) from exc
            raise
        used = int(response["Attributes"]["count"])
        # 하루 한도에 얼마나 닿았는지. 80% 경보가 이 값을 본다.
        if limit > 0:
            obs.metric("DailyQuotaUsedPercent", round(used * 100 / limit, 1), unit="Percent")
        return used

    # ---------- 사람별 하루 한도 (2026-12-06) ----------

    def _bump(self, pk: str, limit: int) -> bool:
        """pk 의 오늘 개수를 하나 올린다. 한도에 닿아 있으면 올리지 않고 False."""
        try:
            self._table.update_item(
                Key={"pk": pk, "sk": "QUOTA"},
                UpdateExpression="SET #c = if_not_exists(#c, :zero) + :one, expiresAt = :exp",
                ConditionExpression="attribute_not_exists(#c) OR #c < :limit",
                ExpressionAttributeNames={"#c": "count"},
                ExpressionAttributeValues={":zero": 0, ":one": 1, ":limit": limit, ":exp": self.expires_at()},
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def _unbump(self, pk: str) -> None:
        """앞에서 올린 개수를 되돌린다. 뒤 단계에서 거절됐을 때 쓴다."""
        try:
            self._table.update_item(
                Key={"pk": pk, "sk": "QUOTA"},
                UpdateExpression="SET #c = if_not_exists(#c, :zero) + :one",
                ExpressionAttributeNames={"#c": "count"},
                ExpressionAttributeValues={":zero": 1, ":one": -1},
            )
        except ClientError:
            pass  # 되돌리기 실패는 그 사람 몫 1건이 덜 남는 것뿐이다.

    def claim_generation_slots(self, day: str, client_key: str | None, ip_key: str | None) -> int:
        """브라우저 → 접속 주소 → 전체 순서로 오늘 몫을 하나씩 잡는다.

        어느 단계에서 막히면 앞에서 잡은 몫은 되돌린다. 키는 이미 알아볼 수 없게
        바꾼 값이다 (원래 주소 · 번호는 여기 오지 않는다). 기록은 하루 뒤 지워진다.
        """
        taken: list[str] = []
        steps = [
            (client_key, self.cfg.client_daily_limit, f"QUOTA#{day}#C#{client_key}", errors.ClientLimitError, "ClientLimitRejected"),
            (ip_key, self.cfg.ip_daily_limit, f"QUOTA#{day}#I#{ip_key}", errors.IpLimitError, "IpLimitRejected"),
        ]
        for key, limit, pk, error, metric in steps:
            if not key or limit <= 0:
                continue
            if not self._bump(pk, limit):
                for done in taken:
                    self._unbump(done)
                obs.metric(metric, 1)
                raise error(f"{error.message} 내일 다시 시도해 주세요. (하루 {limit}건)")
            taken.append(pk)
        try:
            return self.claim_daily_slot(day)
        except errors.RateLimitError:
            for done in taken:
                self._unbump(done)
            raise

    # ---------- idempotency ----------

    def claim_idempotency(
        self, key: str, request_id: str, version: int
    ) -> dict[str, Any] | None:
        """Claim an idempotency key.

        Returns None when the claim is new. Returns the existing claim when the
        key was already used, which is how a duplicate submit or a client retry
        is routed to the version that already exists instead of billing a second
        model call.
        """
        now = int(time.time())
        try:
            self._table.put_item(
                Item={
                    "pk": f"IDEM#{key}",
                    "sk": "IDEM",
                    "requestId": request_id,
                    "version": version,
                    "createdAt": now,
                    "expiresAt": self.expires_at(now),
                },
                ConditionExpression="attribute_not_exists(pk)",
            )
            return None
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
        existing = self._table.get_item(Key={"pk": f"IDEM#{key}", "sk": "IDEM"}).get("Item")
        return _plain(existing) if existing else None

    def update_idempotency_version(self, key: str, request_id: str, version: int) -> None:
        self._table.update_item(
            Key={"pk": f"IDEM#{key}", "sk": "IDEM"},
            UpdateExpression="SET requestId = :r, #v = :version",
            ExpressionAttributeNames={"#v": "version"},
            ExpressionAttributeValues={":r": request_id, ":version": version},
        )

    # ---------- request record ----------

    def create_request(self, request_id: str, token_hash: str) -> dict[str, Any]:
        now = int(time.time())
        item = {
            "pk": request_pk(request_id),
            "sk": "META",
            "requestId": request_id,
            "tokenHash": token_hash,
            "createdAt": now,
            "latestVersion": 0,
            "expiresAt": self.expires_at(now),
        }
        try:
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise errors.ConflictError("같은 요청 번호가 이미 있습니다.") from exc
            raise
        return item

    def get_request(self, request_id: str) -> dict[str, Any]:
        item = self._table.get_item(Key={"pk": request_pk(request_id), "sk": "META"}).get("Item")
        if not item:
            raise errors.NotFoundError()
        item = _plain(item)
        if self.is_expired(item):
            raise errors.GoneError()
        return item

    def authorize(self, request_id: str, token: str) -> dict[str, Any]:
        """Look up the request and check the management token digest."""
        from .tokens import token_matches

        record = self.get_request(request_id)
        if not token_matches(token, record.get("tokenHash", "")):
            obs.log_error("token_rejected", requestId=request_id)
            obs.metric("TokenRejected", 1)
            raise errors.AuthError()
        return record

    def next_version(self, request_id: str) -> int:
        """Atomic counter, so two concurrent regenerates cannot share a version."""
        response = self._table.update_item(
            Key={"pk": request_pk(request_id), "sk": "META"},
            UpdateExpression="SET latestVersion = if_not_exists(latestVersion, :zero) + :one",
            ConditionExpression="attribute_exists(pk)",
            ExpressionAttributeValues={":zero": 0, ":one": 1},
            ReturnValues="UPDATED_NEW",
        )
        return int(response["Attributes"]["latestVersion"])

    # ---------- versions ----------

    def start_version(self, request_id: str, version: int, *, idempotency_key: str) -> dict[str, Any]:
        now = int(time.time())
        item = {
            "pk": request_pk(request_id),
            "sk": version_sk(version),
            "requestId": request_id,
            "version": version,
            "status": STATUS_PROCESSING,
            "idempotencyKey": idempotency_key,
            "createdAt": now,
            "startedAt": now,
            "expiresAt": self.expires_at(now),
        }
        try:
            self._table.put_item(
                Item=item,
                # A COMPLETED version is never overwritten; a PROCESSING row
                # left behind by a timed-out run, or a FAILED one, may be retaken.
                ConditionExpression="attribute_not_exists(pk) OR #s <> :completed",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":completed": STATUS_COMPLETED},
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                # A completed version is never overwritten.
                raise errors.ConflictError("이미 완료된 버전입니다.") from exc
            raise
        return item

    def complete_version(
        self,
        request_id: str,
        version: int,
        *,
        mode: str,
        model_id: str,
        prompt_version: str,
        input_key: str,
        zip_key: str,
        zip_bytes: int,
        preview: dict[str, Any],
        error_class: str | None = None,
        duplicate_references: int = 0,
    ) -> dict[str, Any]:
        now = int(time.time())
        try:
            response = self._table.update_item(
                Key={"pk": request_pk(request_id), "sk": version_sk(version)},
                UpdateExpression=(
                    "SET #s = :completed, #m = :mode, modelId = :model, "
                    "promptVersion = :prompt, inputKey = :input, zipKey = :zip, "
                    "zipBytes = :bytes, #p = :preview, completedAt = :now, "
                    "isFallback = :fallback, errorClass = :error, "
                    "duplicateReferences = :dupes"
                ),
                ConditionExpression="attribute_exists(pk) AND #s = :processing",
                ExpressionAttributeNames={"#s": "status", "#m": "mode", "#p": "preview"},
                ExpressionAttributeValues={
                    ":completed": STATUS_COMPLETED,
                    ":processing": STATUS_PROCESSING,
                    ":mode": mode,
                    ":model": model_id or "-",
                    ":prompt": prompt_version,
                    ":input": input_key,
                    ":zip": zip_key,
                    ":bytes": zip_bytes,
                    ":preview": preview,
                    ":now": now,
                    ":fallback": mode == MODE_FALLBACK,
                    ":error": error_class or "-",
                    ":dupes": int(duplicate_references or 0),
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise errors.ConflictError("버전 상태를 갱신할 수 없습니다.") from exc
            obs.log_error("complete_version_failed", requestId=request_id, version=version)
            raise errors.StorageError() from exc
        return _plain(response["Attributes"])

    def fail_version(self, request_id: str, version: int, *, error_class: str) -> None:
        """Record a processing failure separately from a user-input rejection."""
        try:
            self._table.update_item(
                Key={"pk": request_pk(request_id), "sk": version_sk(version)},
                UpdateExpression="SET #s = :failed, errorClass = :error, failedAt = :now",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={
                    ":failed": STATUS_FAILED,
                    ":error": error_class,
                    ":now": int(time.time()),
                },
            )
        except ClientError:
            obs.log_error("fail_version_write_failed", requestId=request_id, version=version)

    def get_version(self, request_id: str, version: int) -> dict[str, Any]:
        item = self._table.get_item(
            Key={"pk": request_pk(request_id), "sk": version_sk(version)}
        ).get("Item")
        if not item:
            raise errors.NotFoundError("요청한 버전을 찾을 수 없습니다.")
        item = _plain(item)
        if self.is_expired(item):
            raise errors.GoneError()
        return item

    def list_versions(self, request_id: str) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        response = self._table.query(
            KeyConditionExpression=Key("pk").eq(request_pk(request_id))
            & Key("sk").begins_with("V#"),
            ScanIndexForward=True,
        )
        return [_plain(item) for item in response.get("Items", [])]

    def latest_completed(self, request_id: str) -> dict[str, Any] | None:
        versions = self.list_versions(request_id)
        completed = [v for v in versions if v.get("status") == STATUS_COMPLETED]
        return completed[-1] if completed else None

    def is_stuck(self, version_item: dict[str, Any]) -> bool:
        """True when a PROCESSING version is old enough to be retaken.

        A Lambda that times out mid-generation leaves a PROCESSING row behind.
        After `STUCK_AFTER_SECONDS` a retry with the same idempotency key is
        allowed to redo that same version instead of returning 409 forever.
        """
        if version_item.get("status") != STATUS_PROCESSING:
            return False
        started = int(version_item.get("startedAt") or version_item.get("createdAt") or 0)
        return (int(time.time()) - started) >= self.cfg.stuck_after_seconds
