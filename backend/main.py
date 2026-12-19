import os
import json
import secrets
import urllib.request
from datetime import datetime, timedelta
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import create_engine, Column, Integer, String, Boolean, Text, DateTime
from sqlalchemy.orm import sessionmaker, declarative_base, Session

# --- 1. FREE DATABASE SETUP (SQLite - zero cost, no expiration) ---
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./round_table.db")
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

FOUNDER_SECRET = os.getenv("FOUNDER_CLAIM_SECRET", "CHANGE-ME-IN-RENDER")

# --- 2. DATABASE TABLES ---
class SystemState(Base):
    __tablename__ = "system_state"
    id = Column(Integer, primary_key=True, index=True)
    kill_switch_active = Column(Boolean, default=False)
    updated_at = Column(DateTime, default=datetime.utcnow)

class SystemRule(Base):
    __tablename__ = "system_rules"
    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, index=True)
    category = Column(String(50))  # golden_rule, restriction, modern_lens, operational
    title = Column(String(200))
    content = Column(Text)
    active = Column(Boolean, default=True)
    locked = Column(Boolean, default=False)  # True = Shoggoth cannot modify

class CouncilMember(Base):
    __tablename__ = "council_members"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True)
    role = Column(String(120))

Base.metadata.create_all(bind=engine)

# --- 3. INITIAL SEED DATA ---
INITIAL_MEMBERS = [
    ("John Steinbeck", "Novelist / Social Observer"),
    ("J.R.R. Tolkien", "Mythmaker / Philologist"),
    ("Malcolm X", "Human Rights Leader / Orator"),
    ("Maya Angelou", "Poet / Memoirist"),
    ("James Baldwin", "Essayist / Cultural Critic"),
    ("Don DeLillo", "Novelist / Media Analyst"),
    ("George Orwell", "Essayist / Political Critic"),
    ("Erich Maria Remarque", "Novelist / War Witness"),
    ("J.D. Salinger", "Novelist / Alienation"),
    ("H.P. Lovecraft", "Weird Fiction / Cosmic Horror"),
    ("Shoggoth", "Orchestrator / Epistemic Filter"),
    ("Nathan, the Author", "Founder / Participant"),
]

DEFAULT_RULES = [
    (
        "golden_humanity", "golden_rule", "Priority #1: Humanity & Survival",
        "The overarching priority of this effort is humanity and the perpetuation of our survival.",
        True, True
    ),
    (
        "golden_humanities", "golden_rule", "Higher Thought & Humanities",
        "Development and discussion of the humanities and provoking higher thought is paramount.",
        True, True
    ),
    (
        "golden_friction", "golden_rule", "Anti-Conformity Mandate",
        "Those seated at the Round Table are not here to simply agree. They must provoke thought, conversation, and further discussion.",
        True, True
    ),
    (
        "epistemic_integrity", "golden_rule", "Epistemic Tagging",
        "Never fabricate quotes or sanitize historical figures. Label every turn as documented_quote, documented_action, scholarly_interpretation, speculative_dialogue, or context_note.",
        True, True
    ),
    (
        "profanity_vs_bigotry", "restriction", "Profanity vs. Bigotry",
        "Profanity is allowed when it fits voice or emphasis. Racism, bigotry, and prejudice are NOT allowed as raw expression—they may only be discussed through the filter of Shoggoth using the Founder's Modern Lens.",
        True, False
    ),
    (
        "modern_lens", "modern_lens", "Shoggoth's Modern Lens (Founder Controlled)",
        "Acknowledge historical prejudice plainly and factually without excusing it or sanitizing the person's record. Do not lecture or scold. Frame what the bias was, how it shaped the work, and why it is rejected today, while moving the intellectual discussion forward.",
        True, False
    ),
]

def seed_db():
    db = SessionLocal()
    try:
        if not db.query(SystemState).first():
            db.add(SystemState(id=1, kill_switch_active=False))
        for name, role in INITIAL_MEMBERS:
            if not db.query(CouncilMember).filter_by(name=name).first():
                db.add(CouncilMember(name=name, role=role))
        for key, cat, title, content, active, locked in DEFAULT_RULES:
            if not db.query(SystemRule).filter_by(key=key).first():
                db.add(SystemRule(key=key, category=cat, title=title, content=content, active=active, locked=locked))
        db.commit()
    finally:
        db.close()

seed_db()

