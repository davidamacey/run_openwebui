# llama-swap v285 (MIT) with the Docker CLI: starts and stops one vLLM-Omni container per model through the host's Docker socket.
# The release tarball is pinned by checksum (llama-swap_285_checksums.txt of the v285 release).
FROM docker:29.9.3-cli@sha256:2357639ad1ea7d0194134bf3292622fd4e562483966ed674e5d7c945b5f3b28d

ADD --checksum=sha256:2706b7be93cc235a2e78a166cef401bc019b1f8fd41d231e41fbd013acf2a38f \
    https://github.com/mostlygeek/llama-swap/releases/download/v285/llama-swap_285_linux_amd64.tar.gz /tmp/llama-swap.tar.gz

# The Docker socket is owned by the host's docker group; compose adds that group id with group_add.
RUN tar -xzf /tmp/llama-swap.tar.gz -C /usr/local/bin llama-swap \
    && rm /tmp/llama-swap.tar.gz \
    && adduser -D -u 10002 swap

USER swap
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
    CMD wget -qO- http://127.0.0.1:8080/health > /dev/null || exit 1
ENTRYPOINT ["llama-swap"]
CMD ["-config", "/etc/hearth/llama-swap.yaml", "-listen", "0.0.0.0:8080", "-watch-config"]
