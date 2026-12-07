# backend/app/models.py
from __future__ import annotations

from datetime import datetime, date
from enum import Enum as PyEnum
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    Column,
    String,
    Text,
    Enum,
    Integer,
    DateTime,
    Boolean,
    ForeignKey,
    UniqueConstraint,
    Date,
)
from sqlalchemy.orm import relationship

from .db import Base


# --------- helpers ---------

def gen_uuid() -> str:
    """Generate a UUID4 string for primary keys."""
    return str(uuid4())


# ---------- Enums ----------

class UserRole(str, PyEnum):
    user = "user"
    admin = "admin"


class VisaStatus(str, PyEnum):
    none = "none"
    F1 = "F1"
    J1 = "J1"
    H1B = "H1B"
    Other = "Other"


class QType(str, PyEnum):
    single_choice = "single_choice"
    multi_choice = "multi_choice"
    short_text = "short_text"
    # 预留给以后：长文本 / 量表 / 国家选择 / 技能选择
    # long_text = "long_text"
    # scale = "scale"
    # country = "country"
    # skills = "skills"


# ---------- Core user / auth ----------

class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_uuid)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=True)
    name = Column(String, nullable=True)      # Full Name
    username = Column(String, unique=True, nullable=True)  # User Name
    role = Column(Enum(UserRole), nullable=False, default=UserRole.user)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    profile = relationship("UserProfile", uselist=False, back_populates="user")
    auth_sessions = relationship(
        "AuthSession", back_populates="user", cascade="all, delete-orphan"
    )
    onboarding_responses = relationship(
        "OnboardingResponse", back_populates="user", cascade="all, delete-orphan"
    )
    user_skills = relationship(
        "UserSkill", back_populates="user", cascade="all, delete-orphan"
    )
    career_stage_history = relationship(
        "CareerStageHistory", back_populates="user", cascade="all, delete-orphan"
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id = Column(String, primary_key=True, default=gen_uuid)

    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    refresh_token = Column(Text, unique=True, nullable=False)
    user_agent = Column(Text, nullable=True)
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)

    user = relationship("User", back_populates="auth_sessions")


class EmailVerification(Base):
    __tablename__ = "email_verifications"

    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_sent_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    verified_at = Column(DateTime, nullable=True)

    user = relationship("User")


# ---------- Onboarding flow ----------

class OnboardingFlow(Base):
    __tablename__ = "onboarding_flows"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String, unique=True, nullable=False)
    title = Column(String, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)

    questions = relationship(
        "OnboardingQuestion", back_populates="flow", cascade="all, delete-orphan"
    )


class OnboardingQuestion(Base):
    __tablename__ = "onboarding_questions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    flow_id = Column(Integer, ForeignKey("onboarding_flows.id", ondelete="CASCADE"), nullable=False)
    step_order = Column(Integer, nullable=False)
    code = Column(String, nullable=False)
    label = Column(Text, nullable=False)
    type = Column(Enum(QType), nullable=False)
    is_required = Column(Boolean, nullable=False, default=True)

    flow = relationship("OnboardingFlow", back_populates="questions")
    options = relationship(
        "OnboardingOption", back_populates="question", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("flow_id", "code", name="uq_onboarding_question_flow_code"),
    )


class OnboardingOption(Base):
    __tablename__ = "onboarding_options"

    id = Column(Integer, primary_key=True, autoincrement=True)
    question_id = Column(
        Integer, ForeignKey("onboarding_questions.id", ondelete="CASCADE"), nullable=False
    )
    value = Column(String, nullable=False)
    label = Column(String, nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)

    question = relationship("OnboardingQuestion", back_populates="options")


class OnboardingResponse(Base):
    __tablename__ = "onboarding_responses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    question_id = Column(
        Integer, ForeignKey("onboarding_questions.id", ondelete="CASCADE"), nullable=False
    )
    answer_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    user = relationship("User", back_populates="onboarding_responses")
    question = relationship("OnboardingQuestion")

    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_onboarding_response_user_question"),
    )


