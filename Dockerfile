FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WL_STATE_DIR=/var/lib/wl-sub \
    WL_XRAY_BIN=/usr/local/bin/xray

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY wl_checker ./wl_checker
COPY examples ./examples
COPY docs ./docs
RUN pip install --no-cache-dir . \
    && useradd --system --uid 10001 --create-home wlchecker \
    && mkdir -p /var/lib/wl-sub \
    && chown wlchecker:wlchecker /var/lib/wl-sub

USER wlchecker
VOLUME ["/var/lib/wl-sub"]

# Xray must be provided by the operator (mounted binary or sidecar image):
#   -v /usr/local/bin/xray:/usr/local/bin/xray:ro
ENTRYPOINT ["wl-checker"]
CMD ["run", "--verbose"]
