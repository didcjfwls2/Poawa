FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
COPY requirements.txt ./
RUN python -m pip install --only-binary=:all: --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY fonts/*.otf fonts/OFL.txt ./fonts/
COPY src/*.py ./src/
COPY src/checks/*.py ./src/checks/
USER 10001:10001
RUN python src/cloud.py --check
CMD ["python", "src/cloud.py"]