# ---------- Profile / skills ----------

class UserProfile(Base):
    __tablename__ = "user_profiles"

    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Basic personal info
    date_of_birth = Column(Date, nullable=True)
    headline = Column(String, nullable=True)
    about_you = Column(Text, nullable=True)

    # Education & background from onboarding
    major_of_study = Column(String, nullable=True)
    interested_work_professions = Column(Text, nullable=True)
    goals_objectives = Column(Text, nullable=True)
    learning_progress = Column(Text, nullable=True)
    learning_achievement = Column(Text, nullable=True)
    commitment_level = Column(String, nullable=True)
    current_career_stage = Column(String, nullable=True)

    # Location & immigration
    country = Column(String, nullable=True)
    state = Column(String, nullable=True)
    current_city = Column(String, nullable=True)
    visa = Column(Enum(VisaStatus), nullable=False, default=VisaStatus.none)

    # Career targets / learning prefs
    target_role = Column(String, nullable=True)
    target_industry = Column(String, nullable=True)
    years_experience = Column(Integer, nullable=True)
    learning_style = Column(String, nullable=True)
    ai_readiness_score = Column(Integer, nullable=True)

    # Legacy free-form field
    about_me = Column(Text, nullable=True)

    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="profile")


class Skill(Base):
    __tablename__ = "skills"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False)

    user_skills = relationship("UserSkill", back_populates="skill", cascade="all, delete-orphan")


class UserSkill(Base):
    __tablename__ = "user_skills"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="CASCADE"), nullable=False)
    level = Column(Integer, nullable=True)

    user = relationship("User", back_populates="user_skills")
    skill = relationship("Skill", back_populates="user_skills")

    __table_args__ = (
        UniqueConstraint("user_id", "skill_id", name="uq_user_skill_user_skill"),
    )


class CareerStageHistory(Base):
    __tablename__ = "career_stage_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    stage = Column(String, nullable=False)
    changed_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="career_stage_history")


# ---------- Public forms / leads ----------

class ContactSubmission(Base):
    __tablename__ = "contact_submissions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    phone = Column(String(30), nullable=True)
    hear_about = Column(String(100), nullable=True)
    service_interest = Column(String(255), nullable=True)
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class SyllabusLead(Base):
    __tablename__ = "syllabus_leads"
    id = Column(Integer, primary_key=True, autoincrement=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class CareerLabApplication(Base):
    __tablename__ = "career_lab_applications"
    id = Column(Integer, primary_key=True, autoincrement=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    raw_data = Column(Text, nullable=True)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class LuminaTestUser(Base):
    """Lumina sim registrants collected before the Stakeholder Kickoff Call."""

    __tablename__ = "lumina_test_users"

    id = Column(String, primary_key=True, default=gen_uuid)
    full_name = Column(String(200), nullable=False)
    email = Column(String(255), nullable=False, unique=True, index=True)
    subscribed = Column(Boolean, nullable=False, default=False)
    terms_accepted_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class OnboardingPreCache(Base):
    __tablename__ = "onboarding_pre_cache"
    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), unique=True, nullable=False, index=True)
    answers_json = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    user_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)


