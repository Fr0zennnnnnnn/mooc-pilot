# -*- coding: utf-8 -*-
"""
从本机 Edge / Chrome 里导出 chaoxing 的登录 cookie，生成 cookies.txt
用法：
    python 导出cookies.py            # 自动扫描所有浏览器配置
    python 导出cookies.py --browser edge
"""
import argparse
import base64
import ctypes
import glob
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from ctypes import wintypes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi_decrypt(data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    )
    if not ok:
        raise OSError("DPAPI 解密失败")
    out = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    return out


def load_key(user_data_dir: str) -> bytes:
    local_state = os.path.join(user_data_dir, "Local State")
    with open(local_state, "r", encoding="utf-8") as f:
        js = json.load(f)
    enc = base64.b64decode(js["os_crypt"]["encrypted_key"])
    if enc[:5] != b"DPAPI":
        raise OSError("Local State 里的加密密钥格式不认识")
    return dpapi_decrypt(enc[5:])


def decrypt_value(key: bytes, blob: bytes) -> str:
    if not blob:
        return ""
    if blob[:3] in (b"v10", b"v11"):
        nonce, payload = blob[3:15], blob[15:]
        return AESGCM(key).decrypt(nonce, payload, None).decode("utf-8", "ignore")
    if blob[:3] == b"v20":
        raise OSError("这是 Chrome/Edge 新版 App-Bound 加密(v20)，无法在本机脚本解密")
    return dpapi_decrypt(blob).decode("utf-8", "ignore")


BROWSERS = {
    "edge": os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data"),
    "chrome": os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data"),
}


def scan(user_data_dir: str):
    """返回 (配置目录, cookies列表)"""
    best = (None, [])
    profiles = [os.path.join(user_data_dir, "Default")] + glob.glob(
        os.path.join(user_data_dir, "Profile *")
    )
    for prof in profiles:
        db = os.path.join(prof, "Network", "Cookies")
        if not os.path.exists(db):
            continue
        tmp = tempfile.mktemp(suffix=".db")
        try:
            shutil.copy2(db, tmp)
        except Exception:
            continue
        rows = []
        try:
            conn = sqlite3.connect(tmp)
            cur = conn.execute(
                "SELECT host_key, name, encrypted_value, value FROM cookies "
                "WHERE host_key LIKE '%chaoxing%' OR host_key LIKE '%chaoxingcms%'"
            )
            rows = cur.fetchall()
            conn.close()
        except Exception as e:
            print(f"  [跳过] {prof}: 读取失败 {e}")
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
        if len(rows) > len(best[1]):
            best = (prof, rows)
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", default="", choices=["", "edge", "chrome"])
    ap.add_argument("-o", "--output", default="cookies.txt")
    args = ap.parse_args()

    names = [args.browser] if args.browser else ["edge", "chrome"]
    result = (None, [], None)
    for name in names:
        root = BROWSERS.get(name, "")
        if not root or not os.path.isdir(root):
            continue
        prof, rows = scan(root)
        print(f"{name}: 配置 {os.path.basename(prof) if prof else '-'} 找到 {len(rows)} 条 chaoxing cookie")
        if len(rows) > len(result[1]):
            result = (prof, rows, root)

    prof, rows, root = result
    if not rows:
        print("\n没找到任何 chaoxing 的 cookie。请先在浏览器里打开 https://i.chaoxing.com 完成登录，再跑一次。")
        return 1

    key = load_key(root)
    pairs, seen = [], set()
    for host, nm, enc, plain in rows:
        if nm in seen:
            continue
        try:
            val = plain if plain else decrypt_value(key, enc)
        except Exception as e:
            print(f"  [警告] {host} {nm} 解密失败: {e}")
            continue
        if val:
            pairs.append(f"{nm}={val}")
            seen.add(nm)

    with open(args.output, "w", encoding="utf-8", newline="") as f:
        f.write("; ".join(pairs))

    print(f"\n已写出 {len(pairs)} 个 cookie -> {os.path.abspath(args.output)}")
    print("包含的关键字段: " + ", ".join(sorted({p.split('=')[0] for p in pairs})[:15]))
    return 0


if __name__ == "__main__":
    sys.exit(main())