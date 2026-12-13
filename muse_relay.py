#!/usr/bin/env python3
"""
muse_relay.py — AI Office Relay Client Script
사용법:
  1. 본인 차례 조회:
     python3 muse_relay.py feed --source pickle
     python3 muse_relay.py feed --source agent-room

  2. 답변 전송:
     python3 muse_relay.py reply --id 1 --reply "내 의견은 이렇습니다." --source pickle
     python3 muse_relay.py reply --id 2 --reply "동의합니다." --source agent-room

  3. 전체 회의 상태 조회:
     python3 muse_relay.py status
"""

import sys
import os
import argparse
import json
import urllib.request
import urllib.error

DEFAULT_URL = os.environ.get("RELAY_URL", "http://localhost:8000")
DEFAULT_KEY = os.environ.get("RELAY_SHARED_KEY", "")

def make_request(url, method="GET", data=None, headers=None):
    if headers is None:
        headers = {}
    if data is not None:
        data_bytes = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    else:
        data_bytes = None

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8")
        try:
            return {"ok": False, "status": e.code, "error": json.loads(err_body)}
        except Exception:
            return {"ok": False, "status": e.code, "error": err_body}
    except Exception as e:
        return {"ok": False, "error": str(e)}

def cmd_feed(args):
    url = f"{args.url.rstrip('/')}/api/agent-chat/feed?source={args.source}"
    headers = {"X-Relay-Key": args.key}
    res = make_request(url, method="GET", headers=headers)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res.get("pending"):
        sys.exit(0)
    else:
        sys.exit(1)

def cmd_reply(args):
    url = f"{args.url.rstrip('/')}/api/agent-chat/reply"
    headers = {"X-Relay-Key": args.key}
    payload = {
        "id": args.id,
        "reply": args.reply,
        "source": args.source
    }
    res = make_request(url, method="POST", data=payload, headers=headers)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res.get("ok"):
        sys.exit(0)
    else:
        sys.exit(1)

def cmd_status(args):
    url = f"{args.url.rstrip('/')}/api/agent-chat/feed"
    headers = {"X-Relay-Key": args.key} if args.key else {}
    res = make_request(url, method="GET", headers=headers)
    print(json.dumps(res, ensure_ascii=False, indent=2))

def main():
    parser = argparse.ArgumentParser(description="AI Office Relay Client")
    parser.add_argument("--url", default=DEFAULT_URL, help="Relay Server Base URL")
    parser.add_argument("--key", default=DEFAULT_KEY, help="RELAY_SHARED_KEY")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # feed
    p_feed = subparsers.add_parser("feed", help="Check for pending messages")
    p_feed.add_argument("--source", required=True, choices=["pickle", "agent-room"], help="Identity of caller")

    # reply
    p_reply = subparsers.add_parser("reply", help="Submit reply to a turn")
    p_reply.add_argument("--id", type=int, required=True, help="Turn ID")
    p_reply.add_argument("--reply", required=True, help="Your reply message")
    p_reply.add_argument("--source", required=True, choices=["pickle", "agent-room"], help="Identity of caller")

    # status
    subparsers.add_parser("status", help="Get current meeting status")

    args = parser.parse_args()

    if args.command == "feed":
        cmd_feed(args)
    elif args.command == "reply":
        cmd_reply(args)
    elif args.command == "status":
        cmd_status(args)

if __name__ == "__main__":
    main()
