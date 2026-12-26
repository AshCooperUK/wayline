# syntax=docker/dockerfile:1
FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 nftables wireguard-tools util-linux dnsmasq-base openssl iputils-ping \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir Flask==3.1.3 gunicorn==23.0.0
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir dnspython==2.8.0 maxminddb==2.8.2
# Bundle a local DB-IP snapshot. No remote requests when inspecting connections.
# DB-IP City Lite 2026-12 via the dbip-city-lite mirror. Read only the data file.
ARG GEO_PACKAGE=1.0.20
ARG GEO_PACKAGE_SHA256=7bf4b7177918c64013b2ef0fdf9e7c3b3dfdd6b0dcb0151f3cf4aa2d7e360522
ARG GEO_SHA256=dc396b232a99182db699de768ac8348556b8c6a4c7c5b2bd50620c521560a9dd
RUN python - <<'PY'
import gzip, hashlib, os, shutil, tarfile, tempfile, urllib.request
url = "https://registry.npmjs.org/dbip-city-lite/-/dbip-city-lite-" + os.environ["GEO_PACKAGE"] + ".tgz"
with tempfile.TemporaryFile() as archive:
    with urllib.request.urlopen(url, timeout=120) as source:
        shutil.copyfileobj(source, archive)
    archive.seek(0)
    if hashlib.file_digest(archive, "sha256").hexdigest() != os.environ["GEO_PACKAGE_SHA256"]:
        raise ValueError("Unexpected DB-IP package digest")
    archive.seek(0)
    with tarfile.open(fileobj=archive, mode="r:gz") as package:
        with gzip.GzipFile(fileobj=package.extractfile("package/dbip-city-lite.mmdb.gz")) as data, open("city.mmdb", "wb") as out:
            shutil.copyfileobj(data, out)
with open("city.mmdb", "rb") as db:
    if hashlib.file_digest(db, "sha256").hexdigest() != os.environ["GEO_SHA256"]:
        raise ValueError("Unexpected DB-IP City Lite database digest")
PY
COPY *.py ./
# The isolated LAN relay runs as uid 65534, even with a private build directory.
RUN chmod 0644 /app/lan_relay.py
COPY web ./web
CMD ["python","server.py"]
