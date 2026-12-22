FROM python:3.13-slim
WORKDIR /lab
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA=/data
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY config config
COPY src src
CMD ["python","-m","src.coordinator.router"]
