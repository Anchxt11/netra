FROM python:3.12-slim
# iproute2: gives each visitor an address of their own on the lab's internal network.
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 && rm -rf /var/lib/apt/lists/*
COPY visitors.py /app/visitors.py
CMD ["python", "-u", "/app/visitors.py"]
