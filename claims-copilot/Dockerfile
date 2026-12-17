# copilot-api: Claims Copilot web service. Build from the repo root:
#   docker build -f claims-copilot/Dockerfile -t claimstream/copilot-api .
FROM python:3.12-slim
WORKDIR /app
COPY claims-copilot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY claims-copilot/ .
# Non-root user (threat model T-09)
RUN useradd --uid 10001 --create-home copilot && mkdir -p /app/data && chown copilot /app/data
USER copilot
ENV COPILOT_MODE=fake PYTHONUNBUFFERED=1
EXPOSE 8765
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health')"
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8765"]