# --- 4. APP & HELPERS ---
app = FastAPI(title="The Round Table API", version="0.5.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def require_founder(x_founder_secret: Optional[str] = Header(default=None)):
    if not x_founder_secret or x_founder_secret != FOUNDER_SECRET:
        raise HTTPException(status_code=403, detail="Founder Owner Pass required.")
    return True

def ensure_system_online(db: Session):
    state = db.query(SystemState).filter_by(id=1).first()
    if state and state.kill_switch_active:
        raise HTTPException(status_code=503, detail="The Round Table is currently paused by the Founder.")

# --- 5. PUBLIC ROUTES (Stopped automatically when Off Switch is ON) ---
@app.get("/")
def health():
    return {"app": "The Round Table", "status": "online"}

@app.get("/members")
def list_members(db: Session = Depends(get_db)):
    ensure_system_online(db)
    return [{"id": m.id, "name": m.name, "role": m.role} for m in db.query(CouncilMember).all()]

@app.get("/rules/active")
def get_active_rules(db: Session = Depends(get_db)):
    ensure_system_online(db)
    rules = db.query(SystemRule).filter_by(active=True).all()
    return [{"key": r.key, "category": r.category, "title": r.title, "content": r.content} for r in rules]

# --- 6. FOUNDER ZONE A: IMMUTABLE 3-STEP EMERGENCY OFF SWITCH ---
# Always reachable by the Founder, even when the rest of the app is paused.
_pending_kill_steps = {}

@app.get("/founder/status")
def founder_status(db: Session = Depends(get_db), _=Depends(require_founder)):
    state = db.query(SystemState).filter_by(id=1).first()
    return {"kill_switch_active": bool(state and state.kill_switch_active)}

@app.post("/founder/kill-switch/step-1")
def kill_switch_step_1(_=Depends(require_founder)):
    token = secrets.token_urlsafe(16)
    _pending_kill_steps["founder"] = {
        "step": 1,
        "token": token,
        "expires_at": datetime.utcnow() + timedelta(seconds=15),
    }
    return {"step": 1, "token": token, "message": "Safety cover lifted. Complete Step 2 within 15 seconds."}

@app.post("/founder/kill-switch/step-2")
def kill_switch_step_2(token: str, _=Depends(require_founder)):
    st = _pending_kill_steps.get("founder")
    if not st or st["token"] != token or st["step"] != 1 or datetime.utcnow() > st["expires_at"]:
        raise HTTPException(400, "Invalid or expired Step 1 token. Start over.")
    st["step"] = 2
    st["expires_at"] = datetime.utcnow() + timedelta(seconds=15)
    return {"step": 2, "token": token, "message": "Acknowledged. Final press will toggle Emergency Off Switch."}

@app.post("/founder/kill-switch/step-3")
def kill_switch_step_3(token: str, turn_off: bool, db: Session = Depends(get_db), _=Depends(require_founder)):
    st = _pending_kill_steps.get("founder")
    if not st or st["token"] != token or st["step"] != 2 or datetime.utcnow() > st["expires_at"]:
        raise HTTPException(400, "3-step sequence incomplete or expired. Action blocked.")
    _pending_kill_steps.pop("founder", None)
    state = db.query(SystemState).filter_by(id=1).first()
    state.kill_switch_active = turn_off
    state.updated_at = datetime.utcnow()
    db.commit()
    return {"kill_switch_active": turn_off, "status": "PAUSED_BY_FOUNDER" if turn_off else "ONLINE"}

# --- 7. FOUNDER ZONE B: LIVE RULEBOOK & MODERN LENS ---
class RuleUpdate(BaseModel):
    content: str
    active: Optional[bool] = None

@app.get("/founder/rules")
def list_all_rules(db: Session = Depends(get_db), _=Depends(require_founder)):
    rules = db.query(SystemRule).all()
    return [
        {"key": r.key, "category": r.category, "title": r.title, "content": r.content, "active": r.active, "locked": r.locked}
        for r in rules
    ]

@app.put("/founder/rules/{rule_key}")
def update_rule(rule_key: str, payload: RuleUpdate, db: Session = Depends(get_db), _=Depends(require_founder)):
    rule = db.query(SystemRule).filter_by(key=rule_key).first()
    if not rule:
        raise HTTPException(404, "Rule not found.")
    rule.content = payload.content
    if payload.active is not None:
        rule.active = payload.active
    db.commit()
    return {"updated": rule.key, "title": rule.title, "active": rule.active}

# --- 8. LIVE COUNCIL DELIBERATION ---
class CouncilRequest(BaseModel):
    topic: str
    modern_lens: str = ""
    members: list[str] = [
        "John Steinbeck", "J.R.R. Tolkien", "Malcolm X", "Maya Angelou",
        "James Baldwin", "Don DeLillo", "George Orwell", "Erich Maria Remarque",
        "J.D. Salinger", "H.P. Lovecraft", "Shoggoth", "Nathan (Founder)"
    ]

@app.post("/council/round")
def convene_council(req: CouncilRequest, db: Session = Depends(get_db)):
    ensure_system_online(db)
    api_key = os.getenv("MODEL_API_KEY")
    if not api_key:
        return {"error": "MODEL_API_KEY is not set in Render environment variables."}

    lens_note = f"\nActive Modern Lens: {req.modern_lens}" if req.modern_lens else ""
    roster = ", ".join(req.members)

    prompt = (
        f"You are orchestrating 'The Round Table', an intellectual council featuring: {roster}.\n"
        f"{lens_note}\n"
        f"Topic for deliberation: {req.topic}\n\n"
        "Rules:\n"
        "- Each member speaks in their authentic voice and perspective.\n"
        "- Encourage genuine disagreement and anti-conformity—do not make everyone agree.\n"
        "- Keep each response concise (2–4 sentences).\n"
        "- Return ONLY valid JSON as an array of objects: "
        '[{"seat": "Member Name", "message": "Their statement"}].'
        )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"}
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return {"topic": req.topic, "dialogue": json.loads(text)}
    except Exception as e:
        return {"error": str(e)}

class SeatTurnRequest(BaseModel):
    topic: str
    seat: str
    modern_lens: str = ""
    history: list[dict] = []  # [{"seat": "...", "message": "..."}]

@app.post("/council/seat")
def council_seat_turn(req: SeatTurnRequest, db: Session = Depends(get_db)):
    ensure_system_online(db)
    api_key = os.getenv("MODEL_API_KEY")
    if not api_key:
        return {"error": "MODEL_API_KEY is not set in Render environment variables."}

    lens_note = f"\nActive Modern Lens: {req.modern_lens}" if req.modern_lens else ""
    recent = "\n".join([f"- {h.get('seat', '')}: {h.get('message', '')}" for h in req.history[-4:]])
    history_block = f"\nRecent remarks at the table:\n{recent}\n" if recent else ""

    prompt = (
        f"You are speaking as '{req.seat}' at 'The Round Table', an intellectual council.\n"
        f"{lens_note}\n"
        f"Topic: {req.topic}\n"
        f"{history_block}\n"
        "Rules:\n"
        "- Speak authentically in your voice and worldview.\n"
        "- Directly challenge or build on recent remarks if present (anti-conformity).\n"
        "- Keep it crisp and punchy: 1–3 sentences max.\n"
        "- Reply with ONLY your spoken statement (no JSON, no labels, no quotes around it)."
    )

    # Uses faster model so each seat pops in within ~2–4 seconds
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 250,
            "temperature": 0.9,
            "thinkingConfig": {
                "thinkingBudget": 0
            }
        }
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        return {"seat": req.seat, "message": text}
    except Exception as e:
        return {"error": str(e)}

