#!/bin/sh
# Developer check of the S3 storage backend against a local S3 emulator (moto). Not used in production.
set -e
pip install -q 'moto[server]' >/dev/null 2>&1
(moto_server -H 127.0.0.1 -p 5055 >/tmp/moto.log 2>&1 &)
sleep 4
python - <<'PY'
import boto3
c = boto3.client("s3", endpoint_url="http://127.0.0.1:5055", aws_access_key_id="k", aws_secret_access_key="s", region_name="us-east-1")
c.create_bucket(Bucket="pd-test")
PY
S3_TEST_ENDPOINT=http://127.0.0.1:5055 S3_TEST_BUCKET=pd-test S3_TEST_ACCESS_KEY=k S3_TEST_SECRET_KEY=s pytest tests/test_storage.py -q
