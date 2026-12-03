import os
import time
import threading

from flask import Flask, request, Response, abort

app = Flask(__name__)

PUSH_TOKEN = "f07ca548e961d3b2"   # 只用于手机推送，不影响观看

_lock = threading.Lock()
_state = {"frame": None, "ts": 0.0, "last_view": 0.0}


@app.route("/push", methods=["POST"])
def push():
    if request.args.get("token") != PUSH_TOKEN:
        abort(403)
    data = request.get_data(cache=False)
    if not data or len(data) > 2_000_000:
        abort(400)
    now = time.time()
    with _lock:
        _state["frame"] = data
        _state["ts"] = now
        active = (now - _state["last_view"]) < 6.0
    return "1" if active else "0"


@app.route("/frame")
def frame():
    with _lock:
        _state["last_view"] = time.time()
        f = _state["frame"]
    if not f:
        return Response(b"", status=404)
    return Response(f, mimetype="image/jpeg",
                    headers={"Cache-Control": "no-store, max-age=0"})


@app.route("/")
def index():
    with _lock:
        _state["last_view"] = time.time()
    html = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Camera</title>
<style>html,body{margin:0;height:100%;background:#000}img{width:100%;height:100%;object-fit:contain;display:block}</style>
</head><body>
<img id="v" src="/frame?t=0">
<script>
var v=document.getElementById('v');
setInterval(function(){v.src='/frame?t='+Date.now();},300);
</script></body></html>"""
    return Response(html, mimetype="text/html; charset=utf-8")


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/status")
def status():
    with _lock:
        age = (time.time() - _state["ts"]) if _state["ts"] else -1
        return {"has_frame": _state["frame"] is not None, "age": round(age, 1)}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=port, threads=8)
    except ImportError:
        app.run(host="0.0.0.0", port=port, threaded=True)
