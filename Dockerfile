FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY config ./config
ENV DATABASE_PATH=/data/omnichannel.db PROFILES_FILE=/app/config/profiles.yaml
VOLUME ["/data"]
EXPOSE 8090
CMD ["omnichannel", "serve", "--port", "8090"]
