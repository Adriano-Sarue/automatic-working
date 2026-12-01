FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 APP_MODE=saas PORT=8000 AUTOSOLVER_DATA=/data TRUST_PROXY=1
WORKDIR /app
COPY requirements.txt requirements-ocr.txt ./
RUN pip install -r requirements.txt gunicorn && (pip install -r requirements-ocr.txt || echo 'OCR opcional não instalado')
COPY . .
RUN useradd -m appuser && mkdir -p /data && chown -R appuser /data /app
USER appuser
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/health')" || exit 1
# 1 processo + várias threads: as tarefas de fundo (pausar/retomar) vivem na memória do processo
CMD ["sh", "-c", "exec gunicorn -w 1 --threads 24 --timeout 180 -b 0.0.0.0:${PORT} 'app.server:create_app()'"]
