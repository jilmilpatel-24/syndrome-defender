# Hugging Face Space (Docker SDK): one container serves the API and the WebGL game.
FROM python:3.12-slim

RUN useradd -m -u 1000 user
WORKDIR /app

COPY --chown=user backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user backend/syndrome_defender ./syndrome_defender
COPY --chown=user backend/webgl ./webgl

USER user
ENV WEBGL_DIR=/app/webgl
EXPOSE 7860
CMD ["uvicorn", "syndrome_defender.server:app", "--host", "0.0.0.0", "--port", "7860"]
