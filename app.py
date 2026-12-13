import os
import json
import time
from typing import Optional, List, Dict, Any
from fastapi import FastAPI, Header, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="AI Office Relay Server", version="1.0.0")

# 환경 변수 로드
RELAY_SHARED_KEY = os.environ.get("RELAY_SHARED_KEY", "test_secret_key_123")
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
ALLOWED_EMAILS = [e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()]
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]

if not ALLOWED_ORIGINS:
    ALLOWED_ORIGINS = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS if "*" not in ALLOWED_ORIGINS else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

STATE_FILE = "/tmp/ai_office_relay_state.json"

def load_state() -> Dict[str, Any]:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "stopped": False,
        "continuous": False,
        "max_turns": 8,
        "round": 1,
        "current_topic": "",
        "turns": []
    }

def save_state(state: Dict[str, Any]):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Failed to save state: {e}")

def verify_relay_key(x_relay_key: Optional[str] = Header(None)):
    if not x_relay_key or x_relay_key != RELAY_SHARED_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-Relay-Key")
    return True

# Pydantic 모델들
class GoogleAuthRequest(BaseModel):
    credential: str

class StartChatRequest(BaseModel):
    topic: str
    continuous: bool = False
    max_turns: int = 8
    first_speaker: str = "pickle"  # "pickle" 또는 "agent-room"

class ReplyRequest(BaseModel):
    id: int
    reply: str
    source: str  # "pickle" 또는 "agent-room"

@app.get("/health")
def health_check():
    return {"ok": True, "status": "healthy", "timestamp": time.time()}

@app.post("/api/auth/google")
def auth_google(req: GoogleAuthRequest):
    # Google OAuth 토큰 검증
    try:
        from google.oauth2 import id_token
        from google.auth.transport import requests as google_requests
        idinfo = id_token.verify_oauth2_token(
            req.credential, 
            google_requests.Request(), 
            GOOGLE_CLIENT_ID if GOOGLE_CLIENT_ID else None
        )
        email = idinfo.get("email", "").lower()
        if ALLOWED_EMAILS and email not in ALLOWED_EMAILS:
            raise HTTPException(status_code=403, detail=f"Email {email} is not in ALLOWED_EMAILS")
        return {
            "ok": True, 
            "email": email, 
            "name": idinfo.get("name", ""),
            "picture": idinfo.get("picture", "")
        }
    except Exception as e:
        # Client ID 미설정 상태의 테스트 편의 제공
        if not GOOGLE_CLIENT_ID:
            return {"ok": True, "email": "test@example.com", "name": "테스트 사용자"}
        raise HTTPException(status_code=401, detail=f"Invalid Google Token: {str(e)}")

@app.post("/api/agent-chat")
def start_chat(req: StartChatRequest):
    state = load_state()
    state["stopped"] = False
    state["continuous"] = req.continuous
    state["max_turns"] = req.max_turns
    state["round"] = 1
    state["current_topic"] = req.topic
    state["turns"] = []
    
    first_target = req.first_speaker if req.first_speaker in ["pickle", "agent-room"] else "pickle"
    
    first_turn = {
        "id": 1,
        "round": 1,
        "turn_index": 1,
        "target": first_target,
        "sender": "user",
        "sender_name": "현정 님",
        "message": req.topic,
        "status": "pending",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "answered_at": None,
        "reply": None
    }
    state["turns"].append(first_turn)
    save_state(state)
    return {"ok": True, "turn": first_turn}

@app.post("/api/agent-chat/stop")
def stop_chat():
    state = load_state()
    state["stopped"] = True
    for t in state.get("turns", []):
        if t.get("status") == "pending":
            t["status"] = "stopped"
    save_state(state)
    return {"ok": True, "message": "Meeting stopped"}

@app.get("/api/agent-chat/feed")
def get_feed(source: Optional[str] = None, x_relay_key: Optional[str] = Header(None)):
    # 키가 제공된 경우 유효성 확인, 없으면 읽기 전용 상태 반환
    is_authenticated = (x_relay_key == RELAY_SHARED_KEY)
    state = load_state()
    
    pending_turn = None
    if source and is_authenticated:
        for t in state.get("turns", []):
            if t.get("status") == "pending" and t.get("target") == source and not state.get("stopped"):
                pending_turn = t
                break
                
    return {
        "ok": True,
        "stopped": state.get("stopped", False),
        "continuous": state.get("continuous", False),
        "round": state.get("round", 1),
        "max_turns": state.get("max_turns", 8),
        "current_topic": state.get("current_topic", ""),
        "pending": pending_turn,
        "turns": state.get("turns", [])
    }

@app.post("/api/agent-chat/reply")
def post_reply(req: ReplyRequest, _auth: bool = Depends(verify_relay_key)):
    state = load_state()
    if state.get("stopped"):
        raise HTTPException(status_code=400, detail="Meeting is stopped")
        
    target_turn = None
    for t in state.get("turns", []):
        if t.get("id") == req.id and t.get("status") == "pending":
            target_turn = t
            break
            
    if not target_turn:
        raise HTTPException(status_code=404, detail="Pending turn not found or already answered")
        
    target_turn["status"] = "answered"
    target_turn["reply"] = req.reply
    target_turn["answered_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    
    cur_turn_index = target_turn.get("turn_index", 1)
    cur_round = target_turn.get("round", 1)
    max_turns = state.get("max_turns", 8)
    
    # 다음 발언자 결정 (pickle <-> agent-room)
    next_target = "agent-room" if req.source == "pickle" else "pickle"
    next_sender_name = "동구 (피클)" if req.source == "pickle" else "뮤즈"
    
    next_turn = None
    
    if cur_turn_index >= max_turns:
        if state.get("continuous"):
            # 다음 라운드 시작
            new_round = cur_round + 1
            state["round"] = new_round
            next_turn = {
                "id": len(state["turns"]) + 1,
                "round": new_round,
                "turn_index": 1,
                "target": next_target,
                "sender": req.source,
                "sender_name": next_sender_name,
                "message": f"[{cur_round}라운드 결론 요약 및 {new_round}라운드 연속 회의]\n\n{req.reply}",
                "status": "pending",
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
                "answered_at": None,
                "reply": None
            }
            state["turns"].append(next_turn)
        else:
            # 회의 종료
            state["stopped"] = True
    else:
        # 동일 라운드 다음 턴 생성
        next_turn = {
            "id": len(state["turns"]) + 1,
            "round": cur_round,
            "turn_index": cur_turn_index + 1,
            "target": next_target,
            "sender": req.source,
            "sender_name": next_sender_name,
            "message": req.reply,
            "status": "pending",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "answered_at": None,
            "reply": None
        }
        state["turns"].append(next_turn)
        
    save_state(state)
    return {"ok": True, "saved_turn_id": req.id, "next_turn": next_turn}

# 웹 회의실 화면(같은 주소에서 서빙) — GitHub Pages 없이도 바로 접속 가능
from fastapi.staticfiles import StaticFiles
import os as _os
_WEB_DIR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "web")
if _os.path.isdir(_WEB_DIR):
    app.mount("/", StaticFiles(directory=_WEB_DIR, html=True), name="web")
