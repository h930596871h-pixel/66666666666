"""在线剪贴板：贴一段文字，生成一个链接分享给别人。

通用部署测试程序：单文件、只依赖 Flask，任何能跑 Python 的容器平台都能部署。
- 首页：新建分享、最近的分享列表
- /p/<code>：查看一条分享
- /raw/<code>：查看纯文本原文
- /health：平台健康检查用，必须返回 200
- /status：运行状态（主机名、内存、运行时间等）

数据存在内存里，重启就清空，只适合演示和临时分享。
启动：python app.py，监听 $PORT 环境变量（默认 5000）。
"""

import os
import platform
import random
import resource
import socket
import string
import sys
import time

from flask import Flask, abort, jsonify, redirect, render_template_string, request, url_for

app = Flask(__name__)

STARTED = time.time()
PASTES = {}  # code -> {"title": str, "content": str, "created": float, "views": int}
MAX_CONTENT_LEN = 100000


def new_code(n=6):
    alphabet = string.ascii_letters + string.digits
    while True:
        code = "".join(random.choice(alphabet) for _ in range(n))
        if code not in PASTES:
            return code


def fmt_time(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def mem_mb():
    try:
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except Exception:
        return -1


INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>在线剪贴板</title>
<style>
body { font-family: system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; max-width: 720px; margin: 40px auto; padding: 0 16px; color: #222; line-height: 1.6; }
h1 { font-size: 28px; margin-bottom: 4px; }
.sub { color: #666; margin-top: 0; }
input[type=text], textarea { width: 100%; box-sizing: border-box; padding: 10px; font-size: 15px; border: 1px solid #ccc; border-radius: 6px; margin: 6px 0; }
textarea { min-height: 160px; resize: vertical; }
button { background: #2563eb; color: #fff; border: none; padding: 10px 22px; font-size: 15px; border-radius: 6px; cursor: pointer; }
button:hover { background: #1d4ed8; }
ul { list-style: none; padding: 0; }
li { border-bottom: 1px solid #eee; padding: 10px 0; display: flex; justify-content: space-between; align-items: center; gap: 12px; }
li a { color: #2563eb; text-decoration: none; }
li a:hover { text-decoration: underline; }
.meta { color: #888; font-size: 13px; white-space: nowrap; }
.del { background: none; color: #999; padding: 4px 8px; font-size: 13px; }
.del:hover { background: #fee; color: #c00; }
footer { margin-top: 32px; color: #888; font-size: 13px; }
footer a { color: #888; }
.empty { color: #999; }
</style>
</head>
<body>
<h1>在线剪贴板</h1>
<p class="sub">贴一段文字，生成一个链接分享给别人打开看。</p>
<form action="/create" method="post">
<input type="text" name="title" maxlength="100" placeholder="标题（可选）">
<textarea name="content" required maxlength="100000" placeholder="在这里粘贴文字……"></textarea>
<button type="submit">生成分享链接</button>
</form>
<h2>最近的分享（{{ count }} 条）</h2>
{% if pastes %}
<ul>
{% for p in pastes %}
<li>
<a href="/p/{{ p.code }}">{{ p.title|e }}</a>
<span class="meta">{{ p.time_str }} · {{ p.views }} 次浏览 · /p/{{ p.code }}</span>
<form action="/delete/{{ p.code }}" method="post" onsubmit="return confirm('确定删除这条分享吗？')" style="display:inline"><button class="del" type="submit">删除</button></form>
</li>
{% endfor %}
</ul>
{% else %}
<p class="empty">还没有分享，来发第一条吧。</p>
{% endif %}
<footer>服务器时间 {{ server_time }} · 内存 {{ mem }} MB · 已运行 {{ uptime }} 秒 · <a href="/health">health</a> · <a href="/status">status</a></footer>
</body>
</html>"""

VIEW_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ paste.title|e }} - 在线剪贴板</title>
<style>
body { font-family: system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; max-width: 720px; margin: 40px auto; padding: 0 16px; color: #222; line-height: 1.6; }
h1 { font-size: 24px; }
.meta { color: #888; font-size: 14px; }
pre { background: #f6f6f6; padding: 16px; border-radius: 6px; white-space: pre-wrap; word-break: break-word; font-size: 15px; }
button, a.btn { background: #2563eb; color: #fff; border: none; padding: 8px 18px; font-size: 14px; border-radius: 6px; cursor: pointer; text-decoration: none; display: inline-block; margin-right: 8px; }
a.btn { background: #555; }
button.danger { background: #c00; }
a.home { color: #2563eb; }
</style>
</head>
<body>
<p><a class="home" href="/">← 返回首页</a></p>
<h1>{{ paste.title|e }}</h1>
<p class="meta">分享码 {{ code }} · {{ time_str }} · {{ paste.views }} 次浏览</p>
<pre>{{ paste.content|e }}</pre>
<p>
<button onclick="navigator.clipboard.writeText(location.href).then(()=>{this.textContent='已复制';})">复制链接</button>
<a class="btn" href="/raw/{{ code }}">查看原文</a>
</p>
<form action="/delete/{{ code }}" method="post" onsubmit="return confirm('确定删除这条分享吗？')"><button class="danger" type="submit">删除这条分享</button></form>
</body>
</html>"""


@app.route("/")
def index():
    recent = sorted(PASTES.items(), key=lambda kv: kv[1]["created"], reverse=True)[:20]
    pastes = [
        {"code": code, "title": p["title"], "time_str": fmt_time(p["created"]), "views": p["views"]}
        for code, p in recent
    ]
    return render_template_string(
        INDEX_HTML,
        pastes=pastes,
        count=len(PASTES),
        server_time=fmt_time(time.time()),
        mem=mem_mb(),
        uptime=int(time.time() - STARTED),
    )


@app.route("/create", methods=["POST"])
def create():
    title = (request.form.get("title") or "").strip()[:100]
    content = (request.form.get("content") or "").strip()
    if not content:
        return "内容不能为空", 400
    if len(content) > MAX_CONTENT_LEN:
        return "内容太长（最多 10 万字）", 400
    code = new_code()
    PASTES[code] = {"title": title or "无标题", "content": content, "created": time.time(), "views": 0}
    return redirect(url_for("view", code=code))


@app.route("/p/<code>")
def view(code):
    p = PASTES.get(code)
    if not p:
        abort(404)
    p["views"] += 1
    return render_template_string(VIEW_HTML, code=code, paste=p, time_str=fmt_time(p["created"]))


@app.route("/raw/<code>")
def raw(code):
    p = PASTES.get(code)
    if not p:
        abort(404)
    return p["content"], 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.route("/delete/<code>", methods=["POST"])
def delete(code):
    PASTES.pop(code, None)
    return redirect(url_for("index"))


@app.route("/health")
def health():
    return jsonify({"status": "ok", "pastes": len(PASTES), "uptime_seconds": int(time.time() - STARTED)})


@app.route("/status")
def status():
    return jsonify(
        {
            "hostname": socket.gethostname(),
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "port": int(os.environ.get("PORT", 5000)),
            "memory_mb": mem_mb(),
            "uptime_seconds": int(time.time() - STARTED),
            "server_time": fmt_time(time.time()),
            "pastes": len(PASTES),
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
