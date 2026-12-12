import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException

from app.config import settings


def _slugify(text: str) -> str:
    s = re.sub(r"[^\w\s-]", "", text.lower()).strip()
    s = re.sub(r"[-\s]+", "-", s)
    return (s[:48].strip("-")) or "team-tool"


def _infer_spec_from_prompt(prompt: str, custom_name: Optional[str] = None) -> Dict[str, Any]:
    """Infer domain title, entity names, statuses, and fields from plain English."""
    low = prompt.lower()

    if any(w in low for w in ["lead", "sales", "crm", "deal", "client", "pipeline", "prospect"]):
        entity_s, entity_p = "Lead", "Leads"
        statuses = ["New", "Contacted", "Won"]
        extra_label = "Deal Value / Company"
        default_title = "Sales Pipeline Tracker"
        subtitle = "Track real leads, rep assignments, and closing progress"
    elif any(w in low for w in ["bug", "issue", "ticket", "support", "feedback", "customer"]):
        entity_s, entity_p = "Ticket", "Tickets"
        statuses = ["Open", "Investigating", "Resolved"]
        extra_label = "Reporter / Source"
        default_title = "Customer Feedback & Issue Hub"
        subtitle = "Log real customer issues, assign owners, and resolve fast"
    elif any(w in low for w in ["invoice", "expense", "payment", "budget", "approval", "vendor", "bill"]):
        entity_s, entity_p = "Request", "Requests"
        statuses = ["Pending", "Approved", "Paid"]
        extra_label = "Amount / Vendor"
        default_title = "Expense & Approval Tracker"
        subtitle = "Submit real expenses, route approvals, and track payouts"
    elif any(w in low for w in ["shift", "schedule", "attendance", "roster", "staff", "restaurant", "clinic"]):
        entity_s, entity_p = "Shift", "Shifts"
        statuses = ["Scheduled", "Checked In", "Completed"]
        extra_label = "Location / Time Slot"
        default_title = "Team Shift & Operations Board"
        subtitle = "Assign real staff shifts and monitor coverage in real time"
    elif any(w in low for w in ["onboard", "checklist", "sop", "audit", "launch", "compliance"]):
        entity_s, entity_p = "Step", "Steps"
        statuses = ["Not Started", "In Progress", "Verified"]
        extra_label = "Client / Account"
        default_title = "Onboarding & SOP Checklist"
        subtitle = "Run repeatable team checklists with clear ownership"
    elif any(w in low for w in ["inventory", "stock", "order", "shipment", "supply"]):
        entity_s, entity_p = "Order", "Orders"
        statuses = ["Requested", "Ordered", "Received"]
        extra_label = "Quantity / Supplier"
        default_title = "Inventory & Order Tracker"
        subtitle = "Track real stock requests, owners, and delivery status"
    elif any(w in low for w in ["task", "deliverable", "project", "todo", "to-do", "sprint", "team", "work", "tracker"]):
        entity_s, entity_p = "Task", "Tasks"
        statuses = ["To Do", "In Progress", "Done"]
        extra_label = "Category / Notes"
        default_title = "TeamPulse Progress Tracker"
        subtitle = "Assign deliverables, monitor workload, and track real progress"
    else:
        return {"matched": False}

    title = (custom_name or "").strip()
    if not title:
        # Derive a crisp title from prompt if short enough, otherwise use domain title
        words = [w for w in re.split(r"\s+", prompt.strip()) if w]
        if 2 <= len(words) <= 6 and not low.startswith(("i want", "make ", "build ", "create ")):
            title = " ".join(words).title()
        else:
            title = default_title

    return {
        "matched": True,
        "name": title[:80],
        "slug": _slugify(title),
        "description": prompt.strip()[:280] or subtitle,
        "entity_singular": entity_s,
        "entity_plural": entity_p,
        "statuses": statuses,
        "extra_label": extra_label,
        "subtitle": subtitle,
    }


