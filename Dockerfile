# Night Watch -- production image.
#
# One Uvicorn worker on purpose: the session state lives in the process
# memory, so a second worker would answer with a different view of the
# night. Scale out by running more containers, never more workers.
#
#   docker build -t night-watch .
#   docker run -p 8000:8000 --env-file .env night-watch

FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# Install the dependencies first so that a code change does not invalidate
# the dependency layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Run as a non-root user.
RUN useradd --create-home --shell /usr/sbin/nologin nightwatch \
    && chown -R nightwatch:nightwatch /srv
USER nightwatch

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" || exit 1

# ONE WORKER. See the note above.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
