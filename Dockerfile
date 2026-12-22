FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 nftables wireguard-tools util-linux dnsmasq-base openssl iputils-ping \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir Flask==3.1.3 gunicorn==23.0.0
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir dnspython==2.8.0 maxminddb==2.8.2
# Bundle a local DB-IP snapshot. No remote requests when inspecting connections.
ARG GEO_MONTH=2026-12
ARG GEO_SHA256=dc396b232a99182db699de768ac8348556b8c6a4c7c5b2bd50620c521560a9dd
RUN python -c "import gzip,urllib.request,shutil; f=urllib.request.urlopen('https://download.db-ip.com/free/dbip-city-lite-${GEO_MONTH}.mmdb.gz',timeout=120); shutil.copyfileobj(gzip.GzipFile(fileobj=f),open('city.mmdb','wb'))" \
 && echo "$GEO_SHA256  city.mmdb" | sha256sum -c -
COPY *.py ./
# The isolated LAN relay runs as uid 65534, even with a private build directory.
RUN chmod 0644 /app/lan_relay.py
COPY web ./web
CMD ["python","server.py"]
