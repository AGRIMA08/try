import urllib.error
import urllib.request
from fastapi import HTTPException, Request, Response


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


async def proxy_app_request(target_port: int, path: str, request: Request) -> Response:
    query = request.url.query
    dest_path = f"/{path}" if not path.startswith("/") else path
    url = f"http://127.0.0.1:{target_port}{dest_path}"
    if query:
        url += f"?{query}"

    body = await request.body()
    headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in {"host", "content-length", "connection"}
    }

    req = urllib.request.Request(
        url,
        data=body if body else None,
        headers=headers,
        method=request.method
    )

    try:
        with _DIRECT_OPENER.open(req, timeout=10) as resp:
            content = resp.read()
            content_type = resp.headers.get("content-type") or resp.headers.get("Content-Type") or "text/html; charset=utf-8"
            return Response(content=content, status_code=resp.status, media_type=content_type)
    except urllib.error.HTTPError as he:
        content = he.read()
        content_type = he.headers.get("content-type") or he.headers.get("Content-Type") or "text/html; charset=utf-8"
        return Response(content=content, status_code=he.code, media_type=content_type)
    except urllib.error.URLError as ue:
        raise HTTPException(status_code=502, detail=f"Cannot reach small software on port {target_port}: {ue.reason}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Proxy error: {str(e)}")
