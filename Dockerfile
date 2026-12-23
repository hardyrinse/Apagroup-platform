FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APA_DATA=/var/lib/apa
WORKDIR /app

FROM base AS dependencies
COPY requirements.txt .
COPY deploy/wheels/ /wheels/
RUN if ls /wheels/*.whl >/dev/null 2>&1; then export PIP_NO_INDEX=1; fi && \
    python -m pip install --no-cache-dir --only-binary=cffi,pyvips-binary --find-links=/wheels -r requirements.txt && \
    python -m pip check

FROM base AS runtime
COPY --from=dependencies /usr/local/ /usr/local/
COPY manage.py requirements.txt ./
COPY accounts/ accounts/
COPY cases/ cases/
COPY config/ config/
COPY core/ core/
COPY operations/ operations/
COPY qa/ qa/
COPY sitepages/ sitepages/
COPY sourcing/ sourcing/
COPY static/ static/
COPY suppliers/ suppliers/
COPY templates/ templates/
RUN groupadd -g 10001 apa && useradd -u 10001 -g apa -M apa && \
    chmod -R a+rX /app && mkdir -p /var/lib/apa && chown apa:apa /var/lib/apa && \
    python -m qa.release && chmod -R a+rX /app/staticfiles
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "config.wsgi", "--no-control-socket", "--bind=0.0.0.0:8000", "--workers=3", "--timeout=90"]
