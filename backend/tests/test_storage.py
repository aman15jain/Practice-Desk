"""Storage backends. The S3 test runs only when an S3-compatible endpoint is provided
(S3_TEST_ENDPOINT, S3_TEST_BUCKET, S3_TEST_ACCESS_KEY, S3_TEST_SECRET_KEY), e.g. a local MinIO."""
import hashlib
import os
import uuid

import pytest

from app.core.config import get_settings
from app.storage import backends


def _key(data: bytes) -> str:
    return f"{uuid.uuid4()}/{uuid.uuid4()}/{hashlib.sha256(data).hexdigest()}"


def test_local_storage_roundtrip_and_traversal_guard(tmp_path):
    st = backends.LocalStorage(str(tmp_path))
    data = b"%PDF-1.4 hello"
    k = _key(data)
    st.put(k, data)
    assert st.exists(k) and st.get(k) == data
    st.delete(k)
    assert not st.exists(k)
    with pytest.raises(FileNotFoundError):
        st.get(k)
    for bad in ("../etc/passwd", "a/b/c", f"{uuid.uuid4()}/../../x"):
        with pytest.raises(ValueError):
            st.put(bad, b"x")


@pytest.mark.skipif(not os.environ.get("S3_TEST_ENDPOINT"), reason="no S3-compatible endpoint configured (set S3_TEST_*)")
def test_s3_storage_roundtrip_missing_key_semantics(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("S3_ENDPOINT_URL", os.environ["S3_TEST_ENDPOINT"])
    monkeypatch.setenv("S3_BUCKET", os.environ["S3_TEST_BUCKET"])
    monkeypatch.setenv("S3_ACCESS_KEY", os.environ["S3_TEST_ACCESS_KEY"])
    monkeypatch.setenv("S3_SECRET_KEY", os.environ["S3_TEST_SECRET_KEY"])
    get_settings.cache_clear()
    try:
        st = backends.S3Storage()
        data = b"scan bytes " * 100
        k = _key(data)
        assert not st.exists(k)
        with pytest.raises(FileNotFoundError):
            st.get(k)
        st.put(k, data)
        assert st.exists(k) and st.get(k) == data
        st.delete(k)
        assert not st.exists(k)
    finally:
        get_settings.cache_clear()
