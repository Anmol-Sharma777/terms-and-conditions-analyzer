import os
import re
import json
import time
import logging
from pathlib import Path
from datetime import datetime

from flask import Flask, render_template, request, jsonify, session
from dotenv import load_dotenv
import requests
import tempfile
from pathlib import Path
load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-only-secret-change-me")

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-120b"
UPLOAD_DIR = Path(tempfile.gettempdir()) / "tc_analyzer_uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("terms-analyzer")

RISK_PATTERNS = {
    "Automatic renewal": [
        r"automatically renew", r"auto[- ]renew", r"automatic renewal",
        r"renew[s]? automatically", r"continues? until cancelled"
    ],
    "Unilateral changes": [
        r"may (?:modify|change|amend|update).{0,80}terms",
        r"reserve[s]? the right to (?:modify|change|amend|update)",
        r"subject to change at any time"
    ],
    "Broad liability limitation": [
        r"limitation of liability", r"limit(?:s|ation)? .{0,40}liability",
        r"shall not be liable", r"no liability", r"disclaim(?:s|er)? .{0,40}warrant"
    ],
    "Indemnification": [
        r"indemnif(?:y|ies|ication)", r"hold harmless",
        r"defend .{0,40}against claims"
    ],
    "Arbitration / class-action waiver": [
        r"binding arbitration", r"arbitrat(?:e|ion)", r"class action waiver",
        r"waive.{0,40}class action", r"jury trial waiver"
    ],
    "Data collection and sharing": [
        r"collect .{0,60}(?:personal|user) (?:data|information)",
        r"share .{0,60}(?:personal|user) (?:data|information)",
        r"third[- ]part(?:y|ies).{0,60}(?:data|information)",
        r"data sharing", r"tracking technologies", r"cookies"
    ],
    "Termination at discretion": [
        r"terminate .{0,60}at any time", r"terminate .{0,60}without notice",
        r"suspend .{0,60}at any time", r"right to terminate"
    ],
    "IP assignment / license": [
        r"assign .{0,60}intellectual property", r"irrevocable.{0,40}license",
        r"royalty[- ]free.{0,40}license", r"worldwide.{0,40}license",
        r"perpetual.{0,40}license"
    ],
    "Governing law / venue": [
        r"governing law", r"jurisdiction", r"venue", r"exclusive jurisdiction"
    ],
    "Payment / fees": [
        r"fees?", r"charges?", r"subscription", r"billing", r"payment",
        r"non[- ]refundable", r"price change"
    ],
    "Content ownership / user content": [
        r"user content", r"user[- ]generated content", r"content you submit",
        r"ownership of content", r"license to your content"
    ],
}

HIGH_RISK_TERMS = {
    "Unilateral changes",
    "Broad liability limitation",
    "Arbitration / class-action waiver",
    "Termination at discretion",
    "IP assignment / license",
}

MEDIUM_RISK_TERMS = {
    "Automatic renewal",
    "Indemnification",
    "Data collection and sharing",
    "Payment / fees",
    "Content ownership / user content",
}


def clean_text(value: str) -> str:
    value = value or ""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def split_sentences(text: str):
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    rough = re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9“\"'(])", text)
    return [s.strip() for s in rough if len(s.strip()) >= 25]


def extract_key_terms(text: str):
    findings = []
    lowered = text.lower()

    for category, patterns in RISK_PATTERNS.items():
        matched_sentences = []
        for sentence in split_sentences(text):
            sentence_lower = sentence.lower()
            if any(re.search(pattern, sentence_lower) for pattern in patterns):
                matched_sentences.append(sentence[:350] + ("..." if len(sentence) > 350 else ""))

        if matched_sentences:
            severity = "high" if category in HIGH_RISK_TERMS else (
                "medium" if category in MEDIUM_RISK_TERMS else "low"
            )
            findings.append({
                "category": category,
                "severity": severity,
                "matches": len(matched_sentences),
                "examples": matched_sentences[:3],
            })

    findings.sort(key=lambda x: ({"high": 0, "medium": 1, "low": 2}[x["severity"]], -x["matches"]))
    return findings


def calculate_risk(findings):
    score = 0
    for finding in findings:
        weight = {"high": 18, "medium": 9, "low": 4}[finding["severity"]]
        score += weight + min(finding["matches"], 4)

    score = min(score, 100)
    if score >= 65:
        level = "High"
    elif score >= 35:
        level = "Medium"
    elif score > 0:
        level = "Low"
    else:
        level = "Minimal"
    return score, level


def readability_stats(text: str):
    words = re.findall(r"\b[\w'-]+\b", text)
    sentences = [s for s in re.split(r"[.!?]+", text) if s.strip()]
    syllables = 0

    for word in words:
        vowels = len(re.findall(r"[aeiouy]+", word.lower()))
        syllables += max(1, vowels)

    word_count = len(words)
    sentence_count = max(len(sentences), 1)
    avg_words = word_count / sentence_count
    avg_syllables = syllables / max(word_count, 1)

    flesch = 206.835 - (1.015 * avg_words) - (84.6 * avg_syllables)
    return {
        "word_count": word_count,
        "sentence_count": len(sentences),
        "avg_sentence_length": round(avg_words, 1),
        "flesch_reading_ease": round(max(0, min(flesch, 100)), 1),
    }


