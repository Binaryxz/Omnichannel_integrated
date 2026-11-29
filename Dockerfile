FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
# Só o que não é segredo vai para a imagem. config/ (profiles.yaml, mailboxes.csv) e .env entram
# pelo docker-compose como volume/arquivo do servidor, nunca dentro da imagem.
COPY prompts ./prompts
ENV DATABASE_PATH=/data/omnichannel.db PROFILES_FILE=/app/config/profiles.yaml \
    EMAIL_MAILBOXES_FILE=/app/config/mailboxes.csv
VOLUME ["/data"]
EXPOSE 8090
CMD ["omnichannel", "serve", "--port", "8090"]
