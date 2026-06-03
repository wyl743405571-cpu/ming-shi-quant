#!/usr/bin/env python3
"""Push utility - send messages via Feishu or WeCom webhook"""
import urllib.request, json, sys

def send_feishu(msg, webhook, title="明势量化"):
    """发送飞书消息"""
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
        print("Feishu push error:", e, file=sys.stderr)
        return False

def send_wecom(msg, webhook, title="明势量化"):
    """发送企业微信消息"""
    payload = {
        "msgtype": "markdown",
        "markdown": {
            "content": f"## {title}\n{msg}"
        }
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(webhook, data=data, headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        result = json.loads(resp.read())
        return result.get("errcode") == 0
    except Exception as e:
        print("WeCom push error:", e, file=sys.stderr)
        return False

def send_text(msg, webhook, title="明势量化", method="feishu"):
    """统一发送接口，自动选择渠道"""
    if not webhook:
        return False
    if method == "wecom":
        return send_wecom(msg, webhook, title)
    else:
        return send_feishu(msg, webhook, title)

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 push.py <webhook> <message> [method=feishu|wecom]")
        sys.exit(1)
    method = sys.argv[3] if len(sys.argv) > 3 else "feishu"
    send_text(sys.argv[2], sys.argv[1], method=method)
