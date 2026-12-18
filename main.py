import os
import json
from datetime import datetime, timezone, date
from pathlib import Path
from typing import Literal
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from groq import Groq
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import (
    create_engine, Column, Integer, String, Text, DateTime, ForeignKey,
    text, inspect, Date
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session, relationship

# ---------------------------------------------------------
# 1. Configuration
# ---------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
RESEND_API_KEY = os.getenv("RESEND_API_KEY")
SENDER_EMAIL = os.getenv("SENDER_EMAIL")
SENDER_NAME = os.getenv("SENDER_NAME", "Maharshi Udyog Sales Team")
COMPANY_PHONE = os.getenv("COMPANY_PHONE", "")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing in .env")
if not GROQ_API_KEY:
    raise RuntimeError("GROQ_API_KEY is missing in .env")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()
client = Groq(api_key=GROQ_API_KEY)
MODEL_NAME = "openai/gpt-oss-120b"

app = FastAPI(title="Maharshi Udyog - AI Sales Enquiry & Follow-up System")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------
# 2. Database models
# ---------------------------------------------------------
class Enquiry(Base):
    __tablename__ = "enquiries"

    id = Column(Integer, primary_key=True, index=True)
    customer_message = Column(Text, nullable=False)
    source = Column(String(50), default="website")
    customer_name = Column(String(150), nullable=True)
    company = Column(String(200), nullable=True)
    email = Column(String(255), nullable=True)
    country = Column(String(100), nullable=True)
    mobile = Column(String(30), nullable=True)
    required_machine = Column(Text, nullable=True)
    category = Column(String(50), nullable=True)
    priority = Column(String(20), nullable=True)

    # Existing general sales workflow status from Task 1.
    status = Column(String(30), nullable=False, default="New")
    email_subject = Column(String(255), nullable=True)
    email_body = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_communication_date = Column(DateTime(timezone=True), nullable=True)

    # Task 2: AI team suggestion and human-confirmed assignment.
    suggested_team = Column(String(80), nullable=True)
    assigned_team = Column(String(80), nullable=True)
    assigned_salesperson = Column(String(150), nullable=True)

    # Task 2: follow-up tracking.
    follow_up_date = Column(Date, nullable=True)
    lead_status = Column(String(30), nullable=False, default="No Response")
    followup_notes = Column(Text, nullable=True)
    ai_next_action = Column(Text, nullable=True)

    communications = relationship(
        "Communication", back_populates="enquiry",
        cascade="all, delete-orphan", order_by="Communication.created_at"
    )

    @property
    def last_communication_at(self):
        # Alias used by the Task 2 dashboard.
        return self.last_communication_date


class Communication(Base):
    __tablename__ = "communication_history"

    id = Column(Integer, primary_key=True, index=True)
    enquiry_id = Column(Integer, ForeignKey("enquiries.id", ondelete="CASCADE"), nullable=False, index=True)
    type = Column(String(40), nullable=False)
    direction = Column(String(20), nullable=False, default="Incoming")
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    enquiry = relationship("Enquiry", back_populates="communications")


Base.metadata.create_all(bind=engine)


def migrate_existing_tables():
    """Add Task 2 columns safely without deleting existing enquiry records."""
    inspector = inspect(engine)
    if "enquiries" not in inspector.get_table_names():
        return

    existing = {col["name"] for col in inspector.get_columns("enquiries")}
    additions = {
        "customer_name": "VARCHAR(150)",
        "company": "VARCHAR(200)",
        "email": "VARCHAR(255)",
        "country": "VARCHAR(100)",
        "mobile": "VARCHAR(30)",
        "required_machine": "TEXT",
        "category": "VARCHAR(50)",
        "priority": "VARCHAR(20)",
        "status": "VARCHAR(30) NOT NULL DEFAULT 'New'",
        "email_subject": "VARCHAR(255)",
        "email_body": "TEXT",
        "last_communication_date": "TIMESTAMP WITH TIME ZONE",
        "suggested_team": "VARCHAR(80)",
        "assigned_team": "VARCHAR(80)",
        "assigned_salesperson": "VARCHAR(150)",
        "follow_up_date": "DATE",
        "lead_status": "VARCHAR(30) NOT NULL DEFAULT 'No Response'",
        "followup_notes": "TEXT",
        "ai_next_action": "TEXT",
    }
    with engine.begin() as connection:
        for name, sql_type in additions.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE enquiries ADD COLUMN {name} {sql_type}"))
        connection.execute(text("""
            UPDATE enquiries SET status = 'New'
            WHERE status IS NULL OR status NOT IN
            ('New', 'Under Review', 'Contacted', 'Qualified', 'Closed')
        """))
        connection.execute(text("""
            UPDATE enquiries SET lead_status = 'No Response'
            WHERE lead_status IS NULL OR lead_status NOT IN
            ('Interested', 'Not Interested', 'Negotiation', 'No Response')
        """))


migrate_existing_tables()

# ---------------------------------------------------------
# 3. Request / response models
# ---------------------------------------------------------
class EnquiryCreate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"


class EnquiryUpdate(BaseModel):
    customer_message: str = Field(min_length=5)
    source: str = "website"


class EnquiryStatusUpdate(BaseModel):
    status: Literal["New", "Under Review", "Contacted", "Qualified", "Closed"]


class EnquiryPriorityUpdate(BaseModel):
    priority: Literal["High", "Medium", "Low"]


class LeadStatusUpdate(BaseModel):
    lead_status: Literal["Interested", "Not Interested", "Negotiation", "No Response"]


class AssignmentUpdate(BaseModel):
    assigned_team: str = Field(min_length=1, max_length=80)
    assigned_salesperson: str | None = None


class FollowupUpdate(BaseModel):
    follow_up_date: date | None = None
    followup_notes: str | None = None


class CommunicationCreate(BaseModel):
    type: Literal["customer_response", "email_sent", "phone_call", "whatsapp", "meeting", "other"]
    notes: str = Field(min_length=1)
    lead_status: Literal["Interested", "Not Interested", "Negotiation", "No Response"] = "No Response"
    follow_up_date: date | None = None


class ExtractedDetails(BaseModel):
    customer_name: str | None = None
    company: str | None = None
    email: str | None = None
    country: str | None = None
    mobile: str | None = None
    required_machine: str | None = None


class EnquiryResponse(BaseModel):
    id: int
    customer_message: str
    source: str
    customer_name: str | None = None
    company: str | None = None
    email: str | None = None
    country: str | None = None
    mobile: str | None = None
    required_machine: str | None = None
    category: str | None = None
    priority: str | None = None
    status: str = "New"
    email_subject: str | None = None
    email_body: str | None = None
    created_at: datetime
    last_communication_date: datetime | None = None
    last_communication_at: datetime | None = None
    suggested_team: str | None = None
    assigned_team: str | None = None
    assigned_salesperson: str | None = None
    follow_up_date: date | None = None
    lead_status: str = "No Response"
    followup_notes: str | None = None
    ai_next_action: str | None = None
    model_config = ConfigDict(from_attributes=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_enquiry_or_404(db: Session, enquiry_id: int):
    enquiry = db.query(Enquiry).filter(Enquiry.id == enquiry_id).first()
    if not enquiry:
        raise HTTPException(status_code=404, detail="Enquiry not found")
    return enquiry


# ---------------------------------------------------------
# 4. Groq structured JSON helper and Task 1 AI functions
# ---------------------------------------------------------
def ask_ai_json(system_prompt: str, user_prompt: str, schema_name: str, schema: dict):
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        },
        temperature=0,
    )
    content = response.choices[0].message.content
    if not content:
        raise ValueError("AI returned an empty response")
    return json.loads(content)


