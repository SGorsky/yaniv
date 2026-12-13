# The web version of the game. Render builds this image on its own servers whenever a change
# is pushed, so you only need Docker locally to try the image out before deploying:
#     docker build -t yaniv .
#     docker run -p 8000:8000 yaniv
FROM python:3.14-slim

# Show log lines straight away instead of holding them in a buffer.
ENV PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000"]
