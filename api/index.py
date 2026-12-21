# Vercel entrypoint: exposes the FastAPI app as one serverless function.
from app.main import app  # noqa: F401
