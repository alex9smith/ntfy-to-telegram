# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193 AS build
# PyInstaller uses binutils to find and strip libraries.
RUN apk add --no-cache binutils
COPY --from=uv /uv /bin/
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group bundle --no-install-project
COPY README.md LICENCE ./
COPY src ./src
RUN uv sync --locked --no-dev --group bundle --no-editable
# Collects only the parts of Python and the dependencies that the app imports. The excluded modules
# are imported by code that never runs here.
RUN .venv/bin/pyinstaller --name ntfy-to-telegram --onedir --strip --distpath /dist \
    --copy-metadata ntfy-to-telegram --collect-data ntfy_to_telegram \
    --exclude-module _pyrepl --exclude-module curses --exclude-module pydoc \
    --exclude-module readline --exclude-module setuptools --exclude-module sqlite3 \
    --exclude-module tkinter --exclude-module unittest --exclude-module xmlrpc \
    .venv/bin/ntfy-to-telegram

FROM scratch
COPY --from=build /lib/ld-musl-*.so.1 /lib/
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/cert.pem
COPY --from=build /dist/ntfy-to-telegram /app
COPY LICENCE THIRD_PARTY_NOTICES.md /
# The launcher needs zlib before it can find the libraries that it was bundled with.
ENV LD_LIBRARY_PATH=/app/_internal
USER 65532:65532
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --start-interval=1s \
    CMD ["/app/ntfy-to-telegram", "healthcheck"]
ENTRYPOINT ["/app/ntfy-to-telegram"]
