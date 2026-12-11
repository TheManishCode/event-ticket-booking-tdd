# One image, one origin. The SPA is built here and served by the API process, so
# the browser sees a single origin: the session cookie is first-party (Safari
# blocks third-party cookies outright, which would sign a visitor out on every
# reload) and no CORS allowance or VITE_API_BASE is needed in production.

FROM node:22-alpine AS frontend

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


# The build stamp: the commit this image is, written into the image at build time,
# so a running process cannot claim a commit it was not built from. No setting is
# involved and nothing at run time can change it.
#
# The commit comes from the build environment, never from a directory: a build
# context has no `.git` (this host's does not), and a build that assumed one died
# at this line. CI passes BUILD_SHA; the host supplies RENDER_GIT_COMMIT. With
# neither, the script refuses and the build stops rather than shipping an image
# that cannot say what it is.
FROM python:3.12-slim AS stamp

WORKDIR /stamp
COPY backend/scripts/write_build_info.py ./write_build_info.py
ARG BUILD_SHA=""
ARG RENDER_GIT_COMMIT=""
ENV BUILD_SHA=${BUILD_SHA} RENDER_GIT_COMMIT=${RENDER_GIT_COMMIT}
RUN python write_build_info.py --out /stamp/build_info.json


FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FRONTEND_DIST=/app/static

# A dedicated unprivileged account: if the process is compromised it cannot
# write to the application code or install anything.
RUN groupadd --system app && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app

# The build context is the repository root, because the frontend stage needs
# `frontend/`. Every path in this stage is therefore root-relative too.
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app backend/alembic.ini ./
COPY --chown=app:app backend/alembic ./alembic
COPY --chown=app:app backend/app ./app
COPY --chown=app:app backend/scripts ./scripts
COPY --from=stamp --chown=app:app /stamp/build_info.json ./app/build_info.json
COPY --from=frontend --chown=app:app /build/dist ./static

USER app

EXPOSE 8000

# The seed runs on every boot, so it gates itself: outside ENVIRONMENT=development
# it writes nothing, and it never creates an administrator from a password in the
# repository. Keep it in the start command; do not rely on remembering to skip it.
CMD ["sh", "-c", "alembic upgrade head && python -m scripts.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
