ARG FROM_IMAGE=python:3.12-slim
FROM ${FROM_IMAGE}
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
CMD ["{{name}}-job"]
