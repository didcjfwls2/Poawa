FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
# Source code, checks, dependencies list and licensed Korean fonts travel together.
ADD app.tar.gz /app/
RUN python -m pip install --only-binary=:all: --no-cache-dir --disable-pip-version-check -r requirements.txt
USER 10001:10001
RUN python src/cloud.py --check
CMD ["python", "src/cloud.py"]
