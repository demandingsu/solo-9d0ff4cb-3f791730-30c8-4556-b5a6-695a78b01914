FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    KEYMAP_DATA=/app/data/keymaps.json

WORKDIR /app

# 先装依赖（利用 Docker 层缓存）
COPY requirements.txt .
RUN pip install -r requirements.txt

# 复制应用代码与随仓示例键表
COPY app ./app
COPY data ./data

RUN mkdir -p /app/data

EXPOSE 8000

# 容器健康检查：依赖标准库 urllib，无需在镜像内安装 curl
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).status == 200 else 1)"

# 磁盘即数据源（每次请求读文件），多 worker 也不会有进程内缓存不一致
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--access-logfile", "-", "--error-logfile", "-", "app.server:app"]
