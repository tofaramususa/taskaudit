FROM python:3.12-slim
RUN apt-get update && apt-get install -y git && \
    git clone https://github.com/example/stats-lib /src
WORKDIR /app
COPY app/ /app/
COPY solution/solve.sh /opt/solve.sh