DETAILS_SCHEMA = {
    "type": "object",
    "properties": {
        "customer_name": {"type": ["string", "null"]},
        "company": {"type": ["string", "null"]},
        "email": {"type": ["string", "null"]},
        "country": {"type": ["string", "null"]},
        "mobile": {"type": ["string", "null"]},
        "required_machine": {"type": ["string", "null"]},
    },
    "required": ["customer_name", "company", "email", "country", "mobile", "required_machine"],
    "additionalProperties": False,
}


def extract_customer_details(message: str) -> ExtractedDetails:
    data = ask_ai_json(
        "You extract customer details for Maharshi Udyog, a labelling and packaging machinery company. "
        "Extract only details explicitly supported by the enquiry. Never guess. Use null when missing.",
        message, "customer_details", DETAILS_SCHEMA,
    )
    return ExtractedDetails.model_validate(data)


def classify_enquiry(message: str) -> str:
    categories = ["New machine enquiry", "Spare parts enquiry", "Service enquiry", "General enquiry"]
    schema = {
        "type": "object",
        "properties": {"category": {"type": "string", "enum": categories}},
        "required": ["category"],
        "additionalProperties": False,
    }
    data = ask_ai_json(
        "Classify the customer's actual intention. New machine means purchase; Spare parts means "
        "replacement parts/accessories; Service means repair, maintenance, installation or technical "
        "support; General means general/company/product information. Do not classify by keywords alone.",
        message, "enquiry_category", schema,
    )
    return data["category"]


