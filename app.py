import os, io, time, re
import pandas as pd
import streamlit as st

# ---- Secrets → ENV bridge ----
try:
    os.environ.setdefault("OPENAI_API_KEY", st.secrets.get("OPENAI_API_KEY",""))
except Exception:
    pass

st.set_page_config(page_title="LeadForm AI — Smart Fields & Scoring", page_icon="📝", layout="wide")
st.title("📝 LeadForm AI — Smart Fields & Scoring")
st.caption("Define niche + goal → suggested form fields & scoring rules. Upload leads CSV → score & qualify → export.")

# ---------- OpenAI helper ----------
def ai_text(prompt: str, system: str = "", temperature: float = 0.4, max_tokens: int = 1200):
    key = os.getenv("OPENAI_API_KEY") or st.session_state.get("OPENAI_API_KEY","")
    if not key:
        return None, "Missing OPENAI_API_KEY"
    try:
        from openai import OpenAI, RateLimitError
        client = OpenAI(api_key=key)
        delay, last = 1.0, None
        for _ in range(5):
            try:
                r = client.chat.completions.create(
                    model="gpt-4o-mini",
                    messages=[{"role":"system","content":system},{"role":"user","content":prompt}],
                    temperature=temperature, max_tokens=max_tokens
                )
                return (r.choices[0].message.content or "").strip(), None
            except RateLimitError as e:
                last = str(e); time.sleep(delay); delay = min(delay*1.8, 12)
        return None, last or "Rate limited"
    except Exception as e:
        return None, str(e)

# ---------- Fallback suggestions ----------
DEFAULT_FIELDS = [
    {"name":"name","label":"Full Name","type":"text","required":True,"weight":1},
    {"name":"phone","label":"Phone (WhatsApp preferred)","type":"phone","required":True,"weight":2},
    {"name":"email","label":"Email","type":"email","required":False,"weight":1},
    {"name":"budget","label":"Budget (PKR)","type":"number","required":False,"weight":2},
    {"name":"need","label":"What do you need?","type":"textarea","required":True,"weight":3},
    {"name":"timeline","label":"When do you need it?","type":"select","options":["ASAP","1–2 weeks","1 month","Later"],"required":False,"weight":1},
]
DEFAULT_RULES = [
    {"rule":"budget>=50000","points":10,"why":"High budget"},
    {"rule":"timeline in ['ASAP','1–2 weeks']","points":5,"why":"Urgent"},
    {"rule":"len(need)>=30","points":3,"why":"Detailed requirement"},
    {"rule":"has_phone","points":5,"why":"Reachable (phone)"},
]

def fallback_fields(niche, goal, tone):
    # Light tweak of defaults
    fields = DEFAULT_FIELDS.copy()
    if "b2b" in (niche or "").lower() or "agency" in (niche or "").lower():
        fields.append({"name":"company","label":"Company","type":"text","required":False,"weight":1})
    if "ecommerce" in (niche or "").lower() or "store" in (niche or "").lower():
        fields.append({"name":"products","label":"Products you sell","type":"text","required":False,"weight":1})
    return fields

def fallback_rules(niche, goal):
    rules = DEFAULT_RULES.copy()
    if "leads" in (goal or "").lower():
        rules.append({"rule":"has_email","points":2,"why":"Contactable (email)"})
    if "high-ticket" in (niche or "").lower():
        rules.append({"rule":"budget>=200000","points":8,"why":"Very high budget"})
    return rules

# ---------- Sidebar ----------
with st.sidebar:
    st.header("Settings")
    st.session_state["OPENAI_API_KEY"] = st.text_input("OPENAI_API_KEY (optional)", os.getenv("OPENAI_API_KEY",""), type="password")
    tone = st.selectbox("Tone", ["Friendly","Premium","Direct","Playful"], 0)
    lang = st.selectbox("Language", ["Mix (Roman Urdu + English)","English only"], 0)
    st.caption("Without API key, fallback templates will be used.")

# ---------- Inputs ----------
colA, colB = st.columns([2,1])
with colA:
    niche = st.text_input("Niche / Business*", "Salon / Clinic / Agency / Ecommerce")
    goal  = st.text_input("Primary Goal*", "Qualified Leads / Bookings / Demos")
    must_have = st.text_input("Must-have question (optional)", "Location or City")
with colB:
    max_rules = st.slider("Max scoring rules", 3, 12, 6)
    pass_mark  = st.slider("Pass mark (Qualified >=)", 5, 40, 15, step=1)

leads_csv = st.file_uploader("Upload leads CSV to score (optional)", type=["csv"])
st.caption("Leads CSV typical columns: name, phone, email, budget, need, timeline, city, company …")