def build_clean_slate_tracker_code(
    title: str,
    subtitle: str,
    entity_singular: str,
    entity_plural: str,
    statuses: List[str],
    extra_label: str,
) -> str:
    """
    Generate a single-file FastAPI + SQLite + Tailwind web app strictly following the 5 Core Basics:
      1. Clean Slate (zero dummy users or tasks)
      2. Real Credentials & Auth (first manager setup + team login + PBKDF2 hashing)
      3. User-Defined Team Roster (manager adds real teammates)
      4. Permanent SQLite Persistence (app.db)
      5. Human-Friendly Non-Coder UI
    """
    config_json = json.dumps({
        "title": title,
        "subtitle": subtitle,
        "entitySingular": entity_singular,
        "entityPlural": entity_plural,
        "statuses": statuses,
        "extraLabel": extra_label,
    })

    # Note: raw string template uses %%CONFIG_JSON%% and %%APP_TITLE%% placeholders
    # to avoid brittle brace escaping across Python/JS/HTML.
    template = '''import hashlib
import hmac
import html as _html
import json
import os
import secrets
import sqlite3
from datetime import datetime
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

APP_CONFIG = __TOP_CONFIG_JSON__

app = FastAPI(title=APP_CONFIG["title"])

DB_FILE = "app.db"
conn = sqlite3.connect(DB_FILE, check_same_thread=False)

# Strict Clean Slate Schema: zero hardcoded users or sample records
conn.execute("""
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    created_at TEXT NOT NULL
)
""")

conn.execute("""
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
)
""")

conn.execute("""
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    details TEXT DEFAULT '',
    extra_value TEXT DEFAULT '',
    assignee_id INTEGER,
    priority TEXT DEFAULT 'Medium',
    status TEXT NOT NULL,
    due_date TEXT DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL,
    FOREIGN KEY(assignee_id) REFERENCES users(id),
    FOREIGN KEY(created_by) REFERENCES users(id)
)
""")
conn.commit()


def hash_pw(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
    return f"{salt.hex()}:{key.hex()}"


def verify_pw(stored: str, password: str) -> bool:
    try:
        salt_hex, key_hex = stored.split(":", 1)
        expected = bytes.fromhex(key_hex)
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 100000)
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


class RegisterInput(BaseModel):
    name: str
    email: str
    password: str


class LoginInput(BaseModel):
    email: str
    password: str


class AddMemberInput(BaseModel):
    name: str
    email: str
    password: str


class ItemCreateInput(BaseModel):
    title: str
    details: str = ""
    extra_value: str = ""
    assignee_id: Optional[int] = None
    priority: str = "Medium"
    due_date: str = ""


def get_current_user(
    authorization: Optional[str] = Header(None),
    x_session_token: Optional[str] = Header(None),
):
    token = x_session_token
    if not token and authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")

    cur = conn.cursor()
    cur.execute(
        """
        SELECT u.id, u.name, u.email, u.role
        FROM sessions s
        JOIN users u ON s.user_id = u.id
        WHERE s.token = ?
        """,
        (token,),
    )
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return {"id": row[0], "name": row[1], "email": row[2], "role": row[3]}


@app.get("/api/auth/status")
def auth_status():
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users")
    return {"has_manager": cur.fetchone()[0] > 0, "config": APP_CONFIG}


@app.post("/api/auth/register")
def register(payload: RegisterInput):
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users")
    is_first = cur.fetchone()[0] == 0
    role = "manager" if is_first else "member"
    now = datetime.utcnow().isoformat()
    try:
        cur.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (payload.name.strip(), payload.email.strip().lower(), hash_pw(payload.password), role, now),
        )
        user_id = cur.lastrowid
        token = secrets.token_hex(24)
        cur.execute("INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)", (token, user_id, now))
        conn.commit()
        return {"token": token, "user": {"id": user_id, "name": payload.name.strip(), "email": payload.email.strip().lower(), "role": role}}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="An account with this email already exists.")


@app.post("/api/auth/login")
def login(payload: LoginInput):
    cur = conn.cursor()
    cur.execute(
        "SELECT id, name, email, role, password_hash FROM users WHERE email = ?",
        (payload.email.strip().lower(),),
    )
    row = cur.fetchone()
    if not row or not verify_pw(row[4], payload.password):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = secrets.token_hex(24)
    cur.execute("INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)", (token, row[0], datetime.utcnow().isoformat()))
    conn.commit()
    return {"token": token, "user": {"id": row[0], "name": row[1], "email": row[2], "role": row[3]}}


@app.get("/api/auth/me")
def me(user: dict = Depends(get_current_user)):
    return user


@app.post("/api/auth/logout")
def logout(x_session_token: Optional[str] = Header(None)):
    if x_session_token:
        conn.execute("DELETE FROM sessions WHERE token = ?", (x_session_token,))
        conn.commit()
    return {"ok": True}


@app.get("/api/team")
def get_team(user: dict = Depends(get_current_user)):
    cur = conn.cursor()
    cur.execute("SELECT id, name, email, role, created_at FROM users ORDER BY role DESC, name ASC")
    members = [{"id": r[0], "name": r[1], "email": r[2], "role": r[3], "created_at": r[4]} for r in cur.fetchall()]
    return {"members": members}


@app.post("/api/team")
def add_member(payload: AddMemberInput, user: dict = Depends(get_current_user)):
    if user["role"] != "manager":
        raise HTTPException(status_code=403, detail="Only managers can register team members.")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="Teammate password must be at least 6 characters.")
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, 'member', ?)",
            (payload.name.strip(), payload.email.strip().lower(), hash_pw(payload.password), datetime.utcnow().isoformat()),
        )
        new_id = cur.lastrowid
        conn.commit()
        return {"id": new_id, "name": payload.name.strip(), "email": payload.email.strip().lower(), "role": "member"}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="This email is already on your team roster.")


@app.get("/api/items")
def get_items(user: dict = Depends(get_current_user)):
    cur = conn.cursor()
    cur.execute(
        """
        SELECT i.id, i.title, i.details, i.extra_value, i.assignee_id, u.name, i.priority, i.status, i.due_date, i.created_at
        FROM items i
        LEFT JOIN users u ON i.assignee_id = u.id
        ORDER BY i.id DESC
        """
    )
    items = [
        {
            "id": r[0],
            "title": r[1],
            "details": r[2],
            "extra_value": r[3],
            "assignee_id": r[4],
            "assignee_name": r[5] or "Unassigned",
            "priority": r[6],
            "status": r[7],
            "due_date": r[8],
            "created_at": r[9],
        }
        for r in cur.fetchall()
    ]
    return {"items": items}


@app.post("/api/items")
def create_item(payload: ItemCreateInput, user: dict = Depends(get_current_user)):
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title is required.")
    default_status = APP_CONFIG["statuses"][0]
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO items (title, details, extra_value, assignee_id, priority, status, due_date, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            payload.title.strip(),
            payload.details.strip(),
            payload.extra_value.strip(),
            payload.assignee_id,
            payload.priority,
            default_status,
            payload.due_date,
            user["id"],
            datetime.utcnow().isoformat(),
        ),
    )
    item_id = cur.lastrowid
    conn.commit()
    return {"id": item_id, "success": True}


@app.post("/api/items/{item_id}/status")
def update_status(item_id: int, status: str, user: dict = Depends(get_current_user)):
    if status not in APP_CONFIG["statuses"]:
        raise HTTPException(status_code=400, detail="Invalid status")
    conn.execute("UPDATE items SET status = ? WHERE id = ?", (status, item_id))
    conn.commit()
    return {"updated": True}


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int, user: dict = Depends(get_current_user)):
    if user["role"] != "manager":
        raise HTTPException(status_code=403, detail="Only managers can delete records.")
    conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    return {"deleted": True}


HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>__APP_TITLE__</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0b0f19; color: #f8fafc; }
    .card { background: #131b2e; border: 1px solid rgba(255, 255, 255, 0.08); }
  </style>
</head>
<body class="min-h-screen flex flex-col">

  <!-- AUTH SCREEN -->
  <div id="authScreen" class="min-h-screen flex items-center justify-center p-4">
    <div class="card max-w-md w-full p-8 rounded-2xl shadow-2xl border border-slate-700">
      <div class="text-center mb-6">
        <div class="w-12 h-12 bg-indigo-600 rounded-xl mx-auto flex items-center justify-center text-xl text-white font-bold mb-3 shadow-lg shadow-indigo-600/30">
          <i class="fa-solid fa-layer-group"></i>
        </div>
        <h2 id="authTitle" class="text-xl font-bold text-white">Sign In</h2>
        <p id="authSubtitle" class="text-xs text-slate-400 mt-1">__APP_SUBTITLE__</p>
      </div>

      <form onsubmit="handleAuth(event)" class="space-y-4">
        <div id="nameGroup" class="hidden">
          <label class="block text-xs font-semibold text-slate-300 mb-1">Your Full Name</label>
          <input id="authName" type="text" placeholder="e.g. Priya Sharma" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-indigo-500">
        </div>
        <div>
          <label class="block text-xs font-semibold text-slate-300 mb-1">Work Email</label>
          <input id="authEmail" type="email" required placeholder="you@company.com" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-indigo-500">
        </div>
        <div>
          <label class="block text-xs font-semibold text-slate-300 mb-1">Password</label>
          <input id="authPassword" type="password" required minlength="6" placeholder="At least 6 characters" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2.5 text-xs text-white focus:outline-none focus:border-indigo-500">
        </div>
        <button id="authSubmitBtn" type="submit" class="w-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-xs py-2.5 rounded-lg transition shadow-lg shadow-indigo-600/30">
          Continue
        </button>
      </form>

      <div id="authNotice" class="mt-5 p-3 rounded-lg bg-slate-900/80 border border-slate-800 text-[11px] text-slate-400 text-center"></div>
    </div>
  </div>

  <!-- MAIN APP -->
  <div id="appScreen" class="hidden flex-1 flex flex-col">
    <header class="card sticky top-0 z-30 px-6 py-4 border-b border-slate-800">
      <div class="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-4">
        <div class="flex items-center gap-3">
          <div class="w-9 h-9 bg-indigo-600 rounded-lg flex items-center justify-center text-white font-bold">
            <i class="fa-solid fa-bolt"></i>
          </div>
          <div>
            <h1 class="text-base font-bold text-white" id="hdrTitle">__APP_TITLE__</h1>
            <p class="text-[11px] text-slate-400" id="hdrSubtitle">__APP_SUBTITLE__</p>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <button id="btnTeamModal" onclick="openModal('teamModal')" class="hidden bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold px-3 py-2 rounded-lg border border-slate-700 transition">
            <i class="fa-solid fa-users mr-1 text-indigo-400"></i> My Team
          </button>
          <button onclick="openNewItemModal()" class="bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold px-3.5 py-2 rounded-lg transition shadow-lg shadow-indigo-600/30">
            <i class="fa-solid fa-plus mr-1"></i> New <span class="entity-s">Item</span>
          </button>
          <div class="pl-3 ml-1 border-l border-slate-800 flex items-center gap-2">
            <span id="userBadge" class="text-xs text-slate-300 font-medium"></span>
            <button onclick="logout()" class="text-slate-400 hover:text-rose-400 text-xs px-2 py-1" title="Sign Out">
              <i class="fa-solid fa-right-from-bracket"></i>
            </button>
          </div>
        </div>
      </div>
    </header>

    <main class="max-w-7xl w-full mx-auto px-6 py-8 space-y-6">
      <!-- KPI Cards -->
      <div class="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div class="card p-4 rounded-xl">
          <div class="text-xs text-slate-400">Total <span class="entity-p">Items</span></div>
          <div id="kpiTotal" class="text-2xl font-bold text-white mt-1">0</div>
        </div>
        <div class="card p-4 rounded-xl">
          <div class="text-xs text-slate-400" id="kpiMidLabel">In Progress</div>
          <div id="kpiMid" class="text-2xl font-bold text-amber-400 mt-1">0</div>
        </div>
        <div class="card p-4 rounded-xl">
          <div class="text-xs text-slate-400" id="kpiDoneLabel">Completed</div>
          <div id="kpiDone" class="text-2xl font-bold text-emerald-400 mt-1">0</div>
        </div>
        <div class="card p-4 rounded-xl">
          <div class="text-xs text-slate-400">Team Roster</div>
          <div id="kpiMembers" class="text-2xl font-bold text-indigo-400 mt-1">0</div>
        </div>
      </div>

      <!-- Team Workload Bar -->
      <div class="card p-5 rounded-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-xs font-bold uppercase tracking-wider text-slate-400">Workload Distribution by Teammate</h3>
          <span class="text-[11px] text-emerald-400 font-mono">Saved in SQLite (app.db)</span>
        </div>
        <div id="workloadGrid" class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3"></div>
      </div>

      <!-- Records Table -->
      <div class="card rounded-xl overflow-hidden">
        <div class="p-4 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3">
          <h3 class="text-sm font-bold text-white"><span class="entity-p">Items</span></h3>
          <div class="flex items-center gap-2">
            <input id="searchBox" oninput="renderItems()" type="text" placeholder="Search..." class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-indigo-500">
            <select id="statusFilter" onchange="renderItems()" class="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none">
              <option value="">All Statuses</option>
            </select>
          </div>
        </div>
        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="bg-slate-900/70 text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th class="p-3"><span class="entity-s">Item</span></th>
                <th class="p-3" id="extraColHeader">Details</th>
                <th class="p-3">Owner</th>
                <th class="p-3">Priority</th>
                <th class="p-3">Due</th>
                <th class="p-3">Status (Click to Advance)</th>
                <th class="p-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody id="itemsBody" class="divide-y divide-slate-800/70"></tbody>
          </table>
        </div>
      </div>
    </main>
  </div>

  <!-- MODAL: ADD TEAM MEMBER -->
  <div id="teamModal" class="hidden fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4">
    <div class="card max-w-md w-full rounded-2xl p-6 space-y-4">
      <div class="flex items-center justify-between pb-3 border-b border-slate-800">
        <h3 class="text-base font-bold text-white">Team Roster</h3>
        <button onclick="closeModal('teamModal')" class="text-slate-400 hover:text-white">✕</button>
      </div>
      <div id="rosterList" class="max-h-40 overflow-y-auto space-y-2 text-xs"></div>
      <div class="pt-3 border-t border-slate-800 space-y-2.5">
        <div class="text-xs font-bold text-indigo-400">+ Register Teammate</div>
        <input id="memName" type="text" placeholder="Full Name" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
        <input id="memEmail" type="email" placeholder="Email Address" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
        <input id="memPass" type="password" placeholder="Temporary Password (min 6 chars)" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
        <button onclick="addMember()" class="w-full bg-indigo-600 hover:bg-indigo-500 text-white py-2 rounded-lg text-xs font-semibold">Add to Roster</button>
      </div>
    </div>
  </div>

  <!-- MODAL: CREATE ITEM -->
  <div id="itemModal" class="hidden fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4">
    <div class="card max-w-md w-full rounded-2xl p-6 space-y-4">
      <div class="flex items-center justify-between pb-3 border-b border-slate-800">
        <h3 class="text-base font-bold text-white">Add <span class="entity-s">Item</span></h3>
        <button onclick="closeModal('itemModal')" class="text-slate-400 hover:text-white">✕</button>
      </div>
      <div class="space-y-3">
        <div>
          <label class="block text-xs font-semibold text-slate-300 mb-1">Title</label>
          <input id="itemTitle" type="text" placeholder="Short clear title..." class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
        </div>
        <div>
          <label class="block text-xs font-semibold text-slate-300 mb-1" id="extraInputLabel">Extra Info</label>
          <input id="itemExtra" type="text" placeholder="Optional value..." class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
        </div>
        <div class="grid grid-cols-2 gap-2">
          <div>
            <label class="block text-xs font-semibold text-slate-300 mb-1">Assign To</label>
            <select id="itemAssignee" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white"></select>
          </div>
          <div>
            <label class="block text-xs font-semibold text-slate-300 mb-1">Priority</label>
            <select id="itemPriority" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
              <option>Low</option>
              <option selected>Medium</option>
              <option>High</option>
              <option>Urgent</option>
            </select>
          </div>
        </div>
        <div>
          <label class="block text-xs font-semibold text-slate-300 mb-1">Due Date</label>
          <input id="itemDue" type="date" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white">
        </div>
        <div>
          <label class="block text-xs font-semibold text-slate-300 mb-1">Notes</label>
          <textarea id="itemDetails" rows="2" class="w-full bg-slate-900 border border-slate-700 rounded-lg p-2 text-xs text-white"></textarea>
        </div>
        <button onclick="submitItem()" class="w-full bg-indigo-600 hover:bg-indigo-500 text-white py-2.5 rounded-lg text-xs font-semibold">Save Record</button>
      </div>
    </div>
  </div>

  <script>
    const CFG = __CONFIG_JSON__;
    const BASE = window.location.pathname.endsWith('/') ? window.location.pathname : (window.location.pathname + '/');
    let isRegisterMode = false;
    let currentUser = null;
    let teamMembers = [];
    let allItems = [];

    document.querySelectorAll('.entity-s').forEach(el => el.textContent = CFG.entitySingular);
    document.querySelectorAll('.entity-p').forEach(el => el.textContent = CFG.entityPlural);
    document.getElementById('extraColHeader').textContent = CFG.extraLabel;
    document.getElementById('extraInputLabel').textContent = CFG.extraLabel;
    document.getElementById('kpiMidLabel').textContent = CFG.statuses[1] || 'In Progress';
    document.getElementById('kpiDoneLabel').textContent = CFG.statuses[CFG.statuses.length - 1] || 'Done';

    const filterSel = document.getElementById('statusFilter');
    CFG.statuses.forEach(st => {
      const opt = document.createElement('option');
      opt.value = st;
      opt.textContent = st;
      filterSel.appendChild(opt);
    });

    async function api(path, opts = {}) {
      const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
      const tok = localStorage.getItem('app_session_' + CFG.title);
      if (tok) headers['X-Session-Token'] = tok;
      const res = await fetch(BASE + path, { headers, ...opts });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || 'Error');
      }
      return await res.json();
    }

    async function init() {
      const st = await api('api/auth/status');
      if (!st.has_manager) {
        isRegisterMode = true;
        document.getElementById('authTitle').textContent = 'Create Manager Account';
        document.getElementById('nameGroup').classList.remove('hidden');
        document.getElementById('authSubmitBtn').textContent = 'Initialize Workspace';
        document.getElementById('authNotice').textContent = 'Clean Slate Standard: Zero sample tasks or fake users. Register as Manager to start.';
      } else {
        isRegisterMode = false;
        document.getElementById('authTitle').textContent = 'Team Sign In';
        document.getElementById('nameGroup').classList.add('hidden');
        document.getElementById('authSubmitBtn').textContent = 'Sign In';
        document.getElementById('authNotice').textContent = 'Sign in with credentials given by your manager.';
      }

      const tok = localStorage.getItem('app_session_' + CFG.title);
      if (tok) {
        try {
          currentUser = await api('api/auth/me');
          showApp();
          return;
        } catch (e) {
          localStorage.removeItem('app_session_' + CFG.title);
        }
      }
      document.getElementById('authScreen').classList.remove('hidden');
      document.getElementById('appScreen').classList.add('hidden');
    }

    async function handleAuth(e) {
      e.preventDefault();
      const email = document.getElementById('authEmail').value.trim();
      const password = document.getElementById('authPassword').value;
      const name = document.getElementById('authName').value.trim();
      try {
        const endpoint = isRegisterMode ? 'api/auth/register' : 'api/auth/login';
        const body = isRegisterMode ? { name: name || email.split('@')[0], email, password } : { email, password };
        const res = await api(endpoint, { method: 'POST', body: JSON.stringify(body) });
        localStorage.setItem('app_session_' + CFG.title, res.token);
        currentUser = res.user;
        showApp();
      } catch (err) {
        alert(err.message);
      }
    }

    async function showApp() {
      document.getElementById('authScreen').classList.add('hidden');
      document.getElementById('appScreen').classList.remove('hidden');
      document.getElementById('userBadge').textContent = `${currentUser.name} (${currentUser.role})`;
      if (currentUser.role === 'manager') {
        document.getElementById('btnTeamModal').classList.remove('hidden');
      }
      await loadData();
    }

    async function logout() {
      await api('api/auth/logout', { method: 'POST' }).catch(() => {});
      localStorage.removeItem('app_session_' + CFG.title);
      location.reload();
    }

    async function loadData() {
      const [teamRes, itemsRes] = await Promise.all([api('api/team'), api('api/items')]);
      teamMembers = teamRes.members;
      allItems = itemsRes.items;
      renderKPIs();
      renderRoster();
      renderWorkload();
      renderItems();
    }

    function renderKPIs() {
      const midSt = CFG.statuses[1];
      const doneSt = CFG.statuses[CFG.statuses.length - 1];
      document.getElementById('kpiTotal').textContent = allItems.length;
      document.getElementById('kpiMid').textContent = allItems.filter(i => i.status === midSt).length;
      document.getElementById('kpiDone').textContent = allItems.filter(i => i.status === doneSt).length;
      document.getElementById('kpiMembers').textContent = teamMembers.length;
    }

    function renderRoster() {
      document.getElementById('rosterList').innerHTML = teamMembers.map(m => `
        <div class="flex items-center justify-between p-2 rounded bg-slate-900/70 border border-slate-800">
          <div>
            <div class="font-semibold text-white">${m.name}</div>
            <div class="text-[10px] text-slate-400">${m.email}</div>
          </div>
          <span class="text-[10px] px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300 uppercase">${m.role}</span>
        </div>
      `).join('');
    }

    function renderWorkload() {
      const doneSt = CFG.statuses[CFG.statuses.length - 1];
      document.getElementById('workloadGrid').innerHTML = teamMembers.map(m => {
        const mine = allItems.filter(i => i.assignee_id === m.id);
        const done = mine.filter(i => i.status === doneSt).length;
        const pct = mine.length ? Math.round(done / mine.length * 100) : 0;
        return `
          <div class="p-3 rounded-lg bg-slate-900/70 border border-slate-800 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <span class="font-semibold text-white">${m.name}</span>
              <span class="text-slate-400 font-mono">${done}/${mine.length} (${pct}%)</span>
            </div>
            <div class="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
              <div class="h-full bg-indigo-500" style="width:${pct}%"></div>
            </div>
          </div>
        `;
      }).join('');
    }

    function renderItems() {
      const q = document.getElementById('searchBox').value.trim().toLowerCase();
      const sf = document.getElementById('statusFilter').value;
      const filtered = allItems.filter(i => {
        if (sf && i.status !== sf) return false;
        if (q && !(i.title.toLowerCase().includes(q) || (i.extra_value || '').toLowerCase().includes(q) || (i.assignee_name || '').toLowerCase().includes(q))) return false;
        return true;
      });
      const tbody = document.getElementById('itemsBody');
      if (!filtered.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="p-8 text-center text-slate-500">No ${CFG.entityPlural.toLowerCase()} yet. Click "+ New ${CFG.entitySingular}" to add your first real record.</td></tr>`;
        return;
      }
      tbody.innerHTML = filtered.map(i => `
        <tr class="hover:bg-slate-800/30">
          <td class="p-3">
            <div class="font-bold text-white">${i.title}</div>
            ${i.details ? `<div class="text-[11px] text-slate-400">${i.details}</div>` : ''}
          </td>
          <td class="p-3 text-slate-300">${i.extra_value || '—'}</td>
          <td class="p-3 text-slate-200">${i.assignee_name}</td>
          <td class="p-3"><span class="px-2 py-0.5 rounded bg-slate-800 text-slate-200 text-[10px]">${i.priority}</span></td>
          <td class="p-3 text-slate-400 font-mono text-[11px]">${i.due_date || '—'}</td>
          <td class="p-3">
            <button onclick="cycleStatus(${i.id}, '${i.status}')" class="px-2.5 py-1 rounded bg-indigo-600/20 text-indigo-300 border border-indigo-500/30 text-[10px] font-semibold hover:bg-indigo-600/30">
              ${i.status}
            </button>
          </td>
          <td class="p-3 text-right">
            ${currentUser.role === 'manager' ? `<button onclick="deleteItem(${i.id})" class="text-slate-500 hover:text-rose-400"><i class="fa-regular fa-trash-can"></i></button>` : ''}
          </td>
        </tr>
      `).join('');
    }

    function openNewItemModal() {
      const sel = document.getElementById('itemAssignee');
      sel.innerHTML = '';
      teamMembers.forEach(m => {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = `${m.name} (${m.role})`;
        sel.appendChild(opt);
      });
      openModal('itemModal');
    }

    async function submitItem() {
      const title = document.getElementById('itemTitle').value.trim();
      const extra_value = document.getElementById('itemExtra').value.trim();
      const assignee_id = parseInt(document.getElementById('itemAssignee').value) || null;
      const priority = document.getElementById('itemPriority').value;
      const due_date = document.getElementById('itemDue').value;
      const details = document.getElementById('itemDetails').value.trim();
      if (!title) { alert('Title is required'); return; }
      try {
        await api('api/items', { method: 'POST', body: JSON.stringify({ title, details, extra_value, assignee_id, priority, due_date }) });
        closeModal('itemModal');
        document.getElementById('itemTitle').value = '';
        document.getElementById('itemExtra').value = '';
        document.getElementById('itemDetails').value = '';
        await loadData();
      } catch (e) { alert(e.message); }
    }

    async function cycleStatus(id, current) {
      const idx = CFG.statuses.indexOf(current);
      const next = CFG.statuses[(idx + 1) % CFG.statuses.length];
      await api(`api/items/${id}/status?status=${encodeURIComponent(next)}`, { method: 'POST' });
      await loadData();
    }

    async function deleteItem(id) {
      if (!confirm('Delete this record?')) return;
      await api(`api/items/${id}`, { method: 'DELETE' });
      await loadData();
    }

    async function addMember() {
      const name = document.getElementById('memName').value.trim();
      const email = document.getElementById('memEmail').value.trim();
      const password = document.getElementById('memPass').value;
      if (!name || !email || password.length < 6) { alert('Enter name, email, and 6+ character password.'); return; }
      try {
        await api('api/team', { method: 'POST', body: JSON.stringify({ name, email, password }) });
        document.getElementById('memName').value = '';
        document.getElementById('memEmail').value = '';
        document.getElementById('memPass').value = '';
        await loadData();
      } catch (e) { alert(e.message); }
    }

    function openModal(id) { document.getElementById(id).classList.remove('hidden'); }
    function closeModal(id) { document.getElementById(id).classList.add('hidden'); }

    init();
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index_page():
    html = HTML_PAGE.replace("__CONFIG_JSON__", json.dumps(APP_CONFIG))
    html = html.replace("__APP_TITLE__", _html.escape(APP_CONFIG["title"]))
    html = html.replace("__APP_SUBTITLE__", _html.escape(APP_CONFIG["subtitle"]))
    return html
'''
    code = template.replace("__TOP_CONFIG_JSON__", config_json)
    return code


