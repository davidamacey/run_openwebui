# syntax=docker/dockerfile:1
# Hearth Build sandbox: Open Terminal (MIT, https://github.com/open-webui/open-terminal) + OpenCode + the owner's kit.
# Built by `scripts/hearth.sh build-sandbox build`, which first exports the kit into std/ (scripts/hearth_build_std.sh).

# The kit must hold no secrets before it goes into an image; the build fails here if gitleaks finds one.
FROM zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS kit
COPY std /std
RUN gitleaks dir /std --no-banner --redact

FROM ghcr.io/open-webui/open-terminal:0.19.4@sha256:348666ae902584b3945156006965034d5e9007548d9f252a53c587c0a316457b
ARG OPENCODE_VERSION=2.6.6

USER root
# The image's server python carries a file capability (setgid, for its multi-user mode): with `cap_drop: ALL` the kernel
# refuses to execute such a file. The image user also has passwordless sudo, which this sandbox must not have.
RUN setcap -r /usr/local/bin/python3-ot \
    && sed -i '/^user ALL=(ALL) NOPASSWD:ALL$/d' /etc/sudoers \
    && ! grep -rhE '^[^#]*NOPASSWD' /etc/sudoers /etc/sudoers.d
# https://opencode.ai/v2/docs: the npm package is @opencode/cli (the version on the host, checked by the last command)
RUN npm install --global --prefix /usr/local "@opencode/cli@${OPENCODE_VERSION}" \
    && npm cache clean --force \
    && opencode --version | grep -F "${OPENCODE_VERSION}"
# The tools a new project's hooks and checks call (ruff matches the kit's hook revision).
RUN pip install --no-cache-dir ruff==0.17.6 mypy==2.5.0 pytest==9.2.0 pre-commit==4.7.0

COPY gitconfig /etc/gitconfig
COPY --from=kit /std /opt/std
COPY AGENTS.global.md /opt/std/AGENTS.global.md
COPY --chmod=755 bin/ /usr/local/bin/
COPY template/ /usr/local/share/hearth/template/

USER user