# ---------- Generate Fields & Rules ----------
if st.button("⚙️ Generate fields & rules", type="primary", use_container_width=True):
    extras = []
    extras.append(f"Language: {'Roman Urdu + English mix' if lang.startswith('Mix') else 'English only'}.")
    if must_have.strip():
        extras.append(f"Include a must-have question for: {must_have.strip()}.")
    prompt = f"""
Design a short lead capture form and scoring rules for:
Niche/business: {niche}
Primary goal: {goal}
Constraints: 6–10 fields max, clear labels for SMB users. Use concise wording.
Output two sections:
1) Fields: JSON array of objects with keys [name,label,type,required,options?]
   types: text, phone, email, number, select, textarea
2) Rules: JSON array where each item has [rule,points,why] — human-readable rule, small pythonic where helpful.

Keep it practical for Pakistan SMBs. { ' '.join(extras) }
Max {max_rules} rules.
""".strip()

    text, err = ai_text(prompt, system="You are a pragmatic marketing ops assistant.")
    if err or not text:
        st.info(f"AI fallback used: {err or 'no content'}")
        fields = fallback_fields(niche, goal, tone)
        rules  = fallback_rules(niche, goal)[:max_rules]
    else:
        # crude JSON extraction
        import json
        fields, rules = None, None
        # Try to find first JSON array(s)
        try:
            arrays = re.findall(r"(\[[\s\S]*?\])", text)
            if arrays:
                fields = json.loads(arrays[0])
                if len(arrays) > 1:
                    rules = json.loads(arrays[1])
        except Exception:
            fields = None
        if not isinstance(fields, list):
            fields = fallback_fields(niche, goal, tone)
        if not isinstance(rules, list):
            rules = fallback_rules(niche, goal)[:max_rules]

    st.success("Form fields & rules ready.")
    st.subheader("📋 Fields")
    st.json(fields)
    st.subheader("🧮 Rules")
    st.json(rules)

    st.session_state["lf_fields"] = fields
    st.session_state["lf_rules"]  = rules

# ---------- Score Uploaded Leads ----------
def safe_num(x):
    try:
        return float(str(x).replace(",","").strip())
    except Exception:
        return None

def apply_rules(row, rules):
    score = 0
    info = {k: ("" if str(v) in ("nan","None") else str(v)) for k,v in row.items()}
    # quick helpers
    info_lower = {k:str(v).lower() for k,v in info.items()}
    has_phone = bool(info.get("phone") and len(re.sub(r"\D","",info.get("phone"))) >= 10)
    has_email = bool(info.get("email") and "@" in info.get("email"))
    budget = safe_num(info.get("budget"))
    need_len = len(info.get("need",""))

    for r in rules:
        rule = (r.get("rule") or "").lower()
        pts  = int(r.get("points") or 0)
        ok = False
        try:
            if "has_phone" in rule:
                ok = has_phone
            elif "has_email" in rule:
                ok = has_email
            elif "budget>=" in rule:
                m = re.search(r"budget>=\s*([0-9]+)", rule)
                ok = bool(budget is not None and m and budget >= float(m.group(1)))
            elif "len(need)>=" in rule:
                m = re.search(r"len\(need\)>=\s*([0-9]+)", rule)
                ok = bool(m and need_len >= int(m.group(1)))
            elif "timeline in" in rule:
                # e.g. timeline in ['asap','1–2 weeks']
                m = re.search(r"in\s*\[(.*?)\]", rule)
                if m:
                    vals = [v.strip(" '\"\t").lower() for v in m.group(1).split(",")]
                    ok = info_lower.get("timeline","") in vals
            else:
                # keyword contains e.g. city:lahore
                kv = re.findall(r"(\w+)\s*:\s*([\w\-\s]+)", rule)
                if kv:
                    ok = all(info_lower.get(k,"") == v.lower().strip() for k,v in kv)
        except Exception:
            ok = False
        if ok:
            score += pts
    return score

st.markdown("---")
st.subheader("📈 Score leads (optional)")
if leads_csv:
    df = pd.read_csv(leads_csv, dtype=str).fillna("")
    st.dataframe(df.head(20), use_container_width=True)

    fields = st.session_state.get("lf_fields") or DEFAULT_FIELDS
    rules  = st.session_state.get("lf_rules")  or DEFAULT_RULES

    if st.button("🚀 Score now", type="primary"):
        rows = df.to_dict(orient="records")
        scored = []
        for r in rows:
            s = apply_rules(r, rules)
            scored.append({**r, "score": s, "qualified": "Yes" if s >= pass_mark else "No"})
        out = pd.DataFrame(scored)
        st.success(f"Scored {len(out)} leads. Qualified ≥ {pass_mark}.")
        st.dataframe(out.sort_values("score", ascending=False), use_container_width=True)

        # downloads
        buf = io.BytesIO(); out.to_csv(buf, index=False, encoding="utf-8")
        st.download_button("⬇️ Download scored_leads.csv", buf.getvalue(), "scored_leads.csv", "text/csv")

st.markdown("---")
st.caption("Tip: Add these fields to your web form. Use scored_leads.csv for WhatsApp/Email follow-ups.")