def get_builtin_templates() -> List[Dict[str, str]]:
    """Return curated clean-slate starter templates ready for 1-click deployment."""
    specs = [
        {
            "key": "teampulse",
            "name": "TeamPulse: Task & Workload Tracker",
            "slug": "teampulse",
            "runtime": "python",
            "description": "Assign deliverables to your real team roster, track priorities, and monitor completion progress.",
            "entity_singular": "Deliverable",
            "entity_plural": "Deliverables",
            "statuses": ["To Do", "In Progress", "Done"],
            "extra_label": "Category / Notes",
            "subtitle": "Real team task distribution & completion tracking",
        },
        {
            "key": "leads",
            "name": "Sales Leads & Deal Pipeline",
            "slug": "sales-pipeline",
            "runtime": "python",
            "description": "Track prospects, assign sales reps, and move deals from New -> Contacted -> Won.",
            "entity_singular": "Lead",
            "entity_plural": "Leads",
            "statuses": ["New", "Contacted", "Won"],
            "extra_label": "Deal Value / Company",
            "subtitle": "Clean-slate team CRM with SQLite persistence",
        },
        {
            "key": "feedback",
            "name": "Customer Feedback & Bug Tracker",
            "slug": "feedback-hub",
            "runtime": "python",
            "description": "Collect real customer issues, assign owners, and track resolution status.",
            "entity_singular": "Ticket",
            "entity_plural": "Tickets",
            "statuses": ["Open", "Investigating", "Resolved"],
            "extra_label": "Customer / Source",
            "subtitle": "Team issue & feedback triage hub",
        },
        {
            "key": "checklist",
            "name": "Client Onboarding & SOP Checklist",
            "slug": "onboarding-sop",
            "runtime": "python",
            "description": "Run repeatable team launch checklists with clear teammate ownership and verification.",
            "entity_singular": "Step",
            "entity_plural": "Steps",
            "statuses": ["Not Started", "In Progress", "Verified"],
            "extra_label": "Client / Account",
            "subtitle": "Operational checklists with permanent audit storage",
        },
    ]

    result = []
    for s in specs:
        code = build_clean_slate_tracker_code(
            title=s["name"],
            subtitle=s["subtitle"],
            entity_singular=s["entity_singular"],
            entity_plural=s["entity_plural"],
            statuses=s["statuses"],
            extra_label=s["extra_label"],
        )
        result.append({
            "key": s["key"],
            "name": s["name"],
            "slug": s["slug"],
            "runtime": s["runtime"],
            "description": s["description"],
            "code": code,
        })
    return result


