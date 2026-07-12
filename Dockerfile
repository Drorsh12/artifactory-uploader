FROM registry.access.redhat.com/ubi8/ubi-minimal

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN microdnf install -y python3 python3-pip nodejs npm shadow-utils && microdnf clean all

COPY requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home --shell /sbin/nologin --gid 0 appuser && \
    chgrp -R 0 /app && \
    chmod -R g=u /app

USER appuser

CMD ["python3", "artifactory_script.py"]