class PaymentOrder(Base):
    """Career Lab / bootcamp checkout order. Filled by Stripe or PayPal."""

    __tablename__ = "payment_orders"

    id = Column(String, primary_key=True, default=gen_uuid)
    order_number = Column(String(16), unique=True, nullable=False, index=True)
    product_id = Column(String(80), nullable=False, index=True)
    product_name = Column(String(255), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    currency = Column(String(8), nullable=False, default="USD")
    method = Column(String(32), nullable=False)
    status = Column(String(24), nullable=False, default="pending", index=True)
    customer_email = Column(String(255), nullable=False, index=True)
    first_name = Column(String(100), nullable=False, default="Student")
    payment_method_display = Column(String(120), nullable=True)
    provider = Column(String(24), nullable=False)
    stripe_session_id = Column(String(255), nullable=True, index=True)
    stripe_payment_intent_id = Column(String(255), nullable=True, index=True)
    paypal_order_id = Column(String(64), nullable=True, index=True)
    provider_ref = Column(String(255), nullable=True)
    email_sent_at = Column(DateTime, nullable=True)
    paid_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class JobSimUser(Base):
    """Job Simulation registrants."""

    __tablename__ = "job_sim_users"

    id = Column(String, primary_key=True, default=gen_uuid)
    full_name = Column(String(200), nullable=False)
    email = Column(String(255), nullable=False, unique=True, index=True)
    subscribed = Column(Boolean, nullable=False, default=False)
    terms_accepted_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    email_verified_at = Column(DateTime, nullable=True)
    captcha_passed_at = Column(DateTime, nullable=True)
    last_llm_at = Column(DateTime, nullable=True)
    gate_issued_at = Column(DateTime, nullable=True)
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class JobSimSession(Base):
    """A registrant's saved simulation and its optional results."""

    __tablename__ = "job_sim_sessions"
    __table_args__ = (
        CheckConstraint("difficulty IN ('easy', 'medium', 'hard')", name="ck_job_sim_difficulty"),
        CheckConstraint("status IN ('in_progress', 'completed')", name="ck_job_sim_status"),
    )

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(
        String, ForeignKey("job_sim_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_title = Column(String(200), nullable=False)
    project_title = Column(String(255), nullable=False)
    difficulty = Column(String(16), nullable=False)
    project_json = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="in_progress")
    results_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False, index=True
    )


class JobSimExploreCatalog(Base):
    """Global Path B career explorations (not bound to a user). Max 3 per direction."""

    __tablename__ = "job_sim_explore_catalog"
    __table_args__ = (
        UniqueConstraint("direction_key", "slot_index", name="uq_job_sim_explore_slot"),
        CheckConstraint("slot_index >= 1 AND slot_index <= 3", name="ck_job_sim_explore_slot"),
    )

    id = Column(String, primary_key=True, default=gen_uuid)
    direction_key = Column(String(120), nullable=False, index=True)
    display_title = Column(String(200), nullable=False)
    source_query = Column(String(255), nullable=False, default="")
    career_json = Column(Text, nullable=False)
    slot_index = Column(Integer, nullable=False)
    disabled_at = Column(DateTime, nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class JobSimLlmUsage(Base):
    """Per-user UTC-day LLM call counter (A1-b / A2: ~1 session/day)."""

    __tablename__ = "job_sim_llm_usage"
    __table_args__ = (UniqueConstraint("user_id", "day_utc", name="uq_job_sim_llm_usage_day"),)

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(
        String, ForeignKey("job_sim_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    day_utc = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    call_count = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class JobSimRevocation(Base):
    """Manual LLM revoke list (D16-b). No admin UI in D17-c MVP."""

    __tablename__ = "job_sim_revocations"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, nullable=True, index=True)
    email = Column(String(255), nullable=True, index=True)
    reason = Column(String(255), nullable=False, default="")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class JobSimOtpChallenge(Base):
    """Email OTP before first LLM (D14-c)."""

    __tablename__ = "job_sim_otp_challenges"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(
        String, ForeignKey("job_sim_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash = Column(String(64), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class JobSimAlertSent(Base):
    """Dedup table so each alert rule fires at most once per day (F20-b)."""

    __tablename__ = "job_sim_alert_sent"
    __table_args__ = (UniqueConstraint("rule_key", "day_utc", name="uq_job_sim_alert_day"),)

    id = Column(String, primary_key=True, default=gen_uuid)
    rule_key = Column(String(80), nullable=False)
    day_utc = Column(String(10), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
