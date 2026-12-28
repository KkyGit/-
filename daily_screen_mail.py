#!/usr/bin/env python3
"""每天定时截取目标大屏并发送到配置好的邮箱。

配置：data/mail.json（不进 Git）
{
  "accounts": [
    {"sender": "发件QQ邮箱@qq.com", "auth_code": "16位SMTP授权码",
     "smtp_host": "smtp.qq.com", "smtp_port": 465}
  ],
  "recipients": ["786978232@qq.com", "其他@example.com"],
  "send_time": "22:00",
  "enabled": true,
  "screen_url": "http://127.0.0.1:8000/screen",
  "api_url": "http://127.0.0.1:8000/api/screen/public",
  "chrome_path": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
}

运行：python3 daily_screen_mail.py           # 常驻定时（热加载配置）
      python3 daily_screen_mail.py --now     # 立即发一次（验证用）
后台「系统 → 大屏邮件」页面可直接增删发件账号、收件人和发送时间，改完立即生效。
"""
import json
import os
import re
import smtplib
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
CONFIG_FILE = DATA / "mail.json"
LAST_FILE = DATA / "mail_last_sent.txt"
LOG_FILE = DATA / "mail.log"
TEST_REQ = DATA / "mail_test_request.json"
TEST_RES = DATA / "mail_test_result.json"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DEFAULT_CONFIG = {
    "accounts": [],
    "recipients": [],
    "send_time": "22:00",
    "enabled": True,
    "screen_url": "http://127.0.0.1:8000/screen",
    "api_url": "http://127.0.0.1:8000/api/screen/public",
    "smtp_host": "smtp.qq.com",
    "smtp_port": 465,
    "chrome_path": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
}


def log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        if not DATA.exists():
            DATA.mkdir(exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        cfg.update(raw)
    accounts = cfg.get("accounts")
    if not isinstance(accounts, list):
        accounts = []
        # 兼容旧版单账号配置
        if cfg.get("sender") and cfg.get("auth_code"):
            accounts.append({
                "sender": cfg["sender"], "auth_code": cfg["auth_code"],
                "smtp_host": cfg.get("smtp_host", "smtp.qq.com"),
                "smtp_port": int(cfg.get("smtp_port", 465)),
            })
    cfg["accounts"] = [a for a in accounts if isinstance(a, dict) and a.get("sender")]
    recips = cfg.get("recipients")
    if not isinstance(recips, list):
        recips = [cfg["recipient"]] if cfg.get("recipient") else []
    cfg["recipients"] = [x.strip() for x in recips if isinstance(x, str) and x.strip()]
    return cfg


def save_config(cfg):
    if not DATA.exists():
        DATA.mkdir(exist_ok=True)
    keep = {k: cfg[k] for k in DEFAULT_CONFIG}
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def require_config(cfg):
    good = [a for a in cfg["accounts"] if a.get("sender") and a.get("auth_code")]
    if not good:
        raise RuntimeError("请先在「系统 → 大屏邮件」添加发件邮箱和 SMTP 授权码")
    if not cfg["recipients"]:
        raise RuntimeError("请至少添加一个收件邮箱")
    return good


def chrome_bin(cfg):
    p = cfg.get("chrome_path") or ""
    if p and os.path.isfile(p):
        return p
    for cand in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ):
        if os.path.isfile(cand):
            return cand
    raise RuntimeError("未找到 Chrome/Chromium，请在 data/mail.json 配置 chrome_path")


def take_screenshot(cfg, path):
    with tempfile.TemporaryDirectory(prefix="screen_chrome_") as profile:
        cmd = [
            chrome_bin(cfg), "--headless=new", "--disable-gpu", "--no-sandbox",
            "--no-first-run", "--no-default-browser-check", "--disable-dev-shm-usage",
            "--user-data-dir=" + profile,
            "--hide-scrollbars", "--window-size=1920,1080", "--virtual-time-budget=5000",
            "--screenshot=" + str(path), cfg["screen_url"],
        ]
        err_file = os.path.join(profile, "chrome.log")
        detail = ""
        try:
            with open(err_file, "wb") as err:
                res = subprocess.run(cmd, stdout=err, stderr=subprocess.STDOUT, timeout=60)
        except subprocess.TimeoutExpired:
            try:
                detail = open(err_file, encoding="utf-8", errors="replace").read()[-500:]
            except Exception:
                pass
            (DATA / "chrome_last.log").write_text(detail, encoding="utf-8")
            raise RuntimeError("大屏截图超时：" + (detail or "无输出"))
        if res.returncode != 0 or not path.exists() or path.stat().st_size < 1000:
            try:
                detail = open(err_file, encoding="utf-8", errors="replace").read()[-500:]
            except Exception:
                pass
    if res.returncode != 0 or not path.exists() or path.stat().st_size < 1000:
        raise RuntimeError("大屏截图失败：" + (detail or "截图文件为空"))
    return path


