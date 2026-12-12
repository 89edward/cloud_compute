"""AWS 없이 화면과 API를 끝에서 끝까지 돌려 보는 개발용 서버.

    python scripts/local_dev.py          # http://localhost:5174

진짜 Lambda 핸들러(src/generate_folder, src/get_folder)를 그대로 호출하고,
DynamoDB · S3 · Secrets Manager 자리에는 tests/conftest.py 의 메모리 가짜를 끼웁니다.
서명 URL은 이 서버의 /_objects/... 주소로 흉내 내고, 그 주소로 실제 ZIP을 내려줍니다.

모델 호출:
  * 기본값은 호출하지 않고 바로 기본 폴더(fallback)를 만듭니다. 키가 없어도 됩니다.
  * `--fake-ai` 를 주면 테스트용 고정 JSON 응답을 쓴 AI 경로(mode=ai)로 돕니다.
  * `ANTHROPIC_API_KEY` 를 환경변수에 넣고 `--real-ai` 를 주면 실제로 호출합니다.

개발·시연 전용입니다. 저장은 모두 메모리에 있으므로 서버를 끄면 사라집니다.
pytest 가 설치돼 있어야 합니다 (가짜 클라이언트를 tests/conftest.py 에서 가져옵니다).
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src" / "layers" / "common"))

HOST = "127.0.0.1"


class _Context:
    def get_remaining_time_in_millis(self) -> int:
        return 40000


def build(port: int, ai_mode: str):
    import conftest  # tests/conftest.py - 메모리 가짜 모음

    origin = f"http://localhost:{port}"
    for key, value in conftest.ENV.items():
        import os

        os.environ.setdefault(key, value)
    import os

    os.environ["ALLOWED_ORIGINS"] = origin
    os.environ["FORCE_MODEL_ERROR"] = ""

    from agentfolder import ai, config, objects, store
    from agentfolder import queue as queue_module

    table = conftest.FakeTable()
    s3 = conftest.FakeS3()

    # 서명 URL을 이 서버 주소로 흉내 낸다.
    def presign(operation, *, Params, ExpiresIn):
        s3.signatures += 1
        query = urllib.parse.urlencode(
            {"X-Amz-Expires": ExpiresIn, "X-Amz-Signature": f"local{s3.signatures}"}
        )
        return f"{origin}/_objects/{Params['Key']}?{query}"

    s3.generate_presigned_url = presign  # type: ignore[method-assign]

    # 참고 자료 업로드 주소도 이 서버로 돌린다 (X-5). 배포에서는 S3 가 직접 받는다.
    def presign_post(*, Bucket, Key, Fields, Conditions, ExpiresIn):
        s3.posts = getattr(s3, "posts", 0) + 1
        return {
            "url": f"{origin}/_uploads",
            "fields": {**Fields, "policy": f"local{s3.posts}"},
        }

    s3.generate_presigned_post = presign_post  # type: ignore[method-assign]

    generate_app = conftest.load_handler("generate_folder_app", "src/generate_folder/app.py")
    get_app = conftest.load_handler("get_folder_app", "src/get_folder/app.py")
    build_app = conftest.load_handler("build_folder_app", "src/build_folder/app.py")
    cfg = config.load()

    for module in (generate_app, get_app, build_app):
        deps = module._Deps()
        deps.cfg = cfg
        deps._store = store.RequestStore(cfg, table=table)
        deps._objects = objects.ObjectStore(cfg, client=s3)
        module._DEPS = deps

    if ai_mode == "real":
        build_app._DEPS._model = ai.ModelClient(cfg, secrets_client=_EnvSecrets())
    elif ai_mode == "fake":
        client = conftest.FakeAnthropic([])
        client.behaviours = []  # 비면 항상 "ok" 응답
        build_app._DEPS._model = ai.ModelClient(
            cfg, secrets_client=conftest.FakeSecrets(), client_factory=lambda *_: client
        )
    else:
        build_app._DEPS._model = _AlwaysFails()

    # 접수가 대기열에 넣으면 그 자리에서 제작까지 돌린다. 로컬에는 SQS 가 없으므로
    # 가짜 대기열을 두고, 접수가 끝나는 즉시 제작 핸들러를 부른다.
    queue = conftest.FakeQueue()
    generate_app._DEPS._queue = queue_module.BuildQueue(cfg, client=queue)
    generate_app.build_app = build_app
    generate_app.queue = queue

    return generate_app, get_app, s3, table


class _EnvSecrets:
    def get_secret_value(self, *, SecretId: str):
        import os

        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY 가 설정돼 있지 않습니다.")
        return {"SecretString": json.dumps({"ANTHROPIC_API_KEY": key})}


class _AlwaysFails:
    """모델을 부르지 않고 바로 기본 폴더로 떨어뜨린다."""

    def generate(self, survey, *, remaining_ms):
        from agentfolder import errors

        raise errors.ModelError("local dev: 모델을 호출하지 않습니다", error_class="model_config")


ROUTES = (
    ("POST", re.compile(r"^/api/uploads$"), "uploads"),
    ("POST", re.compile(r"^/api/folders$"), "create"),
    ("POST", re.compile(r"^/api/folders/(?P<requestId>[^/]+)/regenerate$"), "regenerate"),
    ("GET", re.compile(r"^/api/folders/(?P<requestId>[^/]+)$"), "get"),
)


def make_handler(generate_app, get_app, s3, port: int):
    web_dir = ROOT / "web"
    origin = f"http://localhost:{port}"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "agent-folder-local"

        def log_message(self, fmt: str, *args) -> None:
            sys.stderr.write("  %s\n" % (fmt % args))

        # -- helpers

        def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _event(self, method: str, path: str, params: dict, query: dict, body: str):
            return {
                "version": "2.0",
                "routeKey": f"{method} {path}",
                "rawPath": path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "pathParameters": params,
                "queryStringParameters": {k: v[0] for k, v in query.items()} or None,
                "requestContext": {"http": {"method": method, "path": path}},
                "body": body,
                "isBase64Encoded": False,
            }

        def _invoke(self, method: str):
            parsed = urllib.parse.urlparse(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8") if length else ""

            for route_method, pattern, kind in ROUTES:
                match = pattern.match(parsed.path)
                if not match or route_method != method:
                    continue
                event = self._event(method, parsed.path, match.groupdict(), query, body)
                module = get_app if kind == "get" else generate_app
                result = module.lambda_handler(event, _Context())
                if module is generate_app:
                    # 접수가 끝났으면 제작까지 이어서 돌린다 (배포에서는 SQS 가 한다).
                    for message in generate_app.queue.pop_all():
                        try:
                            generate_app.build_app.lambda_handler(
                                {
                                    "Records": [
                                        {
                                            "messageId": "local",
                                            "body": json.dumps(message, ensure_ascii=False),
                                            "attributes": {"ApproximateReceiveCount": "1"},
                                        }
                                    ]
                                },
                                _Context(),
                            )
                        except Exception as exc:  # noqa: BLE001
                            print(f"[local] 제작 실패: {exc}")
                headers = {k: v for k, v in result.get("headers", {}).items() if k != "Content-Type"}
                headers.setdefault("Access-Control-Allow-Origin", origin)
                self._send(
                    result["statusCode"],
                    result["body"].encode("utf-8"),
                    "application/json; charset=utf-8",
                    headers,
                )
                return True
            return False

        # -- verbs

        def do_OPTIONS(self):  # noqa: N802
            self._send(
                204,
                b"",
                "text/plain",
                {
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Headers": "Content-Type,Authorization",
                    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
                },
            )

        def do_POST(self):  # noqa: N802
            if urllib.parse.urlparse(self.path).path == "/_uploads":
                self._take_upload()
                return
            if not self._invoke("POST"):
                self._send(404, b'{"error":"no route"}', "application/json")

        def _take_upload(self):
            """브라우저가 S3 로 바로 올리는 것을 흉내 낸다 (X-5).

            배포에서는 이 요청이 S3 로 바로 갑니다. 로컬에는 S3 가 없으므로
            여기서 받아 가짜 S3 에 넣습니다. multipart 는 필요한 두 조각
            (`key` 와 `file`)만 꺼냅니다.
            """
            kind = self.headers.get("Content-Type") or ""
            marker = "boundary="
            if marker not in kind:
                self._send(400, b'{"error":"not multipart"}', "application/json")
                return
            boundary = kind.split(marker, 1)[1].strip().strip('"').encode("utf-8")
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))

            key = None
            blob = None
            for part in body.split(b"--" + boundary):
                head, _, data = part.partition(b"\r\n\r\n")
                if not data:
                    continue
                data = data.rsplit(b"\r\n", 1)[0]
                head_text = head.decode("utf-8", "replace")
                if 'name="key"' in head_text:
                    key = data.decode("utf-8")
                elif 'name="file"' in head_text:
                    blob = data

            if not key or blob is None:
                self._send(400, b'{"error":"no file"}', "application/json")
                return
            s3.objects[key] = blob
            print(f"[local] 업로드 {key} ({len(blob)} 바이트)")
            self._send(204, b"", "text/plain", {"Access-Control-Allow-Origin": origin})

        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)

            if parsed.path.startswith("/_objects/"):
                key = urllib.parse.unquote(parsed.path[len("/_objects/") :])
                data = s3.objects.get(key)
                if data is None:
                    self._send(404, b"not found", "text/plain")
                    return
                name = key.replace("/", "-")
                self._send(
                    200, data, "application/zip", {"Content-Disposition": f'attachment; filename="{name}"'}
                )
                return

            if self._invoke("GET"):
                return

            # 정적 파일. config.js 만 이 서버의 API 주소로 바꿔 내려준다.
            relative = parsed.path.lstrip("/") or "index.html"
            if relative == "config.js":
                body = f'window.APP_CONFIG = {{ apiBaseUrl: "{origin}/api" }};\n'.encode("utf-8")
                self._send(200, body, "application/javascript; charset=utf-8")
                return
            target = (web_dir / relative).resolve()
            # /workspace 처럼 끝에 파일 이름이 없으면 index.html 을 붙인다.
            # 배포에서는 CloudFront 함수(WebIndexFunction)가 같은 일을 한다.
            if target.is_dir():
                target = (target / "index.html").resolve()
            if not str(target).startswith(str(web_dir.resolve())) or not target.is_file():
                self._send(404, b"not found", "text/plain")
                return
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type.endswith("javascript"):
                content_type += "; charset=utf-8"
            # 받은 폴더의 브릿지가 내보내는 껍데기 페이지가 /workspace/ 를 fetch 로
            # 받아 간다. 배포에서는 CloudFront 의 CorsConfig 가 이 머리글을 붙인다.
            self._send(200, target.read_bytes(), content_type, {"Access-Control-Allow-Origin": "*"})

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5174)
    parser.add_argument("--fake-ai", action="store_true", help="테스트용 고정 AI 응답을 쓴다")
    parser.add_argument("--real-ai", action="store_true", help="ANTHROPIC_API_KEY 로 실제 호출한다")
    args = parser.parse_args()

    ai_mode = "real" if args.real_ai else "fake" if args.fake_ai else "fallback"
    generate_app, get_app, s3, table = build(args.port, ai_mode)
    handler = make_handler(generate_app, get_app, s3, args.port)

    print(f"로컬 개발 서버: http://localhost:{args.port}  (AI 경로: {ai_mode})")
    print("메모리 저장이라 서버를 끄면 모든 요청 기록이 사라집니다. Ctrl+C 로 종료합니다.")
    server = ThreadingHTTPServer((HOST, args.port), handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
