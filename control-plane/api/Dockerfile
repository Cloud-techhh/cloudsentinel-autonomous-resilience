FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 CLOUDSENTINEL_DATABASE=/data/cloudsentinel.db

WORKDIR /app

RUN addgroup --system app && adduser --system --ingroup app app

COPY app/test-workload/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && python -m pip uninstall -y pip

COPY control-plane /app/control_plane

RUN mkdir -p /data && chown -R app:app /data

USER app

EXPOSE 8080

CMD ["uvicorn", "control_plane.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
