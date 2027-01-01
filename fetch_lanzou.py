#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
用无头 chromium 走蓝奏云的三跳链路，把作者发布的 feiniao_zh_<版本>.zip 抓下来。

链路（纯 HTTP 拿不到，第 3 跳是 JS 挑战）：
  分享页 /<id>  →  点 #ddown  →  /tp/<id>?webtp=...  中转页
  →  页面里 #submit 的 .href 由 JS 变量拼成 developer4.lanrar.com/file/?<548 字符>
  →  该地址返回混淆 JS 挑战页，真浏览器算完 cookie 才 302 到真实文件
  →  真实下载域 zip*.webgetstore.com/<hash>.zip

所以必须用浏览器，requests/curl 只会拿到那张 JS 挑战页。
"""

import os
import re
import time
import urllib.request

MOBILE_UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")
DESKTOP_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
              "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

ZIP_RE = r"feiniao_zh_([0-9]+(?:\.[0-9]+)*)\.zip"
LANZOU_RE = r"https?://[A-Za-z0-9.\-]*lan[zr]ou[a-z]*\.com/[A-Za-z0-9_\-]{6,}"


def find_zip_name(text):
    m = re.search(ZIP_RE, text)
    return (m.group(0), m.group(1)) if m else (None, None)


def find_share_url(html):
    """从 /ziqian 或 /qiye 页面里找蓝奏分享链接。"""
    cands = re.findall(LANZOU_RE, html)
    for u in cands:
        if "/tp/" not in u and not u.rstrip("/").endswith(".com"):
            return u
    return cands[0] if cands else None


def peek(url, timeout=30):
    req = urllib.request.Request(url, headers={
        "User-Agent": DESKTOP_UA, "Referer": "https://app.feiniaobt.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def download_zip(share_url, dst, chromium_path=None, wait_seconds=45, attempts=2):
    """下载 zip 到 dst，返回浏览器看到的文件名。失败自动重试 attempts 次。"""
    last_exc = None
    for i in range(attempts):
        try:
            return _download_once(share_url, dst, chromium_path, wait_seconds)
        except Exception as e:
            last_exc = e
            print(f"第 {i + 1}/{attempts} 次下载失败：{type(e).__name__}: {str(e)[:160]}")
            time.sleep(5)
    raise last_exc


def _download_once(share_url, dst, chromium_path=None, wait_seconds=240):
    from playwright.sync_api import sync_playwright

    if os.path.exists(dst):
        os.remove(dst)
    got = {}

    with sync_playwright() as p:
        kw = {"headless": True,
              "args": ["--no-sandbox", "--disable-blink-features=AutomationControlled",
                       "--disable-dev-shm-usage"]}
        if chromium_path:
            kw["executable_path"] = chromium_path
        else:
            kw["channel"] = "chromium"      # 用完整 chromium，不用 headless shell
        browser = p.chromium.launch(**kw)
        ctx = browser.new_context(
            accept_downloads=True, user_agent=MOBILE_UA,
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)

        def on_download(d):
            got["name"] = d.suggested_filename
            d.save_as(dst)

        # 分享页 head 里有 images.bakstotre.com 的同步 <script>/<link>，境外出口常常黑洞挂住，
        # 导致 DOMContentLoaded 永不触发（本地能通、Actions 里 60s 超时的元凶）。
        # 这些资源对下载链路没用，直接掐掉。
        BLOCK = ("bakstotre.com", "hm.baidu.com", "google-analytics", "googletagmanager")

        def route(r):
            if any(h in r.request.url for h in BLOCK):
                r.abort()
            else:
                r.continue_()

        ctx.route("**/*", route)

        ctx.on("page", lambda _p: None)
        page = ctx.new_page()
        page.on("download", on_download)

        # 掐掉外部资源后 DOMContentLoaded 才会正常触发（否则 head 里的同步脚本会挂死）。
        page.goto(share_url, wait_until="domcontentloaded", timeout=90000)

        # 分享页的 #ddown href 由内联脚本写入。偶尔会先落到 /tp/#<数字> 这类占位页，
        # 它的 JS 再跳到真正的 /tp/<id>?webtp=... ，所以要跟着走完。
        origin = "https://" + share_url.split("://", 1)[1].split("/", 1)[0]
        tp_url = ""
        deadline_1 = time.time() + 90
        while time.time() < deadline_1:
            tp_url = page.evaluate(
                "() => { const a = document.querySelector('#ddown');"
                " return a ? (a.getAttribute('href') || '') : ''; }")
            if tp_url.startswith("http") or (tp_url.startswith("/tp/") and "#" not in tp_url):
                break
            if tp_url.startswith("/tp/#"):
                page.goto(origin + tp_url, wait_until="domcontentloaded", timeout=60000)
                time.sleep(2)
                continue
            time.sleep(0.5)
        if not tp_url:
            raise RuntimeError("分享页没给出下载中转地址（#ddown 无 href）")
        if tp_url.startswith("/"):
            tp_url = origin + tp_url
        print(f"中转页: {tp_url[:80]}…")

        # 第二跳：/tp/ 中转页，#submit 的 href 也是脚本拼的，轮询到 http 开头为止
        page.goto(tp_url, wait_until="domcontentloaded", timeout=90000)
        href = ""
        for _ in range(120):
            href = page.evaluate(
                "() => { const s = document.getElementById('submit');"
                " if (!s) return '';"
                " for (const ev of ['mouseover','mousedown','mouseup'])"
                "   s.dispatchEvent(new MouseEvent(ev, {bubbles:true}));"
                " return s.getAttribute('href') || ''; }")
            if href.startswith("http"):
                break
            time.sleep(0.5)
        if not href.startswith("http"):
            raise RuntimeError(f"没有从 #submit 拿到直链（href={href[:40]!r}）")
        print(f"直链: {href[:90]}… (len={len(href)})")

        # 第三跳：挑战页，浏览器自己算 cookie 后触发下载；goto 会抛超时，属正常
        try:
            page.goto(href, wait_until="commit", timeout=60000)
        except Exception as e:
            print(f"goto 结束（预期内）: {type(e).__name__}")

        # 挑战页偶尔不自己跳（约一半概率），卡在同一地址时要补一次 reload 才继续
        deadline = time.time() + wait_seconds
        last = -1
        reloaded = False
        stuck_at = None
        while time.time() < deadline:
            if os.path.exists(dst):
                sz = os.path.getsize(dst)
                if sz and sz == last:      # 体积稳定才算写完
                    break
                last = sz
            elif not got and not reloaded:
                if stuck_at is None:
                    stuck_at = time.time()
                elif time.time() - stuck_at > 12:
                    print("挑战页未触发下载，reload 一次")
                    reloaded = True
                    try:
                        page.reload(wait_until="commit", timeout=45000)
                    except Exception:
                        pass
            time.sleep(3)
        browser.close()

    if not os.path.exists(dst) or os.path.getsize(dst) < 1024:
        raise RuntimeError("下载失败：文件不存在或过小")
    return got.get("name") or os.path.basename(dst)


if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else None
    if not url:
        html = "".join(peek(u) for u in
                       ("https://app.feiniaobt.com/ziqian", "https://app.feiniaobt.com/qiye"))
        url = find_share_url(html)
        print("分享页:", url)
        print("包名:", find_zip_name(html))
    out = "feiniao.zip"
    name = download_zip(url, out, chromium_path=os.environ.get("CHROMIUM_PATH"))
    print("下载完成:", name, os.path.getsize(out), "字节")
