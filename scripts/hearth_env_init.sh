#!/bin/bash
# Add the Hearth settings that are missing from .env, generating the secrets. Nothing is printed except the names of the keys it added.
#
#   scripts/hearth_env_init.sh <lan-address> [admin-email]
#
# Keys that already have a value are never changed; a placeholder left from an older .env.example counts as empty. The admin
# password and the keys are random and stay only in .env (git-ignored); read the admin password from there when you first
# sign in. Keys only you know are named at the end. Run it yourself: nobody else needs to see these values.
set -euo pipefail

cd "$(dirname "$0")/.."

addr="${1:?usage: hearth_env_init.sh <lan-address> [admin-email]}"
email="${2:-admin@hearth.local}" # public-scan: ok (a placeholder, not a real address)
touch .env
chmod 600 .env
sed -i -E 's/^([A-Z][A-Z0-9_]*)=(change_me[a-z_]*|your_[a-z_]+_here)$/\1=/' .env

# A key counts as set only when it has a value: `KEY=` (empty) is filled in place, a missing key is appended.
has_value() { grep -q "^$1=." .env; }
is_empty() { grep -q "^$1=$" .env; }
add() {
    if has_value "$1"; then
        return 0
    fi
    if is_empty "$1"; then
        sed -i "s|^$1=\$|$1=$2|" .env
    else
        printf '%s=%s\n' "$1" "$2" >> .env
    fi
    echo "set $1"
}

add WEBUI_SECRET_KEY "$(openssl rand -hex 32)"
add WEBUI_ADMIN_EMAIL "$email"
add WEBUI_ADMIN_PASSWORD "$(openssl rand -base64 18 | tr -d '/+=')"
add WEBUI_ADMIN_NAME "Hearth Admin"
add HEARTH_API_KEY "$(openssl rand -hex 24)"
add HEARTH_BUILD_KEY "$(openssl rand -hex 24)" # the build sandbox's own key, never HEARTH_API_KEY
add HEARTH_BIND_ADDR "$addr"
add HEARTH_PORT "8010"
add HEARTH_PUBLIC_URL "http://$addr:8010"
add HEARTH_PROFILE "one-card"
add HEARTH_DATA "/mnt/nas/apps/hearth"
add HEARTH_MODELS_ROOT "/mnt/nas/ai/models"
add HEARTH_CACHE_ROOT "/mnt/nas/apps/hearth/cache"
add DOCKER_GID "$(getent group docker | cut -d: -f3)"

has_value HUGGING_TOKEN || echo "fill in yourself: HUGGING_TOKEN (Hugging Face read token, only for gated models such as Gemma)"
