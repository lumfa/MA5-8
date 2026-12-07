FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-verified.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements-verified.txt && useradd --create-home appuser && chown appuser:appuser /app
COPY services ./services
USER appuser
ARG SERVICE=users
ENV PYTHONUNBUFFERED=1 SERVICE=${SERVICE}
CMD ["python", "-m", "services.run"]
