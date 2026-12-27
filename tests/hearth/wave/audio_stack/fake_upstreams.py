"""Stand-in for the chat model, the Hearth gateway, OpenSpeakers and OpenAudio in the audio playback test.

Standard library only; it runs in a plain python container. The chat model asks for one tool, chosen by a word in the
person's message, then says "Done.".
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIXTURES = Path("/fixtures")
JOB_ID = "11111111-1111-1111-1111-111111111111"
OUTPUT_ID = "22222222-2222-2222-2222-222222222222"
SECONDS = 2.133

CALLS = {
    "speak": ("generate_speech", {"text": "Hello family", "voice": "af_heart"}),
    "conversation": (
        "generate_conversation",
        {
            "turns": [{"speaker": "Anna", "text": "Hello."}],
            "voices": {"Anna": "af_heart"},
        },
    ),
}

GET_ANSWERS = {
    "/v1/models": {
        "object": "list",
        "data": [{"id": "fake-chat", "object": "model", "owned_by": "test"}],
    },
    "/v1/hearth/status": {
        "models": [
            {
                "id": "kokoro",
                "name": "Kokoro",
                "kind": "speech",
                "state": "ready",
                "available": True,
                "capabilities": [],
            }
        ]
    },
    "/api/voices": {"voices": []},
    "/api/voices/builtin/kokoro": [
        {"id": "af_heart", "name": "Heart", "gender": "female", "language": "en"}
    ],
    f"/api/tts/jobs/{JOB_ID}": {
        "id": JOB_ID,
        "status": "complete",
        "duration_seconds": SECONDS,
    },
}


def _text_of(message):
    content = message.get("content") or ""
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) for part in content)
    return str(content)


def _reply(body):
    """(content, tool calls) of the stand-in chat model."""
    last = body["messages"][-1]
    if body.get("tools") and last.get("role") == "user":
        words = _text_of(last).lower()
        wanted = list(CALLS) if "both" in words else [w for w in CALLS if w in words]
        calls = [
            {
                "index": index,
                "id": f"call_{word}",
                "type": "function",
                "function": {
                    "name": CALLS[word][0],
                    "arguments": json.dumps(CALLS[word][1]),
                },
            }
            for index, word in enumerate(wanted)
        ]
        if calls:
            return "", calls
    return "Done.", []


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, content_type, data, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, payload, status=200):
        self._send(status, "application/json", json.dumps(payload).encode())

    def _audio(self):
        data = (FIXTURES / "tone.mp3").read_bytes()
        self._send(200, "audio/mpeg", data, [("X-Audio-Seconds", str(SECONDS))])

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == f"/api/tts/jobs/{JOB_ID}/audio":
            self._audio()
        elif path in GET_ANSWERS:
            self._json(GET_ANSWERS[path])
        else:
            self._json({"detail": "not found"}, 404)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/v1/audio/speech":
            self._audio()
        elif self.path == "/api/tts/script":
            self._json({"job_id": JOB_ID, "status": "pending"}, 202)
        elif self.path == "/v1/chat/completions":
            self._chat(json.loads(raw))
        else:
            self._json({"detail": "not found"}, 404)

    def _chat(self, body):
        content, calls = _reply(body)
        finish = "tool_calls" if calls else "stop"
        message = {"role": "assistant", "content": content}
        if calls:
            message["tool_calls"] = calls
        base = {"id": "chatcmpl-test", "created": 0, "model": "fake-chat"}
        if not body.get("stream"):
            choice = {"index": 0, "message": message, "finish_reason": finish}
            self._json({**base, "object": "chat.completion", "choices": [choice]})
            return
        chunks = [
            {"index": 0, "delta": message, "finish_reason": None},
            {"index": 0, "delta": {}, "finish_reason": finish},
        ]
        events = "".join(
            f"data: {json.dumps({**base, 'object': 'chat.completion.chunk', 'choices': [c]})}\n\n"
            for c in chunks
        )
        self._send(200, "text/event-stream", (events + "data: [DONE]\n\n").encode())


if __name__ == "__main__":
    ThreadingHTTPServer(
        ("0.0.0.0", 9000), Handler
    ).serve_forever()  # inside the test's own network
