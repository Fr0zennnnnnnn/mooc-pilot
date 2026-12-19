# -*- coding: utf-8 -*-
"""
一键启动：
1. 在本进程里启动题库代理（127.0.0.1:8765），刷课期间不会因为忘开代理而失败
2. 启动内置刷课引擎 engine/main.py -c config.ini
用法：双击 开始刷课.bat（它调用本文件）
"""
import os
import socket
import subprocess
import sys
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
sys.path.insert(0, BASE)
PORT = 8765


def port_open(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def engine_dir():
    for cand in (os.path.join(BASE, "engine"), os.path.join(os.path.dirname(BASE), "engine")):
        if os.path.exists(os.path.join(cand, "main.py")):
            return cand
    return os.path.join(BASE, "engine")


def engine_cmd():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--exec", os.path.join("engine", "main.py"), "-c", "config.ini"]
    return [sys.executable, os.path.join(engine_dir(), "main.py"), "-c", "config.ini"]


def main():
    if not os.path.exists(os.path.join(engine_dir(), "main.py")):
        print("[启动] 找不到内置引擎 engine/main.py，请重新下载完整发布包")
        return 1

    if port_open(PORT):
        print("[启动] 题库代理已在运行（端口 %d）" % PORT)
    else:
        import vl_proxy
        from http.server import ThreadingHTTPServer
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), vl_proxy.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print("[启动] 题库代理已就绪 http://127.0.0.1:%d/v1" % PORT)

    for _ in range(20):
        if port_open(PORT):
            break
        time.sleep(0.3)
    else:
        print("[启动] 代理端口未就绪，已中止")
        return 1

    # 防系统代理劫持：Windows 开了系统代理（如 Clash/UniClash 127.0.0.1:7993）时，
    # 刷课引擎里的 httpx/openai 会读注册表代理，把发往 127.0.0.1:8765 的请求也塞给 Clash，
    # Clash 转发回环地址失败就回 502。这里给子进程清掉代理环境变量并强制绕过本机地址。
    env = os.environ.copy()
    for k in list(env):
        if k.lower() in ("http_proxy", "https_proxy", "all_proxy"):
            env.pop(k, None)
    env["NO_PROXY"] = "127.0.0.1,localhost,::1"
    env["no_proxy"] = "127.0.0.1,localhost,::1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    print("[启动] 开始刷课（关掉本窗口即停止）...\n")
    code = subprocess.call(engine_cmd(), cwd=BASE, env=env)
    print("\n[结束] 刷课程序退出，代码 %s" % code)
    return code


if __name__ == "__main__":
    sys.exit(main())