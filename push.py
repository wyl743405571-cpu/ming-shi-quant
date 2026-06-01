#!/usr/bin/env python3
"""Feishu push utility - send text messages via webhook"""
import urllib.request, json, sys

def send_text(msg, webhook, title="明势量化"):
    """发送文本消息到飞书 webhook"""
    if not webhook:
        return False
    payload = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": "blue"
            },
            "elements": [
                {"tag": "markdown", "content": msg}
            ]
        }
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(webhook, data=data, headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        return json.loads(resp.read()).get("StatusCode") == 0
    except Exception as e:
        print("Push error:", e, file=sys.stderr)
        return False

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 push.py <webhook> <message>")
        sys.exit(1)
    send_text(sys.argv[2], sys.argv[1])
