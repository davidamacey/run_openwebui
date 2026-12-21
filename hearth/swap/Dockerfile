# llama-swap v285 (MIT) with the Docker CLI: starts and stops one vLLM-Omni container per model through the host's Docker socket.
# The release tarball is pinned by checksum (llama-swap_285_checksums.txt of the v285 release).
# Base: the gateway's pinned python:3.12-slim (glibc), so hearth-model-run (Python) and the gpu-lease tool can run,
# and nvidia-smi works when compose/hearth-gpu-lease.yaml gives the container the NVIDIA utility capability.
# The Docker CLI and llama-swap are static Go binaries (checked with `file` on the v285 image layers).
FROM docker:29.9.3-cli@sha256:2357639ad1ea7d0194134bf3292622fd4e562483966ed674e5d7c945b5f3b28d AS docker-cli

FROM python:3.12-slim@sha256:4840d514c583a4d3d8cad3940e68dee6f0f6f3635c12fcd0a3d74c21a5b93a54

COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
ADD --checksum=sha256:2706b7be93cc235a2e78a166cef401bc019b1f8fd41d231e41fbd013acf2a38f \
    https://github.com/mostlygeek/llama-swap/releases/download/v285/llama-swap_285_linux_amd64.tar.gz /tmp/llama-swap.tar.gz
COPY --chmod=755 hearth_model_run.py /usr/local/bin/hearth-model-run

# The Docker socket is owned by the host's docker group; compose adds that group id with group_add.
RUN tar -xzf /tmp/llama-swap.tar.gz -C /usr/local/bin llama-swap \
    && rm /tmp/llama-swap.tar.gz \
    && useradd --uid 10002 --no-create-home --shell /usr/sbin/nologin swap

USER swap
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4)"]
ENTRYPOINT ["llama-swap"]
CMD ["-config", "/etc/hearth/llama-swap.yaml", "-listen", "0.0.0.0:8080", "-watch-config"]
