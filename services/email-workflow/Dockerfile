FROM python:3.11-slim

RUN groupadd --gid 1000 appuser && \
    useradd --uid 1000 --gid appuser --create-home appuser

WORKDIR /app

COPY services/shared/ /shared/

COPY services/email-workflow/ .

RUN pip install --upgrade pip

RUN pip install --no-cache-dir /shared

# EmailStr ke liye required dependency
RUN pip install --no-cache-dir email-validator cryptography

RUN pip install --no-cache-dir .

USER appuser

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]