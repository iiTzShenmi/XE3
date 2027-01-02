"""Web service for XE3: signed E3 file links for Discord, and a health check.

Moved from the LINE adapter when LINE support was removed; apps/web/main.py still serves it.
"""

import logging

import requests
from flask import Flask, Response

from agent.core.config import auto_reload_enabled, port
from agent.features.e3.data.file_proxy import FileProxyError, FileProxySessionExpired, attachment_content_disposition, prepare_proxy_download


app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _render_proxy_error_page(title, message, suggestion=""):
    extra = f"<p>{suggestion}</p>" if suggestion else ""
    return f"""<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <style>
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      background: linear-gradient(180deg, #f8fafc 0%, #e2e8f0 100%);
      color: #0f172a;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }}
    .card {{
      max-width: 560px;
      width: 100%;
      background: #ffffff;
      border-radius: 18px;
      box-shadow: 0 20px 40px rgba(15, 23, 42, 0.12);
      padding: 28px;
    }}
    h1 {{
      margin: 0 0 12px;
      font-size: 24px;
    }}
    p {{
      line-height: 1.6;
      margin: 0 0 10px;
      color: #334155;
    }}
    .hint {{
      margin-top: 18px;
      padding: 14px 16px;
      border-radius: 12px;
      background: #eff6ff;
      color: #1d4ed8;
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{title}</h1>
    <p>{message}</p>
    {extra}
  </div>
</body>
</html>"""


@app.route("/healthz", methods=["GET"])
def healthz():
    return "ok", 200


@app.route("/e3/file/<token>", methods=["GET"])
def e3_file_proxy(token):
    try:
        download = prepare_proxy_download(token)
    except FileProxySessionExpired as exc:
        return (
            _render_proxy_error_page(exc.title, exc.message, "請回到 Discord 用 `/e3 login` 重新登入，再重新點一次檔案。"),
            exc.status_code,
            {"Content-Type": "text/html; charset=utf-8"},
        )
    except FileProxyError as exc:
        return (
            _render_proxy_error_page(exc.title, exc.message),
            exc.status_code,
            {"Content-Type": "text/html; charset=utf-8"},
        )
    except (requests.RequestException, OSError) as exc:
        logger.error("e3_file_proxy_request_failed type=%s", type(exc).__name__)
        return (
            _render_proxy_error_page("E3 下載失敗", "伺服器目前無法從 E3 取得檔案，請稍後再試。"),
            502,
            {"Content-Type": "text/html; charset=utf-8"},
        )

    upstream = download["response"]

    def generate():
        try:
            for chunk in upstream.iter_content(chunk_size=65536):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    response = Response(generate(), content_type=download["content_type"])
    response.headers["Content-Disposition"] = attachment_content_disposition(download["filename"])
    content_length = upstream.headers.get("Content-Length")
    if content_length:
        response.headers["Content-Length"] = content_length
    return response


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=port(), threaded=True, use_reloader=auto_reload_enabled())
