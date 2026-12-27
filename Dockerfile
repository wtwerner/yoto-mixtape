FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0 PORT=8787 DATA_DIR=/data
COPY app /app
RUN useradd --uid 1000 --no-create-home mixtape && mkdir /data && chown mixtape /data
USER mixtape
VOLUME /data
EXPOSE 8787
# Unraid shows these on its Docker page
LABEL net.unraid.docker.icon="http://127.0.0.1:8787/logo.png" net.unraid.docker.webui="http://[IP]:[PORT:8787]/"
HEALTHCHECK --interval=60s --timeout=5s CMD ["python", "-c", "import os, urllib.request as u; u.urlopen('http://127.0.0.1:%s/healthz' % os.environ['PORT'], timeout=4)"]
CMD ["python", "/app/mixtape.py"]
