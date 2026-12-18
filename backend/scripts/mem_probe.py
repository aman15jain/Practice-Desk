"""Measure resident memory (RSS) of the pipeline stages inside ONE process. Developer tool for deployment sizing."""
import gc
import sys
import time
from pathlib import Path


def rss_mb() -> float:
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return -1.0


def hwm_mb() -> float:
    for line in open("/proc/self/status"):
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) / 1024
    return -1.0


def step(label, fn):
    t = time.time()
    r = fn()
    gc.collect()
    print(f"{label:52s} rss={rss_mb():7.1f} MB  peak={hwm_mb():7.1f} MB  ({time.time() - t:5.1f}s)", flush=True)
    return r


def main():
    print(f"{'python start':52s} rss={rss_mb():7.1f} MB")
    step("import FastAPI app (all routers, SQLAlchemy)", lambda: __import__("app.main"))
    from app.services.embeddings.embedder import embed_texts
    step("load embedding model + encode 1 query", lambda: embed_texts(["warm up"]))
    step("encode 30 chunks", lambda: embed_texts(["clause text " * 60] * 30))
    from app.services.extraction import pipeline
    fx = Path(sys.argv[1] if len(sys.argv) > 1 else "/fixtures")
    native = (fx / "03_Cedar_Fulfilment/02_vendor_agreement_24_pages.pdf").read_bytes()
    ocr2 = (fx / "01_Juniper_Transit/02_timber_handwritten_scan.pdf").read_bytes()
    for name, data in (("native 24-page PDF", native), ("scanned 2-page PDF (OCR 300dpi)", ocr2)):
        plan = step(f"analyze {name}", lambda d=data: pipeline.analyze(d, "application/pdf"))
        step(f"extract {name}", lambda d=data, p=plan: pipeline.extract(d, "application/pdf", p))
    print(f"\nPEAK RSS over the whole run: {hwm_mb():.0f} MB")


main()