def _validate_python_compiles(code: str) -> bool:
    """Validate syntax with ast.parse and python -m py_compile."""
    try:
        ast.parse(code)
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
            tmp.write(code)
            tmp_path = tmp.name
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "py_compile", tmp_path],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return proc.returncode == 0
        finally:
            Path(tmp_path).unlink(missing_ok=True)
    except Exception:
        return False


def _try_gemini_generate(prompt: str, name: Optional[str]) -> Optional[Dict[str, str]]:
    """Call Google Gemini API if GEMINI_API_KEY is configured; validate output before returning."""
    api_key = settings().gemini_api_key.strip()
    if not api_key:
        return None

    model = settings().gemini_model.strip() or "gemini-2.5-flash"
    system_prompt = (
        "Generate a single-file app for TeamDeploy following the 5 Core Basics:\n"
        "1. Clean Slate: zero dummy users, zero sample tasks or fake records.\n"
        "2. Real Credentials & Auth: first registered user becomes manager with password auth.\n"
        "3. User-Defined Team Roster: manager can register real teammates.\n"
        "4. Permanent SQLite Persistence: store data in 'app.db' (unless it is a pure stateless static HTML tool like a calculator).\n"
        "5. Human-Friendly UI: clean Tailwind CSS inline HTML using relative fetch() paths.\n"
        "Output ONLY valid Python (FastAPI + sqlite3) OR complete HTML (for static tools). No markdown fences."
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    try:
        resp = httpx.post(
            url,
            headers={"x-goog-api-key": api_key},
            json={
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"parts": [{"text": f"App name: {name or 'Custom Team Tool'}\nRequest: {prompt}"}]}],
                "generationConfig": {"temperature": 0.2},
            },
            timeout=30.0,
        )
        if resp.status_code != 200:
            return None
        candidates = resp.json().get("candidates") or []
        if not candidates:
            return None
        parts = candidates[0].get("content", {}).get("parts") or []
        code = "".join(p.get("text", "") for p in parts).strip()
        if code.startswith("```"):
            code = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", code).strip()

        is_static = code.lstrip().lower().startswith(("<!doctype html", "<html"))
        if is_static:
            runtime = "static"
        else:
            if "FastAPI" not in code or not _validate_python_compiles(code):
                return None
            runtime = "python"

        title = (name or "").strip() or "Custom Team Tool"
        return {
            "name": title[:80],
            "slug": _slugify(title),
            "runtime": runtime,
            "description": prompt.strip()[:280],
            "code": code,
            "generator_mode": f"gemini:{model}",
        }
    except Exception:
        return None


