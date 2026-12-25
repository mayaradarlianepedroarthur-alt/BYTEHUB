FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends clamav clamav-freshclam && freshclam || true
WORKDIR /app
COPY requirements*.txt .
RUN pip install --no-cache-dir -r requirements-server.txt
COPY . .
ENV BYTEHUB_DATA=/data BYTEHUB_HTTPS=1 BYTEHUB_TRUST_PROXY=1
VOLUME /data
EXPOSE 8000
CMD ["gunicorn", "-b", "0.0.0.0:8000", "-w", "2", "--threads", "8", "--timeout", "900", "app:app"]
