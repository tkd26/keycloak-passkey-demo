FROM python:3.13-alpine

WORKDIR /srv
COPY app.py ./
COPY static ./static

USER nobody
EXPOSE 8000
CMD ["python", "-u", "app.py"]