def generate_small_app(prompt: str, app_name: Optional[str] = None) -> Dict[str, str]:
    """Generate a clean-slate production app from plain English via Gemini or deterministic template matching."""
    gemini_result = _try_gemini_generate(prompt, app_name)
    if gemini_result:
        return gemini_result

    spec = _infer_spec_from_prompt(prompt, app_name)
    if not spec.get("matched"):
        raise HTTPException(
            status_code=400,
            detail=(
                "Your prompt did not match a built-in team template (leads/CRM, feedback/tickets, "
                "expenses/approvals, shifts/schedules, onboarding/checklists, inventory/orders, or tasks), "
                "and GEMINI_API_KEY is not configured for arbitrary custom apps."
            ),
        )

    code = build_clean_slate_tracker_code(
        title=spec["name"],
        subtitle=spec["subtitle"],
        entity_singular=spec["entity_singular"],
        entity_plural=spec["entity_plural"],
        statuses=spec["statuses"],
        extra_label=spec["extra_label"],
    )
    if not _validate_python_compiles(code):
        raise HTTPException(status_code=500, detail="Generated app failed syntax validation.")
    return {
        "name": spec["name"],
        "slug": spec["slug"],
        "runtime": "python",
        "description": spec["description"],
        "code": code,
        "generator_mode": "clean-slate-compiler",
    }
