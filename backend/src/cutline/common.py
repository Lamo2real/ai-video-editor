"""Shared AWS clients, settings and small helpers."""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache

import boto3
from botocore.config import Config

REGION = os.environ.get("AWS_REGION", "eu-north-1")
TABLE_NAME = os.environ.get("TABLE_NAME", "cutline")
MEDIA_BUCKET = os.environ.get("MEDIA_BUCKET", "cutline-media")
STATE_MACHINE_ARN = os.environ.get("STATE_MACHINE_ARN", "")
BEDROCK_REGION = os.environ.get("BEDROCK_REGION", "eu-central-1")
MODEL_ID = os.environ.get("MODEL_ID", "global.anthropic.claude-fable-5-2")

MAX_SEGMENT = 2.0


@lru_cache(maxsize=None)
def s3():
    # Virtual-hosted, regional SigV4 URLs so presigned links work right after bucket creation.
    return boto3.client(
        "s3",
        region_name=REGION,
        endpoint_url=f"https://s3.{REGION}.amazonaws.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )


@lru_cache(maxsize=None)
def table():
    return boto3.resource("dynamodb", region_name=REGION).Table(TABLE_NAME)


@lru_cache(maxsize=None)
def sfn():
    return boto3.client("stepfunctions", region_name=REGION)


@lru_cache(maxsize=None)
def transcribe():
    return boto3.client("transcribe", region_name=REGION)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def to_ddb(value):
    """Floats are not allowed in DynamoDB; round-trip through Decimal."""
    return json.loads(json.dumps(value), parse_float=Decimal)


def from_ddb(value):
    if isinstance(value, list):
        return [from_ddb(v) for v in value]
    if isinstance(value, dict):
        return {k: from_ddb(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def presign_get(key: str, expires: int = 6 * 3600, download_name: str | None = None) -> str:
    params = {"Bucket": MEDIA_BUCKET, "Key": key}
    if download_name:
        params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
    return s3().generate_presigned_url("get_object", Params=params, ExpiresIn=expires)


def presign_put(key: str, content_type: str, expires: int = 3600) -> str:
    return s3().generate_presigned_url(
        "put_object",
        Params={"Bucket": MEDIA_BUCKET, "Key": key, "ContentType": content_type},
        ExpiresIn=expires,
    )
