"""Verify the configured STORAGE_BACKEND with a real PDF: upload -> exists -> download (byte-identical) -> delete -> gone.
Uses a random, clearly-named key that is removed afterwards; never prints credentials.
    STORAGE_BACKEND=s3 S3_*=... python -m scripts.storage_check [--pdf /fixtures/.../file.pdf]"""
import argparse
import hashlib
import sys
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.storage.backends import get_storage


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", default="/fixtures/01_Juniper_Transit/01_steel_tax_invoice.pdf")
    a = ap.parse_args()
    s = get_settings()
    print(f"backend={s.storage_backend} endpoint={s.s3_endpoint_url or '-'} bucket={s.s3_bucket or '-'} region={s.s3_region}")
    data = Path(a.pdf).read_bytes()
    key = f"{uuid.uuid4()}/{uuid.uuid4()}/{hashlib.sha256(data).hexdigest()}"
    st = get_storage()
    ok = True

    def check(name, cond):
        nonlocal ok
        ok &= bool(cond)
        print(("[ok]   " if cond else "[FAIL] ") + name)

    try:
        check("not present before upload", not st.exists(key))
        st.put(key, data)
        check(f"uploaded PDF ({len(data)} bytes)", st.exists(key))
        back = st.get(key)
        check("downloaded bytes identical (sha256 match)", hashlib.sha256(back).hexdigest() == hashlib.sha256(data).hexdigest() and back[:5] == b"%PDF-")
    except Exception as e:  # noqa: BLE001
        ok = False
        print("[FAIL]", type(e).__name__, str(e)[:300].replace(s.s3_secret_key or "\0", "***").replace(s.s3_access_key or "\0", "***"))
    finally:
        try:
            st.delete(key)
            check("deleted", not st.exists(key))
            try:
                st.get(key)
                check("get after delete raises FileNotFoundError", False)
            except FileNotFoundError:
                check("get after delete raises FileNotFoundError", True)
        except Exception as e:  # noqa: BLE001
            ok = False
            print("[FAIL] cleanup:", type(e).__name__)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
