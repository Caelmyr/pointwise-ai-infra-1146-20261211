FROM python:3.11-slim
WORKDIR /work
ENV PYTHONPATH=/work/src PYTHONDONTWRITEBYTECODE=1
COPY . .
CMD ["python3", "-m", "cuespool", "--journal", "/spool/show.json", "serve", "--host", "0.0.0.0"]
