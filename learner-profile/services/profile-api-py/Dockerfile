FROM python:3.13-slim
WORKDIR /app
COPY services/profile-api-py/pyproject.toml ./
RUN pip install --no-cache-dir fastapi uvicorn[standard] pydantic pydantic-settings sqlalchemy[asyncio] asyncpg aiosqlite pgvector httpx redis python-multipart pypdf
COPY services/profile-api-py/app ./app
COPY datasets ./datasets
EXPOSE 8010
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
