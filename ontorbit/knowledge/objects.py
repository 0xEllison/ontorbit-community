"""Immutable, content-verified S3 objects for originals and PageIndex documents."""

import hashlib
import os
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from ..errors import DomainError


def bucket():
    return os.environ["S3_BUCKET"]


@lru_cache(maxsize=1)
def client():
    endpoint = os.environ["S3_ENDPOINT"]
    key, secret = os.getenv("S3_ACCESS_KEY"), os.getenv("S3_SECRET_KEY")
    if endpoint == "http://s3:8333" and not (key or secret):
        key, secret = "ontorbit", Path("/keys/s3").read_text().strip()
    if bool(key) != bool(secret):
        raise DomainError("s3_config", "S3 的访问密钥和私钥须成对配置。", 503)
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=key or None,
        aws_secret_access_key=secret or None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=15,
            retries={"max_attempts": 2},
        ),
    )


def check():
    try:
        client().head_bucket(Bucket=bucket())
    except (BotoCoreError, ClientError):
        raise DomainError(
            "s3_unavailable", "无法访问 S3 存储桶，请检查存储服务、桶名及凭据。", 503
        ) from None


def put(prefix, revision, data, media_type):
    digest = hashlib.sha256(data).hexdigest()
    key = f"{prefix}/{revision}/{digest}"
    try:
        client().put_object(Bucket=bucket(), Key=key, Body=data, ContentType=media_type)
    except (BotoCoreError, ClientError):
        raise DomainError("s3_write", "文件未能写入 S3，请检查存储后重试。", 503) from None
    return key


def get(key):
    try:
        response = client().get_object(Bucket=bucket(), Key=key)
        with response["Body"] as stream:
            data = stream.read()
    except (BotoCoreError, ClientError):
        raise DomainError("s3_read", "S3 中的版本文件暂不可读，请检查对象和存储连接。", 503) from None
    if hashlib.sha256(data).hexdigest() != key.rsplit("/", 1)[-1]:
        raise DomainError("s3_integrity", "S3 对象与该版本的内容摘要不一致。", 503)
    return data
