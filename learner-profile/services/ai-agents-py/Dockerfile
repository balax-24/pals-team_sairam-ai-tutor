FROM python:3.13-slim
WORKDIR /app
COPY services/ai-agents-py/pyproject.toml ./
RUN pip install --no-cache-dir fastapi uvicorn[standard] pydantic httpx
COPY services/ai-agents-py/app ./app
EXPOSE 8012
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8012"]