def build_analysis_prompt(text: str):
    return f"""You are a consumer-protection legal technology assistant.

Analyze the following Terms and Conditions text. Do not provide legal advice.
Identify important obligations, rights, risks, and unusual clauses.

Return ONLY valid JSON with this exact structure:
{{
  "plain_english_summary": "A clear 150-250 word consumer-friendly summary",
  "key_obligations": ["Obligation 1", "Obligation 2"],
  "user_rights": ["Right 1", "Right 2"],
  "major_risks": ["Risk 1", "Risk 2"],
  "missing_or_unclear": ["Issue 1", "Issue 2"],
  "recommended_questions": ["Question 1", "Question 2"]
}}

Terms and Conditions:
\"\"\"
{text[:12000]}
\"\"\"
"""


def call_groq(api_key: str, model: str, text: str):
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You analyze website terms and conditions for consumers. Be precise, neutral, and return valid JSON only."
            },
            {"role": "user", "content": build_analysis_prompt(text)}
        ],
        "temperature": 0.2,
        "max_tokens": 2200,
        "response_format": {"type": "json_object"}
    }

    response = requests.post(
        GROQ_API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        },
        json=payload,
        timeout=90
    )

    if response.status_code != 200:
        detail = response.text[:500]
        logger.warning("Groq API error %s: %s", response.status_code, detail)
        raise RuntimeError(f"Groq API returned HTTP {response.status_code}. Check the API key, model ID, and quota.")

    data = response.json()
    content = data["choices"][0]["message"]["content"]
    return json.loads(content)


def validate_ai_result(result):
    if not isinstance(result, dict):
        raise ValueError("Groq returned an unexpected response format.")

    normalized = {
        "plain_english_summary": str(result.get("plain_english_summary", "")).strip(),
        "key_obligations": result.get("key_obligations", []) or [],
        "user_rights": result.get("user_rights", []) or [],
        "major_risks": result.get("major_risks", []) or [],
        "missing_or_unclear": result.get("missing_or_unclear", []) or [],
        "recommended_questions": result.get("recommended_questions", []) or [],
    }

    for field in ["key_obligations", "user_rights", "major_risks", "missing_or_unclear", "recommended_questions"]:
        if not isinstance(normalized[field], list):
            normalized[field] = []
        normalized[field] = [str(item) for item in normalized[field]][:12]

    return normalized


def extract_uploaded_text(file):
    filename = file.filename or ""
    extension = Path(filename).suffix.lower()

    if extension == ".txt":
        return file.read().decode("utf-8", errors="ignore")

    if extension == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(file)
            return "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as exc:
            raise ValueError("PDF extraction failed. Install pypdf or upload a .txt file.") from exc

    if extension in {".docx"}:
        try:
            from docx import Document
            document = Document(file)
            return "\n".join(paragraph.text for paragraph in document.paragraphs)
        except Exception as exc:
            raise ValueError("DOCX extraction failed. Install python-docx or upload a .txt file.") from exc

    raise ValueError("Unsupported file type. Upload a .txt, .pdf, or .docx file.")


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
        result=None,
        error=None,
        default_model=DEFAULT_MODEL,
        has_server_key=bool(os.getenv("GROQ_API_KEY"))
    )


@app.route("/analyze", methods=["POST"])
def analyze():
    text = request.form.get("terms_text", "")
    uploaded_file = request.files.get("terms_file")
    groq_key = (request.form.get("groq_api_key") or "").strip()
    model = (request.form.get("model") or DEFAULT_MODEL).strip()
    use_ai = request.form.get("use_ai") == "on"

    try:
        if uploaded_file and uploaded_file.filename:
            text = extract_uploaded_text(uploaded_file)

        text = clean_text(text)

        if len(text) < 200:
            raise ValueError("Please provide at least 200 characters of Terms and Conditions text.")

        if len(text) > 200000:
            text = text[:200000]

        findings = extract_key_terms(text)
        risk_score, risk_level = calculate_risk(findings)
        stats = readability_stats(text)

        ai_result = None
        ai_error = None

        if use_ai:
            api_key = groq_key or os.getenv("GROQ_API_KEY", "")
            if not api_key:
                ai_error = "Enter your Groq API key or set GROQ_API_KEY in your environment."
            else:
                try:
                    raw_result = call_groq(api_key, model, text)
                    ai_result = validate_ai_result(raw_result)
                except (json.JSONDecodeError, ValueError) as exc:
                    ai_error = f"Groq response could not be parsed: {exc}"
                except requests.exceptions.Timeout:
                    ai_error = "Groq request timed out. Try a shorter document or retry."
                except requests.exceptions.RequestException as exc:
                    ai_error = f"Could not reach Groq: {exc}"
                except RuntimeError as exc:
                    ai_error = str(exc)

        result = {
            "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
            "character_count": len(text),
            "risk_score": risk_score,
            "risk_level": risk_level,
            "findings": findings,
            "readability": stats,
            "ai_result": ai_result,
            "ai_error": ai_error,
            "model_used": model if ai_result else None,
        }

        return render_template(
            "index.html",
            result=result,
            error=None,
            terms_text=text,
            default_model=model,
            has_server_key=bool(os.getenv("GROQ_API_KEY"))
        )

    except ValueError as exc:
        return render_template(
            "index.html",
            result=None,
            error=str(exc),
            terms_text=text,
            default_model=model,
            has_server_key=bool(os.getenv("GROQ_API_KEY"))
        )

    except Exception:
        logger.exception("Unexpected analysis failure")
        return render_template(
            "index.html",
            result=None,
            error="An unexpected error occurred. Please try again.",
            terms_text=text,
            default_model=model,
            has_server_key=bool(os.getenv("GROQ_API_KEY"))
        )


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "terms-conditions-analyzer"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=False)
