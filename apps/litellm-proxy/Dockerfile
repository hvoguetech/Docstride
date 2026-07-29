# LiteLLM Proxy — the LLM spend/budget gateway (atlas #490/#491).
#
# Uses the `-database` image: it bundles the Prisma toolchain and provisions/maintains its own
# spend + virtual-key schema against DATABASE_URL on boot, so a single Railway service is
# self-contained (no separate migration job at our scale).
#
# Railway image gotcha (see the openfga service): a raw image can ignore startCommand, so we
# build from a Dockerfile and set CMD explicitly. The base image's ENTRYPOINT runs migrations
# then `litellm "$@"`, so CMD carries only the proxy args. Listens on 4000 (PORT var pins the
# Railway edge to the same port).
FROM ghcr.io/berriai/litellm-database:main-stable

COPY config.yaml /app/config.yaml

EXPOSE 4000

CMD ["--config", "/app/config.yaml", "--port", "4000", "--num_workers", "2"]
