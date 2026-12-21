FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 nftables wireguard-tools util-linux dnsmasq-base openssl iputils-ping \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir Flask==3.1.3 gunicorn==23.0.0
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir dnspython==2.8.0
COPY *.py ./
COPY web ./web
CMD ["python","server.py"]
