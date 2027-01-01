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


def download_zip(share_url, dst, chromium_path=None, wait_seconds=240):
    """下载 zip 到 dst，返回浏览器看到的文件名。失败抛异常。"""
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

        ctx.on("page", lambda _p: None)
        page = ctx.new_page()
        page.on("download", on_download)

        page.goto(share_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector("#ddown", timeout=45000)
        page.click("#ddown")

        # 第二跳：/tp/ 中转页。必须先等真的跳到 /tp/，否则读到的还是分享页里的旧 #submit
        try:
            page.wait_for_url("**/tp/**", timeout=45000)
        except Exception:
            pass
        page.wait_for_selector("#submit", timeout=45000)

        href = ""
        for _ in range(12):
            href = page.evaluate(
                "() => { const s = document.getElementById('submit');"
                " if (!s) return '';"
                " for (const ev of ['mouseover','mousedown','mouseup'])"
                "   s.dispatchEvent(new MouseEvent(ev, {bubbles:true}));"
                " return s.getAttribute('href') || ''; }")
            if href.startswith("http"):
                break
            time.sleep(1)
        if not href.startswith("http"):
            raise RuntimeError(f"没有从 #submit 拿到直链（href={href[:40]!r}）")
        print(f"直链: {href[:90]}… (len={len(href)})")

        # 第三跳：挑战页，浏览器自己算 cookie 后触发下载；goto 会抛超时，属正常
        try:
            page.goto(href, wait_until="commit", timeout=60000)
        except Exception as e:
            print(f"goto 结束（预期内）: {type(e).__name__}")

        deadline = time.time() + wait_seconds
        last = -1
        while time.time() < deadline:
            if os.path.exists(dst):
                sz = os.path.getsize(dst)
                if sz and sz == last:      # 体积稳定才算写完
                    break
                last = sz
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
