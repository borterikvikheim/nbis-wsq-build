# Pin the Debian base image used for the validated Linux build.
FROM debian:12-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c AS builder
RUN apt-get update && apt-get install -y --no-install-recommends build-essential unzip file ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /kit
COPY build-native.sh verify-wsq.sh ./
COPY source/nbis_v5_0_0.zip source/
RUN bash build-native.sh /out

FROM debian:12-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
COPY --from=builder /out /out
WORKDIR /out
