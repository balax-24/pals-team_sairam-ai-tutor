FROM rust:1-bookworm AS builder
RUN apt-get update && apt-get install -y protobuf-compiler && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY contracts ./contracts
COPY services/knowledge-engine-rs ./services/knowledge-engine-rs
WORKDIR /workspace/services/knowledge-engine-rs
RUN cargo build --release

FROM debian:bookworm-slim
COPY --from=builder /workspace/services/knowledge-engine-rs/target/release/knowledge-engine-rs /usr/local/bin/knowledge-engine-rs
EXPOSE 50051 8011
CMD ["knowledge-engine-rs"]