def assign_priority(message: str, category: str) -> str:
    schema = {
        "type": "object",
        "properties": {
            "priority": {"type": "string", "enum": ["High", "Medium", "Low"]},
            "reason": {"type": "string"},
        },
        "required": ["priority", "reason"],
        "additionalProperties": False,
    }
    data = ask_ai_json(
        "Assign sales priority. High: production stopped, urgent breakdown, immediate repair/parts "
        "or urgent deadline. Medium: genuine purchase interest, quotation, specifications or non-urgent "
        "service/parts. Low: general information/catalogue/company enquiries. Do not invent urgency.",
        f"Category: {category}\nCustomer enquiry: {message}", "enquiry_priority", schema,
    )
    return data["priority"]


TEAM_OPTIONS = [
    "Sales",
    "Spare Parts",
    "Service",
    "Technical"
]
TEAM_BY_CATEGORY = {
    "New machine enquiry": "Sales",
    "Spare parts enquiry": "Spare Parts",
    "Service enquiry": "Service",
    "General enquiry": "Sales",
}


def suggest_team(category: str, message: str) -> str:
    """Suggest a team using the AI category; the admin can override it."""
    allowed = ["Sales", "Spare Parts", "Service", "Technical"]
    schema = {
        "type": "object",
        "properties": {"team": {"type": "string", "enum": allowed}},
        "required": ["team"],
        "additionalProperties": False,
    }
    try:
        result = ask_ai_json(
            "Recommend the most suitable Maharshi Udyog team for this customer enquiry. "
            "Sales handles new machine purchase enquiries; Spare Parts handles parts/accessories; "
            "Service handles repair and maintenance; Technical handles detailed technical questions. "
            "Choose only one team.",
            f"Category: {category}\nEnquiry: {message}", "team_assignment", schema,
        )
        return result["team"]
    except Exception:
        # Keep enquiry processing available even if the team suggestion call fails.
        return TEAM_BY_CATEGORY.get(category, "Sales")



def generate_followup_email(enquiry: Enquiry):
    schema = {
        "type": "object",
        "properties": {
            "subject": {"type": "string"},
            "body": {"type": "string"}
        },
        "required": ["subject", "body"],
        "additionalProperties": False
    }

    data = ask_ai_json(
        """
        Write a concise, polite and professional follow-up email
        for Maharshi Udyog, a labelling and packaging machinery company.

        IMPORTANT EMAIL RULES:
        1. Write ONLY the main email content.
        2. Do NOT write Dear, Hello or any greeting.
        3. Do NOT write Best regards, Regards or any closing.
        4. Do NOT include an employee name or company signature.
        5. Do NOT include [Your Name].
        6. Do not invent prices, discounts, availability or delivery dates.
        7. Acknowledge the actual customer enquiry.
        8. Do not mention AI or priority.
        """,
        (
            f"Customer: {enquiry.customer_name}\n"
            f"Company: {enquiry.company}\n"
            f"Machine: {enquiry.required_machine}\n"
            f"Category: {enquiry.category}\n"
            f"Original enquiry: {enquiry.customer_message}"
        ),
        "followup_email",
        schema
    )

    body = data["body"].strip()

    # Remove any greeting generated by AI.
    lines = body.splitlines()

    while lines and (
        lines[0].strip().lower().startswith("dear ")
        or lines[0].strip().lower() in ["hello,", "hello", "hi,"]
    ):
        lines.pop(0)

    body = "\n".join(lines).strip()

    # Remove everything from the first AI-generated closing onward.
    closing_markers = [
        "best regards",
        "kind regards",
        "regards,",
        "regards",
        "sincerely,"
    ]

    lower_body = body.lower()

    positions = [
        lower_body.find(marker)
        for marker in closing_markers
        if lower_body.find(marker) != -1
    ]

    if positions:
        body = body[:min(positions)].strip()

    # Add exactly one greeting and one company signature.
    customer_name = (
        enquiry.customer_name.strip()
        if enquiry.customer_name
        else "Customer"
    )

    greeting = f"Dear {customer_name},"

    signature_lines = ["Best regards,", SENDER_NAME, "Maharshi Udyog"]
    if COMPANY_PHONE:
        signature_lines.append(f"Phone: {COMPANY_PHONE}")
    if SENDER_EMAIL:
        signature_lines.append(f"Email: {SENDER_EMAIL}")

    signature = "\n\n" + "\n".join(signature_lines)
    final_body = f"{greeting}\n\n{body}{signature}"

    return data["subject"], final_body

