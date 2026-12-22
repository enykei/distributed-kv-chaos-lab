import os
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from src.common.models import LOCAL


def client():
    return boto3.client("s3", endpoint_url=os.getenv("S3_URL", "http://127.0.0.1:9000"),
        aws_access_key_id="minioadmin", aws_secret_access_key="minioadmin",
        region_name="us-east-1", config=Config(s3={"addressing_style":"path"},
        request_checksum_calculation="when_required", connect_timeout=2, read_timeout=5,
        retries={"max_attempts":2}, proxies={}))


def ensure(s3, bucket):
    try:
        s3.create_bucket(Bucket=bucket)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise
