import os

# رقم البورت: Console → Server info → Address → الرقم اللي بعد النقطتين
PORT = 1234

os.environ.setdefault("PORT", str(PORT))
os.environ.setdefault("MAX_MB", "300")          # مساحة Wispbyte 1 جيجا
os.environ.setdefault("JOB_TTL_MIN", "15")
os.environ.setdefault("DOWNLOAD_DIR", os.path.abspath("dl_tmp"))

from app import app  # noqa: E402

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ["PORT"]), threaded=True)