def screen_summary(cfg):
    try:
        with urllib.request.urlopen(cfg["api_url"], timeout=10) as r:
            d = json.loads(r.read().decode("utf-8"))
        groups = "；".join("%s 目标%s / 完成%s" % (g["name"], g.get("target", 0), g.get("completed", 0))
                          for g in d.get("groups", []))
        return ("今日总目标：%s\n今日总完成：%s\n整体达成率：%s%%\n%s"
                % (d.get("total_target", 0), d.get("total_completed", 0), d.get("rate", 0), groups))
    except Exception as e:
        return "（大屏摘要获取失败：%s）" % e


def send_mail(cfg, png_path, summary, account, recipients):
    today = datetime.now().strftime("%Y-%m-%d")
    msg = EmailMessage()
    msg["Subject"] = "网络部 · 今日目标大屏 %s" % today
    msg["From"] = account["sender"]
    msg["To"] = ", ".join(recipients)
    msg.set_content("网络部今日目标大屏（%s）\n\n%s\n\n详见附件截图。\n" % (today, summary))
    png_path = Path(png_path)
    msg.add_attachment(png_path.read_bytes(), maintype="image", subtype="png",
                       filename="screen_%s.png" % today)
    host, port = account.get("smtp_host") or "smtp.qq.com", int(account.get("smtp_port") or 465)
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=20)
    else:
        server = smtplib.SMTP(host, port, timeout=20)
        server.starttls()
    with server:
        server.login(account["sender"], account["auth_code"])
        server.send_message(msg)


def run_once(cfg, recipients=None, accounts=None, mark_sent=True):
    accounts = require_config(cfg) if accounts is None else accounts
    targets = recipients or cfg["recipients"]
    if not targets:
        raise RuntimeError("请至少添加一个收件邮箱")
    today = datetime.now().strftime("%Y-%m-%d")
    tmp = DATA / ("screen_%s.png" % today)
    take_screenshot(cfg, tmp)
    summary = screen_summary(cfg)
    try:
        for acc in accounts:
            send_mail(cfg, tmp, summary, acc, targets)
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass
    if mark_sent:
        LAST_FILE.write_text(today, encoding="utf-8")
    return len(accounts) * len(targets)


def queue_test(recipient="", sender=""):
    """由后台写入一次性测试发送请求，由常驻脚本异步执行截图与发信。"""
    if not DATA.exists():
        DATA.mkdir(exist_ok=True)
    tmp = TEST_REQ.with_suffix(".tmp")
    tmp.write_text(json.dumps({"recipient": recipient, "sender": sender}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(TEST_REQ)


def process_test(cfg, req):
    accounts = require_config(cfg)
    sender = (req.get("sender") or "").strip()
    acc = next((a for a in accounts if a["sender"] == sender), accounts[0])
    recips = [req["recipient"]] if req.get("recipient") else cfg["recipients"]
    try:
        n = run_once(cfg, recipients=recips, accounts=[acc], mark_sent=False)
        res = {"ok": True, "at": now_str(), "from": acc["sender"], "to": recips, "sent": n}
        log("测试发送成功：%s → %s" % (acc["sender"], "、".join(recips)))
    except Exception as e:
        res = {"ok": False, "at": now_str(), "from": acc["sender"], "to": recips, "error": str(e)}
        log("测试发送失败：%s" % e)
    TEST_RES.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main():
    if "--now" in sys.argv:
        run_once(load_config())
        return
    log("定时启动：每天 %s 发送大屏截图" % load_config().get("send_time", "22:00"))
    while True:
        now = datetime.now()
        try:
            cfg = load_config()
            if TEST_REQ.exists():
                req = json.loads(TEST_REQ.read_text(encoding="utf-8"))
                TEST_REQ.unlink()
                process_test(cfg, req)
            if cfg.get("enabled", True):
                hh, mm = (cfg.get("send_time") or "22:00").split(":")[:2]
                target = int(hh) * 60 + int(mm)
                last = LAST_FILE.read_text(encoding="utf-8").strip() if LAST_FILE.exists() else ""
                if now.hour * 60 + now.minute >= target and last != now.strftime("%Y-%m-%d"):
                    n = run_once(cfg)
                    log("已发送 %s 封大屏截图至 %s" % (n, "、".join(cfg["recipients"])))
        except Exception as e:
            log("发送失败：%s" % e)
        time.sleep(5)


if __name__ == "__main__":
    main()