def process_enquiry(enquiry: Enquiry, db: Session):
    details = extract_customer_details(enquiry.customer_message)
    enquiry.customer_name = details.customer_name
    enquiry.company = details.company
    enquiry.email = details.email
    enquiry.country = details.country
    enquiry.mobile = details.mobile
    enquiry.required_machine = details.required_machine
    enquiry.category = classify_enquiry(enquiry.customer_message)
    enquiry.assigned_team = TEAM_BY_CATEGORY.get(enquiry.category, "Sales")
    enquiry.priority = assign_priority(enquiry.customer_message, enquiry.category)
    enquiry.suggested_team = suggest_team(enquiry.category, enquiry.customer_message)
    enquiry.email_subject, enquiry.email_body = generate_followup_email(enquiry)
    db.commit()
    db.refresh(enquiry)
    return enquiry


# ---------------------------------------------------------
# 5. Email sending via Resend
# ---------------------------------------------------------
def send_followup_email(recipient: str, subject: str, body: str):
    if not RESEND_API_KEY:
        raise ValueError("RESEND_API_KEY is missing in environment variables")
    if not SENDER_EMAIL:
        raise ValueError("SENDER_EMAIL is missing in environment variables")

    payload = json.dumps({
        "from": f"{SENDER_NAME} <{SENDER_EMAIL}>",
        "to": [recipient],
        "subject": subject,
        "text": body,
    }).encode("utf-8")
    request = Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "MaharshiUdyog/1.0",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=25) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Resend rejected the email: {detail}")
    except URLError as error:
        raise RuntimeError(f"Could not connect to email service: {error}")


def add_communication(
    db: Session,
    enquiry: Enquiry,
    comm_type: str,
    direction: str,
    message: str,
    *,
    lead_status: str | None = None,
    follow_up_date: date | None = None,
    update_follow_up_date: bool = False,
):
    """Save a communication and keep the enquiry's follow-up details in sync."""
    record = Communication(
        enquiry_id=enquiry.id,
        type=comm_type,
        direction=direction,
        message=message.strip(),
        created_at=datetime.now(timezone.utc),
    )

    db.add(record)
    enquiry.last_communication_date = record.created_at

    if lead_status is not None:
        enquiry.lead_status = lead_status
    if update_follow_up_date:
        enquiry.follow_up_date = follow_up_date

    db.commit()
    db.refresh(record)
    return record


# ---------------------------------------------------------
# 6. Basic routes and Task 1 enquiry endpoints
# ---------------------------------------------------------
@app.get("/")
def home():
    return {"message": "Maharshi Udyog AI Sales Enquiry & Follow-up System", "status": "running"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/db-check")
def db_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"database": "connected"}
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))


@app.get("/dashboard")
def dashboard():
    return FileResponse(BASE_DIR / "index.html")


@app.post("/enquiries", response_model=EnquiryResponse)
def create_enquiry(payload: EnquiryCreate, db: Session = Depends(get_db)):
    if not payload.customer_message.strip():
        raise HTTPException(status_code=400, detail="Enquiry cannot be empty")
    enquiry = Enquiry(
        customer_message=payload.customer_message.strip(),
        source=payload.source.strip() or "website",
        created_at=datetime.now(timezone.utc),
        lead_status="No Response",
    )
    db.add(enquiry)
    db.commit()
    db.refresh(enquiry)
    try:
        process_enquiry(enquiry, db)
    except Exception as error:
        db.rollback()
        db.refresh(enquiry)
        raise HTTPException(
            status_code=502,
            detail={"message": "Enquiry was saved, but AI processing failed.", "enquiry_id": enquiry.id, "error": str(error)},
        )
    return enquiry


