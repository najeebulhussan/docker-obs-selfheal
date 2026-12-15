FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY selfheal/*.py ./selfheal/
COPY selfheal/web/ ./selfheal/web/
USER 10002:10002
CMD ["python", "-m", "selfheal.listener"]