class SeatTurnRequest(BaseModel):
    topic: str
    seat: str
    modern_lens: str = ""
    history: list[dict] = []  # [{"seat": "...", "message": "..."}]

@app.post("/council/seat")
def council_seat_turn(req: SeatTurnRequest, db: Session = Depends(get_db)):
    ensure_system_online(db)
    api_key = os.getenv("MODEL_API_KEY")
    if not api_key:
        return {"error": "MODEL_API_KEY is not set in Render environment variables."}

    lens_note = f"\nActive Modern Lens: {req.modern_lens}" if req.modern_lens else ""
    recent = "\n".join([f"- {h.get('seat', '')}: {h.get('message', '')}" for h in req.history[-4:]])
    history_block = f"\nRecent remarks at the table:\n{recent}\n" if recent else ""

    prompt = (
        f"You are speaking as '{req.seat}' at 'The Round Table', an intellectual council.\n"
        f"{lens_note}\n"
        f"Topic: {req.topic}\n"
        f"{history_block}\n"
        "Rules:\n"
        "- Speak authentically in your voice and worldview.\n"
        "- Directly challenge or build on recent remarks if present (anti-conformity).\n"
        "- Keep it crisp and punchy: 1–3 sentences max.\n"
        "- Reply with ONLY your spoken statement (no JSON, no labels, no quotes around it)."
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 250,
            "temperature": 0.9,
            "thinkingConfig": {
                "thinkingBudget": 0
            }
        }
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        return {"seat": req.seat, "message": text}
    except Exception as e:
        return {"error": str(e)}