@app.get("/enquiries", response_model=list[EnquiryResponse])
def get_all_enquiries(db: Session = Depends(get_db)):
    return db.query(Enquiry).order_by(Enquiry.id.desc()).all()


@app.get("/enquiries/{enquiry_id}", response_model=EnquiryResponse)
def get_one_enquiry(enquiry_id: int, db: Session = Depends(get_db)):
    return get_enquiry_or_404(db, enquiry_id)


@app.put("/enquiries/{enquiry_id}", response_model=EnquiryResponse)
def update_enquiry(enquiry_id: int, payload: EnquiryUpdate, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.customer_message = payload.customer_message.strip()
    enquiry.source = payload.source.strip() or "website"
    for field in ["customer_name", "company", "email", "country", "mobile", "required_machine",
                  "category", "priority", "email_subject", "email_body", "suggested_team"]:
        setattr(enquiry, field, None)
    db.commit()
    try:
        process_enquiry(enquiry, db)
    except Exception as error:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"AI processing failed: {error}")
    return enquiry


@app.patch("/enquiries/{enquiry_id}/status", response_model=EnquiryResponse)
def update_enquiry_status(enquiry_id: int, payload: EnquiryStatusUpdate, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.status = payload.status
    db.commit()
    db.refresh(enquiry)
    return enquiry


@app.patch("/enquiries/{enquiry_id}/priority", response_model=EnquiryResponse)
def update_enquiry_priority(enquiry_id: int, payload: EnquiryPriorityUpdate, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.priority = payload.priority
    db.commit()
    db.refresh(enquiry)
    return enquiry


@app.delete("/enquiries/{enquiry_id}")
def delete_enquiry(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    db.delete(enquiry)
    db.commit()
    return {"message": "Enquiry deleted successfully", "id": enquiry_id}


@app.post("/enquiries/{enquiry_id}/extract", response_model=EnquiryResponse)
def retry_processing(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    try:
        return process_enquiry(enquiry, db)
    except Exception as error:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"AI processing failed: {error}")


@app.get("/enquiries/{enquiry_id}/email")
def get_enquiry_email(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    return {
        "enquiry_id": enquiry.id, "recipient": enquiry.email,
        "subject": enquiry.email_subject, "body": enquiry.email_body,
    }


@app.post("/enquiries/{enquiry_id}/send-email")
def send_enquiry_email(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    if not enquiry.email:
        raise HTTPException(status_code=400, detail="Customer email address was not found.")
    if not enquiry.email_subject or not enquiry.email_body:
        raise HTTPException(status_code=400, detail="Follow-up email has not been generated.")
    try:
        result = send_followup_email(enquiry.email, enquiry.email_subject, enquiry.email_body)
        add_communication(db, enquiry, "email_sent", "Outgoing", enquiry.email_body)
        return {"message": "Follow-up email sent successfully", "recipient": enquiry.email, "email_id": result.get("id")}
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Email sending failed: {error}")


# ---------------------------------------------------------
# 7. Task 2: Team assignment, follow-up and lead management
# ---------------------------------------------------------
@app.get("/teams")
def get_teams():
    return {"teams": TEAM_OPTIONS}


@app.patch("/enquiries/{enquiry_id}/assignment", response_model=EnquiryResponse)
def update_assignment(enquiry_id: int, payload: AssignmentUpdate, db: Session = Depends(get_db)):
    allowed = {"Sales", "Spare Parts", "Service", "Technical"}
    if payload.assigned_team not in allowed:
        raise HTTPException(status_code=400, detail=f"Team must be one of: {', '.join(sorted(allowed))}")
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.assigned_team = payload.assigned_team
    enquiry.assigned_salesperson = payload.assigned_salesperson.strip() if payload.assigned_salesperson else None
    db.commit()
    db.refresh(enquiry)
    return enquiry


@app.patch("/enquiries/{enquiry_id}/follow-up", response_model=EnquiryResponse)
def update_followup(enquiry_id: int, payload: FollowupUpdate, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.follow_up_date = payload.follow_up_date
    if payload.followup_notes is not None:
        enquiry.followup_notes = payload.followup_notes
    db.commit()
    db.refresh(enquiry)
    return enquiry


@app.patch("/enquiries/{enquiry_id}/lead-status", response_model=EnquiryResponse)
def update_lead_status(enquiry_id: int, payload: LeadStatusUpdate, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    enquiry.lead_status = payload.lead_status
    db.commit()
    db.refresh(enquiry)
    return enquiry


@app.post("/enquiries/{enquiry_id}/communications")
def record_communication(enquiry_id: int, payload: CommunicationCreate, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    direction = "Incoming" if payload.type == "customer_response" else "Outgoing"
    record = add_communication(
        db,
        enquiry,
        payload.type,
        direction,
        payload.notes,
        lead_status=payload.lead_status,
        follow_up_date=payload.follow_up_date,
        update_follow_up_date=True,
    )
    return {
        "message": "Communication recorded successfully",
        "communication_id": record.id,
        "last_communication_at": enquiry.last_communication_date,
        "lead_status": enquiry.lead_status,
        "follow_up_date": enquiry.follow_up_date,
    }


@app.get("/enquiries/{enquiry_id}/communications")
def get_communications(enquiry_id: int, db: Session = Depends(get_db)):
    get_enquiry_or_404(db, enquiry_id)
    records = db.query(Communication).filter(
        Communication.enquiry_id == enquiry_id
    ).order_by(Communication.created_at.desc()).all()
    return [{
        "id": row.id, "enquiry_id": row.enquiry_id, "type": row.type,
        "direction": row.direction, "message": row.message, "created_at": row.created_at,
    } for row in records]


@app.post("/enquiries/{enquiry_id}/suggest-next-action")
def suggest_next_action(enquiry_id: int, db: Session = Depends(get_db)):
    enquiry = get_enquiry_or_404(db, enquiry_id)
    history = db.query(Communication).filter(
        Communication.enquiry_id == enquiry_id
    ).order_by(Communication.created_at.asc()).all()
    conversation = "\n".join(
        f"{item.created_at.isoformat()} | {item.direction} | {item.type}: {item.message}"
        for item in history
    )
    schema = {
        "type": "object",
        "properties": {"next_action": {"type": "string"}},
        "required": ["next_action"],
        "additionalProperties": False,
    }
    try:
        result = ask_ai_json(
            "You are a practical sales assistant for Maharshi Udyog. Recommend one specific, realistic "
            "next action based only on the enquiry and conversation history. Do not invent promises, prices "
            "or product facts. If there is no history, recommend a sensible first follow-up.",
            f"Customer enquiry: {enquiry.customer_message}\nLead status: {enquiry.lead_status}\n"
            f"Conversation history:\n{conversation or 'No communication history recorded.'}",
            "sales_next_action", schema,
        )
        enquiry.ai_next_action = result["next_action"]
        db.commit()
        return {"next_action": enquiry.ai_next_action}
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Could not generate AI suggestion: {error}")


@app.get("/follow-ups")
def get_followups(db: Session = Depends(get_db)):
    return db.query(Enquiry).filter(
        Enquiry.lead_status != "Not Interested"
    ).order_by(Enquiry.follow_up_date.asc().nullslast(), Enquiry.id.desc()).all()


@app.get("/reports/daily-follow-ups")
def daily_followup_report(report_date: date | None = Query(default=None, alias="date"), db: Session = Depends(get_db)):
    selected_date = report_date or date.today()
    rows = db.query(Enquiry).filter(
        Enquiry.follow_up_date <= selected_date,
        Enquiry.lead_status != "Not Interested",
    ).order_by(Enquiry.follow_up_date.asc()).all()
    items = []
    for item in rows:
        items.append({
            "id": item.id,
            "customer_name": item.customer_name,
            "company": item.company,
            "email": item.email,
            "assigned_team": item.assigned_team,
            "assigned_salesperson": item.assigned_salesperson,
            "follow_up_date": item.follow_up_date,
            "lead_status": item.lead_status,
            "is_overdue": bool(item.follow_up_date and item.follow_up_date < selected_date),
        })
    return {"date": selected_date, "count": len(items), "items": items}


@app.get("/reports/follow-up-summary")
def followup_summary(db: Session = Depends(get_db)):
    today = date.today()
    active = db.query(Enquiry).filter(Enquiry.lead_status != "Not Interested").all()
    return {
        "due_today": sum(1 for x in active if x.follow_up_date == today),
        "overdue": sum(1 for x in active if x.follow_up_date and x.follow_up_date < today),
        "interested": sum(1 for x in active if x.lead_status == "Interested"),
        "no_response": sum(1 for x in active if x.lead_status == "No Response"),
    }
