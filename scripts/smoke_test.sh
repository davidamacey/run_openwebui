#!/bin/bash
# Smoke test for an OpenAI-compatible vLLM endpoint: model list, a chat call and, with an image
# file, a vision call. Set SMOKE_TOOLS=1 to add a tool-call check (off by default).
#
#   scripts/smoke_test.sh 8013 muse-glimmer [photo.jpg]
#   scripts/smoke_test.sh 8014 inkling-2-mini
set -e

port="${1:?usage: smoke_test.sh <port> <served-model-name> [image-file]}"
model="${2:?usage: smoke_test.sh <port> <served-model-name> [image-file]}"
image="${3:-}"
base="http://127.0.0.1:$port"

for tool in curl jq base64; do
  command -v "$tool" >/dev/null || { echo "$tool missing" >&2; exit 1; }
done

chat() { # json body
  curl -sf --max-time 600 "$base/v1/chat/completions" -H 'Content-Type: application/json' -d "$1"
}

echo "== models"
curl -sf --max-time 10 "$base/v1/models" | jq -r '.data[].id'

echo "== chat"
chat "$(jq -n --arg m "$model" '{model:$m,max_tokens:1024,messages:[{role:"user",content:"Reply with the single word: ready"}]}')" |
  jq '{content: .choices[0].message.content, reasoning: (.choices[0].message.reasoning // .choices[0].message.reasoning_content // null), usage}'

if [[ "${SMOKE_TOOLS:-0}" == "1" ]]; then
  echo "== tool call"
  chat "$(jq -n --arg m "$model" '{model:$m,max_tokens:2048,messages:[{role:"user",content:"What is the weather in Boston? Use the tool."}],tools:[{type:"function",function:{name:"get_weather",description:"Get weather for a city",parameters:{type:"object",properties:{city:{type:"string"}},required:["city"]}}}]}')" |
    jq '.choices[0].message.tool_calls'
fi

if [[ -n "$image" ]]; then
  echo "== vision ($image)"
  mime="image/jpeg"
  [[ "$image" == *.png ]] && mime="image/png"
  b64="$(base64 -w0 "$image")"
  jq -n --arg m "$model" --arg url "data:$mime;base64,$b64" \
    '{model:$m,max_tokens:2048,messages:[{role:"user",content:[{type:"text",text:"Describe this image in two sentences."},{type:"image_url",image_url:{url:$url}}]}]}' |
    curl -sf --max-time 600 "$base/v1/chat/completions" -H 'Content-Type: application/json' -d @- |
    jq '.choices[0].message.content'
fi