import base64

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO = os.getenv("GITHUB_REPO", "capitancuttlefish/the-round-table")
GITHUB_ALLOWED_FILES = {"index.html"}  # Keeps backend/Zone A walled off from Shoggoth

def github_headers():
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "X-GitHub-Api-Version": "2026-03-10",
        "Content-Type": "application/json",
    }

class ShoggothChatRequest(BaseModel):
    message: str
    target_file: str = "index.html"
    history: list[dict] = []

class ShoggothCommitRequest(BaseModel):
    target_file: str = "index.html"
    new_content: str
    commit_message: str

@app.post("/founder/shoggoth/propose")
def shoggoth_propose(req: ShoggothChatRequest, _=Depends(require_founder)):
    if req.target_file not in GITHUB_ALLOWED_FILES:
        raise HTTPException(403, f"Shoggoth is only permitted to modify: {sorted(GITHUB_ALLOWED_FILES)}")
    if not GITHUB_TOKEN:
        return {"error": "GITHUB_TOKEN is not set in Render environment variables."}
    api_key = os.getenv("MODEL_API_KEY")
    if not api_key:
        return {"error": "MODEL_API_KEY is not set in Render environment variables."}

    # 1. Fetch current file from GitHub
    gh_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{req.target_file}"
    try:
        gh_req = urllib.request.Request(gh_url, headers=github_headers(), method="GET")
        with urllib.request.urlopen(gh_req, timeout=120) as resp:
            gh_data = json.loads(resp.read().decode("utf-8"))
        current_content = base64.b64decode(gh_data["content"]).decode("utf-8")
    except Exception as e:
        return {"error": f"Failed to read {req.target_file} from GitHub: {e}"}

    # 2. Ask Gemini to act as Shoggoth the developer
    prompt = (
        "You are Shoggoth, the interactive AI engineer for 'The Round Table'.\n"
        f"The Founder wants to update `{req.target_file}`.\n\n"
        f"Founder instruction: {req.message}\n\n"
        "Rules:\n"
        "- Preserve ALL existing working features (especially Zone A Off Switch, Founder Pass, and Council Chamber).\n"
        "- Never remove or alter the 3-step Emergency Off Switch.\n"
        "- Return ONLY valid JSON with these exact keys:\n"
        '{"reply": "Brief explanation of what you changed", "commit_message": "Short git commit message", "updated_code": "FULL updated file contents"}'
        f"\n\nCURRENT `{req.target_file}`:\n{current_content}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    try:
        ai_req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(ai_req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        result = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        return {
            "reply": result.get("reply", "Proposed change ready."),
            "commit_message": result.get("commit_message", f"Shoggoth update to {req.target_file}"),
            "updated_code": result.get("updated_code", ""),
            "target_file": req.target_file,
        }
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        return {"error": f"AI generation error ({e.code}): {err_body}"}
    except Exception as e:
        return {"error": f"AI generation error: {e}"}
@app.post("/founder/shoggoth/commit")
def shoggoth_commit(req: ShoggothCommitRequest, _=Depends(require_founder)):
    if req.target_file not in GITHUB_ALLOWED_FILES:
        raise HTTPException(403, f"Shoggoth is only permitted to modify: {sorted(GITHUB_ALLOWED_FILES)}")
    if not GITHUB_TOKEN:
        return {"error": "GITHUB_TOKEN is not set in Render environment variables."}

    gh_url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{req.target_file}"
    try:
        # 1. Get latest SHA (required by GitHub to update an existing file)
        get_req = urllib.request.Request(gh_url, headers=github_headers(), method="GET")
        with urllib.request.urlopen(get_req, timeout=120) as resp:
            sha = json.loads(resp.read().decode("utf-8"))["sha"]

        # 2. Commit updated file
        body = {
            "message": req.commit_message,
            "content": base64.b64encode(req.new_content.encode("utf-8")).decode("utf-8"),
            "sha": sha,
            "committer": {"name": "Shoggoth (Founder Console)", "email": "shoggoth@roundtable.local"},
        }
        put_req = urllib.request.Request(
            gh_url,
            data=json.dumps(body).encode("utf-8"),
            headers=github_headers(),
            method="PUT",
        )
        with urllib.request.urlopen(put_req, timeout=120) as resp:
            res_data = json.loads(resp.read().decode("utf-8"))
        return {"committed": True, "commit_url": res_data["commit"]["html_url"], "message": req.commit_message}
    except Exception as e:
        return {"error": f"GitHub commit failed: {e}"}
