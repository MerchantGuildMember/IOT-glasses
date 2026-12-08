# FastAPI app image. Built by docker-compose.yml; never run on its own port
# in production, nginx sits in front of it.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

# A user with no login shell and no sudo. /data holds the database and the
# encrypted photos (a named volume, so it survives rebuilds).
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin glasses \
    && mkdir /data && chown glasses:glasses /data && chmod 700 /data
USER glasses

EXPOSE 8000

# --proxy-headers with nginx's fixed address only: the login lockout sees the
# real visitor IP, and nobody else can fake X-Forwarded-For.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "172.28.0.10", \
     "--no-server-header"]
