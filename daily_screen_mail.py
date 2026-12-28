#!/usr/bin/env python3
"""每天定时截取目标大屏并发送到指定邮箱。

配置：data/mail.json（不进 Git）
{
  "sender": "你的QQ号@qq.com",
  "auth_code": "QQ邮箱SMTP授权码",
  "recipient": "786978232@qq.com",
  "send_time": "22:00",
  "screen_url": "http://127.0.0.1:8000/screen",
  "api_url": "http://127.0.0.1:8000/api/screen/public",
  "smtp_host": "smtp.qq.com",
  "smtp_port": 465,
  "chrome_path": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
}

运行：python3 daily_screen_mail.py           # 常驻定时
      python3 daily_screen_mail.py --now     # 立即发一次（验证用）
"""
import json
import os
import smtplib
import subprocess
import sys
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

DEFAULT_CONFIG = {
    "sender": "",
    "auth_code": "",
    "recipient": "786978232@qq.com",
    "send_time": "22:00",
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
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    return cfg


def require_config(cfg):
    if not cfg.get("sender") or not cfg.get("auth_code"):
        raise RuntimeError("请先在 data/mail.json 填写 sender（发件QQ邮箱）和 auth_code（QQ邮箱SMTP授权码）")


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
    url = cfg["screen_url"]
    cmd = [
        chrome_bin(cfg), "--headless=new", "--disable-gpu", "--no-sandbox",
        "--hide-scrollbars", "--window-size=1920,1080", "--virtual-time-budget=5000",
        "--screenshot=" + str(path), url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0 or not path.exists() or path.stat().st_size < 1000:
        raise RuntimeError("大屏截图失败：" + (res.stderr or res.stdout or "截图文件为空")[-500:])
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


def send_mail(cfg, png_path, summary):
    today = datetime.now().strftime("%Y-%m-%d")
    msg = EmailMessage()
    msg["Subject"] = "网络部 · 今日目标大屏 %s" % today
    msg["From"] = cfg["sender"]
    msg["To"] = cfg["recipient"]
    msg.set_content("网络部今日目标大屏（%s）\n\n%s\n\n详见附件截图。\n" % (today, summary))
    png_path = Path(png_path)
    msg.add_attachment(png_path.read_bytes(), maintype="image", subtype="png",
                       filename="screen_%s.png" % today)

    host, port = cfg["smtp_host"], int(cfg["smtp_port"])
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=20)
    else:
        server = smtplib.SMTP(host, port, timeout=20)
        server.starttls()
    with server:
        server.login(cfg["sender"], cfg["auth_code"])
        server.send_message(msg)


def run_once(cfg):
    require_config(cfg)
    today = datetime.now().strftime("%Y-%m-%d")
    tmp = DATA / ("screen_%s.png" % today)
    take_screenshot(cfg, tmp)
    summary = screen_summary(cfg)
    send_mail(cfg, tmp, summary)
    LAST_FILE.write_text(today, encoding="utf-8")
    log("已发送大屏截图至 %s（%s，%s 字节）" % (cfg["recipient"], today, tmp.stat().st_size))
    try:
        tmp.unlink()
    except Exception:
        pass


def main():
    cfg = load_config()
    if not DATA.exists():
        DATA.mkdir(exist_ok=True)
    if "--now" in sys.argv:
        run_once(cfg)
        return
    require_config(cfg)
    hh, mm = (cfg.get("send_time") or "22:00").split(":")[:2]
    target = int(hh) * 60 + int(mm)
    log("定时启动：每天 %s 发送大屏截图至 %s" % (cfg["send_time"], cfg["recipient"]))
    while True:
        now = datetime.now()
        last = LAST_FILE.read_text(encoding="utf-8").strip() if LAST_FILE.exists() else ""
        if now.hour * 60 + now.minute >= target and last != now.strftime("%Y-%m-%d"):
            try:
                run_once(cfg)
            except Exception as e:
                log("发送失败：%s" % e)
        time.sleep(30)


if __name__ == "__main__":
    main()
