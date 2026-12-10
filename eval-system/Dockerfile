# eval-system image: the crew worker (and the controller) in one small image.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY evalsys/ evalsys/
COPY docs/ docs/
COPY data/ data/
ENV EVAL_BUS=kafka KAFKA_BOOTSTRAP=kafka:29092 EVAL_MODEL=fake-llm-v1
USER nobody
CMD ["python", "-m", "evalsys.stream", "worker", "--forever"]
