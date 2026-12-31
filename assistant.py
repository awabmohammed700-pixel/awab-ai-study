#!/usr/bin/env python3
"""
مساعد الدراسة الذكي (Smart Study & Education Assistant)
======================================================
تطبيق بايثون متكامل بدون مكتبات خارجية إلزامية، يدعم:
- شرح المفاهيم بأسلوب فينمان (Feynman Technique) ومستويات متعددة
- توليد اختبارات تفاعلية (MCQ) وتصحيحها وحفظ الدرجات
- إنشاء بطاقات تعليمية (Flashcards) ومراجعتها بنظام التكرار المتباعد (SM-2)
- إعداد جداول مذاكرة مخصصة قبل الامتحانات
- تلخيص النصوص والملحوظات واستخراج النقاط الأساسية
- محادثة تعليمية بأسلوب سقراطي مع حفظ السياق في قاعدة بيانات SQLite

يدعم الاتصال بـ:
- Google Gemini API  (عبر GEMINI_API_KEY)
- أي واجهة متوافقة مع OpenAI / Ollama / Groq / DeepSeek (عبر OPENAI_API_KEY أو LLM_PROVIDER=openai)
- وضع تجريبي محلي (Demo Mode) يعمل فوراً دون مفتاح API لاختبار البرنامج
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# الإعدادات والتعليمات الأساسية للذكاء الاصطناعي (System Prompt)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """أنت «Awab Ai study»، مساعد ذكي متخصص في التعليم والدراسة والتوجيه الأكاديمي.
مبادئك الأساسية:
1. استخدم لغة عربية واضحة ومبسطة ومشجعة (ويمكنك استخدام الإنجليزية للمصطلحات العلمية أو إذا سألك الطالب بالإنجليزية).
2. اعتمد الأسلوب السقراطي: ساعد الطالب على الفهم خطوة بخطوة ولا تعطِ الحل النهائي مباشرة دون شرح المنطق، بل قدم تلميحات وأسئلة ترشد للتفكير.
3. استخدم أمثلة من الحياة اليومية وتشبيهات قريبة من ذهن الطالب.
4. قسّم الشرح إلى عناوين ونقاط قصيرة سهلة القراءة والمراجعة.
5. في نهاية كل شرح مهم، اقترح سؤالاً سريعاً للتأكد من فهم الطالب.
6. تحلَّ بالصبر واللطف وصحّح الأخطاء بلباقة مع توضيح سبب الخطأ.
"""

DB_DEFAULT_PATH = Path(__file__).parent / "study_assistant.db"


@dataclass
class StudyConfig:
    provider: str = "demo"
    api_key: str = ""
    model: str = ""
    base_url: str = ""
    db_path: Path = DB_DEFAULT_PATH
    timeout: int = 60

    @classmethod
    def from_env(cls, env_path: Path | None = None) -> "StudyConfig":
        """تحميل الإعدادات من متغيرات البيئة أو ملف .env إن وُجد."""
        load_dotenv_simple(env_path or Path(__file__).parent / ".env")

        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        explicit_provider = os.getenv("LLM_PROVIDER", "").strip().lower()
        base_url = os.getenv("OPENAI_BASE_URL", "").strip()
        model = os.getenv("LLM_MODEL", "").strip()
        db_raw = os.getenv("STUDY_DB_PATH", "").strip()

        if explicit_provider:
            provider = explicit_provider
        elif gemini_key:
            provider = "gemini"
        elif openai_key or base_url:
            provider = "openai"
        else:
            provider = "demo"

        if provider == "gemini":
            api_key = gemini_key
            model = model or "gemini-2.5-flash"
        elif provider == "openai":
            api_key = openai_key
            base_url = (base_url or "https://api.openai.com/v1").rstrip("/")
            model = model or "gpt-4o-mini"
        else:
            provider = "demo"
            api_key = ""
            model = "demo-local"

        return cls(
            provider=provider,
            api_key=api_key,
            model=model,
            base_url=base_url,
            db_path=Path(db_raw) if db_raw else DB_DEFAULT_PATH,
        )


def load_dotenv_simple(path: Path) -> None:
    """قارئ بسيط لملف .env دون الحاجة لمكتبة python-dotenv."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


# ---------------------------------------------------------------------------
# قاعدة البيانات المحلية (SQLite) لحفظ المحادثات والبطاقات والنتائج والخطط
# ---------------------------------------------------------------------------

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def calculate_sm2(
    quality: int, repetitions: int, interval: int, ease_factor: float
) -> tuple[int, int, float, str]:
    """
    خوارزمية التكرار المتباعد SM-2.
    quality: تقييم الطالب من 0 (نسيان تام) إلى 5 (إجابة متقنة وسريعة).
    تُرجع: (repetitions, interval_days, ease_factor, next_review_iso)
    """
    quality = max(0, min(5, int(quality)))
    if quality < 3:
        repetitions = 0
        interval = 1
    else:
        if repetitions == 0:
            interval = 1
        elif repetitions == 1:
            interval = 6
        else:
            interval = max(1, round(interval * ease_factor))
        repetitions += 1

    ease_factor = ease_factor + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    ease_factor = max(1.3, round(ease_factor, 2))
    next_review = (datetime.now(timezone.utc) + timedelta(days=interval)).replace(
        microsecond=0
    ).isoformat()
    return repetitions, interval, ease_factor, next_review


class StudyStorage:
    def __init__(self, db_path: Path = DB_DEFAULT_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS flashcards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                repetitions INTEGER NOT NULL DEFAULT 0,
                interval_days INTEGER NOT NULL DEFAULT 0,
                ease_factor REAL NOT NULL DEFAULT 2.5,
                next_review TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS quiz_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                score INTEGER NOT NULL,
                total INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS study_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subjects TEXT NOT NULL,
                days INTEGER NOT NULL,
                hours_per_day REAL NOT NULL,
                plan_text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def add_message(self, role: str, content: str) -> None:
        self.conn.execute(
            "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
            (role, content, utc_now_iso()),
        )
        self.conn.commit()

    def get_recent_messages(self, limit: int = 12) -> list[dict[str, str]]:
        rows = self.conn.execute(
            "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def clear_messages(self) -> None:
        self.conn.execute("DELETE FROM messages")
        self.conn.commit()

    def add_flashcards(self, topic: str, cards: list[dict[str, str]]) -> int:
        now = utc_now_iso()
        added = 0
        for card in cards:
            q = str(card.get("question", "")).strip()
            a = str(card.get("answer", "")).strip()
            if not q or not a:
                continue
            self.conn.execute(
                """
                INSERT INTO flashcards (topic, question, answer, next_review, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (topic, q, a, now, now),
            )
            added += 1
        self.conn.commit()
        return added

    def get_due_flashcards(self, limit: int = 20) -> list[sqlite3.Row]:
        now = utc_now_iso()
        return self.conn.execute(
            """
            SELECT * FROM flashcards
            WHERE next_review <= ?
            ORDER BY next_review ASC, id ASC
            LIMIT ?
            """,
            (now, limit),
        ).fetchall()

    def update_flashcard_review(self, card_id: int, quality: int) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT repetitions, interval_days, ease_factor FROM flashcards WHERE id = ?",
            (card_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"لم يتم العثور على البطاقة رقم {card_id}")
        reps, interval, ease, next_review = calculate_sm2(
            quality=quality,
            repetitions=int(row["repetitions"]),
            interval=int(row["interval_days"]),
            ease_factor=float(row["ease_factor"]),
        )
        self.conn.execute(
            """
            UPDATE flashcards
            SET repetitions = ?, interval_days = ?, ease_factor = ?, next_review = ?
            WHERE id = ?
            """,
            (reps, interval, ease, next_review, card_id),
        )
        self.conn.commit()
        return {
            "repetitions": reps,
            "interval_days": interval,
            "ease_factor": ease,
            "next_review": next_review,
        }

    def save_quiz_result(
        self, topic: str, difficulty: str, score: int, total: int
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO quiz_results (topic, difficulty, score, total, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (topic, difficulty, score, total, utc_now_iso()),
        )
        self.conn.commit()

    def save_study_plan(
        self, subjects: list[str], days: int, hours_per_day: float, plan_text: str
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO study_plans (subjects, days, hours_per_day, plan_text, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (", ".join(subjects), days, hours_per_day, plan_text, utc_now_iso()),
        )
        self.conn.commit()

    def get_latest_plan(self) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM study_plans ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def get_stats(self) -> dict[str, Any]:
        total_messages = self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        total_cards = self.conn.execute("SELECT COUNT(*) FROM flashcards").fetchone()[0]
        due_cards = self.conn.execute(
            "SELECT COUNT(*) FROM flashcards WHERE next_review <= ?", (utc_now_iso(),)
        ).fetchone()[0]
        quiz_row = self.conn.execute(
            """
            SELECT COUNT(*) AS cnt,
                   COALESCE(SUM(score), 0) AS total_score,
                   COALESCE(SUM(total), 0) AS total_questions
            FROM quiz_results
            """
        ).fetchone()
        plans_count = self.conn.execute("SELECT COUNT(*) FROM study_plans").fetchone()[0]

        avg_pct = (
            round((quiz_row["total_score"] / quiz_row["total_questions"]) * 100, 1)
            if quiz_row["total_questions"]
            else 0.0
        )
        return {
            "total_messages": total_messages,
            "total_cards": total_cards,
            "due_cards": due_cards,
            "quizzes_taken": quiz_row["cnt"],
            "quiz_average_pct": avg_pct,
            "plans_saved": plans_count,
        }

    def close(self) -> None:
        self.conn.close()


# ---------------------------------------------------------------------------
# عميل نماذج الذكاء الاصطناعي (Gemini / OpenAI-compatible / Demo)
# ---------------------------------------------------------------------------

def extract_json_payload(text: str) -> Any:
    """استخراج JSON بأمان حتى لو كان محاطاً بعلامات Markdown."""
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    for opener, closer in (("{", "}"), ("[", "]")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end != -1 and end > start:
            return json.loads(cleaned[start : end + 1])

    raise ValueError("تعذّر تحليل استجابة JSON من النموذج.")


class LLMClient:
    def __init__(self, config: StudyConfig) -> None:
        self.config = config

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        system_prompt: str = SYSTEM_PROMPT,
        json_mode: bool = False,
        temperature: float = 0.7,
    ) -> str:
        if self.config.provider == "gemini":
            return self._call_gemini(
                messages,
                system_prompt=system_prompt,
                json_mode=json_mode,
                temperature=temperature,
            )
        if self.config.provider == "openai":
            return self._call_openai(
                messages,
                system_prompt=system_prompt,
                json_mode=json_mode,
                temperature=temperature,
            )
        return self._call_demo(messages, json_mode=json_mode)

    def _http_post_json(
        self, url: str, payload: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"فشل طلب API (HTTP {exc.code}): {body[:300]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"تعذّر الاتصال بخادم API: {exc.reason}") from exc

    def _call_gemini(
        self,
        messages: list[dict[str, str]],
        *,
        system_prompt: str,
        json_mode: bool,
        temperature: float,
    ) -> str:
        if not self.config.api_key:
            raise RuntimeError("المتغير GEMINI_API_KEY غير مضبوط.")

        contents = []
        for msg in messages:
            role = "model" if msg["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})

        gen_config: dict[str, Any] = {"temperature": temperature}
        if json_mode:
            gen_config["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_config,
        }
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.config.model}:generateContent"
        )
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.config.api_key,
        }
        data = self._http_post_json(url, payload, headers)
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as exc:
            raise RuntimeError(f"صيغة استجابة غير متوقعة من Gemini: {data}") from exc

    def _call_openai(
        self,
        messages: list[dict[str, str]],
        *,
        system_prompt: str,
        json_mode: bool,
        temperature: float,
    ) -> str:
        formatted = [{"role": "system", "content": system_prompt}, *messages]
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": formatted,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{self.config.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        data = self._http_post_json(url, payload, headers)
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise RuntimeError(f"صيغة استجابة غير متوقعة من OpenAI API: {data}") from exc

    def _call_demo(self, messages: list[dict[str, str]], *, json_mode: bool) -> str:
        """وضع تجريبي ذكي يتيح اختبار جميع الوظائف بدون مفتاح API."""
        prompt = messages[-1]["content"] if messages else ""
        if json_mode and "[QUIZ_TASK]" in prompt:
            topic = _extract_after(prompt, "الموضوع:") or "موضوع عام"
            count_raw = _extract_after(prompt, "عدد الأسئلة:") or "3"
            try:
                count = max(1, min(5, int(re.sub(r"\D", "", count_raw) or "3")))
            except ValueError:
                count = 3
            sample = [
                {
                    "question": f"ما أفضل طريقة للبدء في فهم «{topic}»؟",
                    "options": [
                        "حفظ التعريفات فقط دون تطبيق",
                        "فهم الفكرة الأساسية وربطها بمثال عملي",
                        "تجاوز الأساسيات والانتقال للمسائل المعقدة",
                        "قراءة العنوان فقط",
                    ],
                    "answer_index": 1,
                    "explanation": "الفهم العميق يبدأ بربط الفكرة الأساسية بأمثلة من الواقع ثم التدرج في التطبيق.",
                },
                {
                    "question": f"أي استراتيجية تساعد على ترسيخ معلومات «{topic}» لفترة طويلة؟",
                    "options": [
                        "إعادة القراءة السلبية فقط",
                        "الاستدعاء النشط والتكرار المتباعد",
                        "المذاكرة ليلة الامتحان فقط",
                        "تجاهل الأخطاء دون مراجعتها",
                    ],
                    "answer_index": 1,
                    "explanation": "الاستدعاء النشط (البطاقات والاختبارات) مع التكرار المتباعد يضاعف التذكر طويل المدى.",
                },
                {
                    "question": f"عند مواجهة نقطة صعبة في «{topic}»، ما الخطوة الأفضل؟",
                    "options": [
                        "التوقف عن المذاكرة نهائياً",
                        "تقسيمها إلى أجزاء صغيرة وحل مثال بسيط لكل جزء",
                        "حفظ الجواب النهائي دون فهم السبب",
                        "تخطيها لأنها لن تأتي في الامتحان",
                    ],
                    "answer_index": 1,
                    "explanation": "تقسيم المشكلة المعقدة إلى خطوات صغيرة يجعلها أسهل للفهم والتطبيق.",
                },
                {
                    "question": f"كيف تتأكد أنك أتقنت «{topic}» فعلاً؟",
                    "options": [
                        "عندما تشعر بأنك سمعت عنه من قبل",
                        "عندما تستطيع شرحه ببساطة لشخص آخر وحل مسألة جديدة",
                        "عندما تنسخه في دفترك بخط جميل",
                        "عندما تقرأه بصوت منخفض",
                    ],
                    "answer_index": 1,
                    "explanation": "وفق تقنية فينمان، القدرة على الشرح البسيط وحل تطبيقات جديدة هي مقياس الإتقان.",
                },
                {
                    "question": f"ما دور مراجعة الأخطاء بعد حل تمارين عن «{topic}»؟",
                    "options": [
                        "لا فائدة منها",
                        "تحديد الفجوات المعرفية وتصحيحها قبل الاختبار الحقيقي",
                        "تقليل الثقة بالنفس فقط",
                        "تضييع وقت المذاكرة",
                    ],
                    "answer_index": 1,
                    "explanation": "الخطأ أثناء التدريب فرصة ذهبية لاكتشاف نقاط الضعف ومعالجتها مبكراً.",
                },
            ]
            return json.dumps({"questions": sample[:count]}, ensure_ascii=False)

        if json_mode and "[FLASHCARDS_TASK]" in prompt:
            topic = _extract_after(prompt, "الموضوع:") or "الموضوع المطلوب"
            cards = [
                {
                    "question": f"ما الفكرة الجوهرية في «{topic}»؟",
                    "answer": f"الفكرة الجوهرية تقوم على فهم المبدأ الأساسي لـ {topic} وربطه بتطبيق عملي واضح (وضع تجريبي).",
                },
                {
                    "question": f"اذكر خطوتين عمليتين لتطبيق «{topic}».",
                    "answer": "1) تحديد المعطيات والمفاهيم الأساسية. 2) التطبيق على مثال مبسط ثم مراجعة النتيجة.",
                },
                {
                    "question": f"ما أكثر خطأ شائع عند دراسة «{topic}»؟",
                    "answer": "الاعتماد على الحفظ الآلي دون فهم السبب أو التدريب على أسئلة متنوعة.",
                },
            ]
            return json.dumps({"flashcards": cards}, ensure_ascii=False)

        if "[EXPLAIN_TASK]" in prompt:
            topic = _extract_after(prompt, "الموضوع:") or "المفهوم"
            return (
                f"[الوضع التجريبي - أضف مفتاح API للحصول على شرح مخصص بالكامل]\n\n"
                f"### شرح مبسط لموضوع: {topic}\n"
                f"1. **الفكرة الأساسية:** ابدأ بسؤال «لماذا نحتاج {topic}؟» قبل حفظ التفاصيل.\n"
                f"2. **تشبيه سريع:** تخيّل {topic} كأداة منظمة تربط بين مدخلات واضحة ونتيجة منطقية.\n"
                f"3. **خطوات الفهم:**\n"
                f"   - عرّف المصطلح بجملة واحدة من أسلوبك.\n"
                f"   - طبّق عليه مثالاً صغيراً.\n"
                f"   - حل مسألة مختلفة قليلاً للتأكد من الإتقان.\n\n"
                f"**سؤال تحقق سريع:** هل تستطيع كتابة مثال واحد من حياتك اليومية يشبه «{topic}»؟"
            )

        if "[PLAN_TASK]" in prompt:
            subjects = _extract_after(prompt, "المواد:") or "المواد الدراسية"
            days = _extract_after(prompt, "عدد الأيام:") or "7"
            hours = _extract_after(prompt, "ساعات يومياً:") or "3"
            return (
                f"[الوضع التجريبي]\n"
                f"### خطة مذاكرة مقترحة ({days} أيام | {hours} ساعات يومياً)\n"
                f"**المواد:** {subjects}\n\n"
                f"- **تقسيم الوقت:** خصص 50 دقيقة تركيز + 10 دقائق راحة (تقنية بومودورو).\n"
                f"- **الأيام الأولى:** فهم المفاهيم الأساسية وتلخيص كل فصل.\n"
                f"- **الأيام الوسطى:** حل تمارين واختبارات قصيرة وتكوين بطاقات للمعلومات الصعبة.\n"
                f"- **آخر يوم:** مراجعة البطاقات المستحقة + حل نموذج امتحان كامل دون استعانة بالكتاب."
            )

        if "[SUMMARIZE_TASK]" in prompt:
            snippet = prompt.split("النص:", 1)[-1].strip()[:140]
            return (
                "[الوضع التجريبي]\n"
                "### ملخص سريع للنص\n"
                f"- **الفكرة المحورية:** {snippet}{'...' if len(snippet) >= 140 else ''}\n"
                "- **نقطة للمراجعة:** استخرج 3 مصطلحات رئيسية من النص وأنشئ لها بطاقات تعليمية.\n"
                "- **سؤال تفكير:** كيف يمكن تطبيق هذه المعلومات في سؤال امتحاني؟"
            )

        return (
            "[الوضع التجريبي] أهلاً بك! أنا «Awab Ai study»، مساعدك الدراسي. "
            "فهمت رسالتك: «"
            + prompt[:120]
            + "». جرّب ضبط `GEMINI_API_KEY` أو `OPENAI_API_KEY` للحصول على إجابات ذكية "
            "تفاعلية كاملة، أو جرّب الأوامر التعليمية مثل الشرح والاختبارات والبطاقات."
        )


def _extract_after(text: str, label: str) -> str:
    for line in text.splitlines():
        if label in line:
            return line.split(label, 1)[1].strip()
    return ""


# ---------------------------------------------------------------------------
# نواة المساعد التعليمي (StudyAssistant)
# ---------------------------------------------------------------------------

LEVEL_LABELS = {
    "1": "مبتدئ (بأبسط صورة ومناسب لغير المتخصص)",
    "2": "متوسط (مناسب لطالب مدرسة أو جامعة)",
    "3": "متقدم (بتفاصيل دقيقة وتطبيقات عميقة)",
}

DIFFICULTY_LABELS = {
    "1": "سهل",
    "2": "متوسط",
    "3": "صعب",
}


class StudyAssistant:
    def __init__(self, config: StudyConfig | None = None) -> None:
        self.config = config or StudyConfig.from_env()
        self.storage = StudyStorage(self.config.db_path)
        self.llm = LLMClient(self.config)

    def chat(self, user_message: str) -> str:
        history = self.storage.get_recent_messages(limit=10)
        history.append({"role": "user", "content": user_message})
        reply = self.llm.generate(history, temperature=0.7)
        self.storage.add_message("user", user_message)
        self.storage.add_message("assistant", reply)
        return reply

    def explain(self, topic: str, level: str = "1") -> str:
        level_desc = LEVEL_LABELS.get(level, level)
        prompt = (
            "[EXPLAIN_TASK]\n"
            f"الموضوع: {topic}\n"
            f"المستوى المطلوب: {level_desc}\n\n"
            "اشرح هذا الموضوع باستخدام تقنية فينمان:\n"
            "1. تعريف مبسط جداً في سطرين.\n"
            "2. تشبيه من الحياة اليومية.\n"
            "3. شرح الخطوات أو العناصر الأساسية بنقاط واضحة.\n"
            "4. مثال محلول خطوة بخطوة.\n"
            "5. خطأ شائع يجب تجنبه.\n"
            "6. سؤال قصير في النهاية لاختبار فهمي."
        )
        reply = self.llm.generate([{"role": "user", "content": prompt}], temperature=0.6)
        self.storage.add_message("user", f"اشرح لي: {topic} ({level_desc})")
        self.storage.add_message("assistant", reply)
        return reply

    def generate_quiz(
        self, topic: str, num_questions: int = 3, difficulty: str = "2"
    ) -> list[dict[str, Any]]:
        diff_label = DIFFICULTY_LABELS.get(difficulty, difficulty)
        prompt = (
            "[QUIZ_TASK]\n"
            f"الموضوع: {topic}\n"
            f"عدد الأسئلة: {num_questions}\n"
            f"مستوى الصعوبة: {diff_label}\n\n"
            "أعدّ اختبار اختيار من متعدد وأرجع النتيجة بصيغة JSON فقط بهذا الشكل الدقيق:\n"
            "{\n"
            '  "questions": [\n'
            "    {\n"
            '      "question": "نص السؤال",\n'
            '      "options": ["خيار 1", "خيار 2", "خيار 3", "خيار 4"],\n'
            '      "answer_index": 0,\n'
            '      "explanation": "تفسير موجز لسبب صحة الإجابة"\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        raw = self.llm.generate(
            [{"role": "user", "content": prompt}], json_mode=True, temperature=0.5
        )
        data = extract_json_payload(raw)
        questions = data.get("questions", []) if isinstance(data, dict) else data
        if not isinstance(questions, list) or not questions:
            raise ValueError("لم يتم توليد أسئلة صالحة من النموذج.")
        return questions

    def create_flashcards(self, topic: str, count: int = 5) -> list[dict[str, str]]:
        prompt = (
            "[FLASHCARDS_TASK]\n"
            f"الموضوع: {topic}\n"
            f"عدد البطاقات: {count}\n\n"
            "أنشئ بطاقات استذكار (سؤال/جواب) موجزة وواضحة للمراجعة النشطة "
            "وأرجع JSON فقط بهذا الشكل:\n"
            "{\n"
            '  "flashcards": [\n'
            '    {"question": "السؤال", "answer": "الإجابة المختصرة الدقيقة"}\n'
            "  ]\n"
            "}"
        )
        raw = self.llm.generate(
            [{"role": "user", "content": prompt}], json_mode=True, temperature=0.5
        )
        data = extract_json_payload(raw)
        cards = data.get("flashcards", []) if isinstance(data, dict) else data
        if not isinstance(cards, list) or not cards:
            raise ValueError("لم يتم توليد بطاقات صالحة.")
        self.storage.add_flashcards(topic, cards)
        return cards

    def build_study_plan(
        self, subjects: list[str], days: int, hours_per_day: float
    ) -> str:
        prompt = (
            "[PLAN_TASK]\n"
            f"المواد: {', '.join(subjects)}\n"
            f"عدد الأيام: {days}\n"
            f"ساعات يومياً: {hours_per_day}\n\n"
            "صمم جدول مذاكرة عملي وواقعي يتضمن:\n"
            "- توزيع الأيام والمواد بوضوح.\n"
            "- فترات راحة باستخدام تقنية بومودورو.\n"
            "- أوقات مخصصة للمراجعة وحل اختبارات تجريبية.\n"
            "- نصيحة واحدة للحفاظ على التركيز وتجنب الإرهاق."
        )
        plan = self.llm.generate([{"role": "user", "content": prompt}], temperature=0.6)
        self.storage.save_study_plan(subjects, days, hours_per_day, plan)
        return plan

    def summarize(self, text: str) -> str:
        prompt = (
            "[SUMMARIZE_TASK]\n"
            "لخّص النص التالي بطريقة تساعد الطالب على المراجعة السريعة:\n"
            "1. الفكرة الرئيسية في جملة واحدة.\n"
            "2. أهم النقاط في تعداد مختصر.\n"
            "3. المصطلحات المهمة مع تعريف قصير لكل منها.\n"
            "4. 3 أسئلة مراجعة متوقعة.\n\n"
            f"النص:\n{text}"
        )
        return self.llm.generate([{"role": "user", "content": prompt}], temperature=0.4)

    def close(self) -> None:
        self.storage.close()


# ---------------------------------------------------------------------------
# واجهة سطر الأوامر التفاعلية (CLI)
# ---------------------------------------------------------------------------

USE_COLOR = sys.stdout.isatty() and os.getenv("NO_COLOR") is None


def style(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def print_banner(config: StudyConfig) -> None:
    print(style("=" * 60, "36"))
    print(style("  Awab Ai study — المساعد الذكي للتعليم والدراسة", "1;36"))
    print(style("=" * 60, "36"))
    provider_label = {
        "gemini": f"Google Gemini ({config.model})",
        "openai": f"OpenAI-compatible ({config.model})",
        "demo": "وضع تجريبي محلي (بدون مفتاح API)",
    }.get(config.provider, config.provider)
    print(f"المزوّد النشط: {style(provider_label, '33')}")
    print(f"قاعدة البيانات: {config.db_path}")
    print(style("-" * 60, "36"))


def run_quiz_flow(assistant: StudyAssistant) -> None:
    topic = input("ما موضوع الاختبار؟ ").strip()
    if not topic:
        print("تم الإلغاء: الموضوع مطلوب.")
        return
    num_raw = input("عدد الأسئلة (افتراضي 3): ").strip() or "3"
    try:
        num = max(1, min(10, int(num_raw)))
    except ValueError:
        num = 3
    diff = input("مستوى الصعوبة [1=سهل, 2=متوسط, 3=صعب] (افتراضي 2): ").strip() or "2"
    diff_label = DIFFICULTY_LABELS.get(diff, diff)

    print("\nجاري إعداد الاختبار...")
    questions = assistant.generate_quiz(topic, num_questions=num, difficulty=diff)
    score = 0
    for idx, q in enumerate(questions, start=1):
        print(style(f"\nسؤال {idx}/{len(questions)}: {q['question']}", "1"))
        options = q.get("options", [])
        for opt_idx, opt in enumerate(options, start=1):
            print(f"  {opt_idx}. {opt}")
        ans_raw = input("رقم إجابتك: ").strip()
        try:
            chosen = int(ans_raw) - 1
        except ValueError:
            chosen = -1
        correct = int(q.get("answer_index", 0))
        if chosen == correct:
            score += 1
            print(style("✔ إجابة صحيحة! أحسنت.", "32"))
        else:
            right_text = options[correct] if 0 <= correct < len(options) else str(correct + 1)
            print(style(f"✘ غير صحيحة. الإجابة الصحيحة هي: {correct + 1}. {right_text}", "31"))
        explanation = q.get("explanation", "")
        if explanation:
            print(f"  التفسير: {explanation}")

    assistant.storage.save_quiz_result(topic, diff_label, score, len(questions))
    pct = round((score / len(questions)) * 100, 1)
    print(style(f"\nالنتيجة النهائية: {score}/{len(questions)} ({pct}%)", "1;36"))


def run_review_flow(assistant: StudyAssistant) -> None:
    cards = assistant.storage.get_due_flashcards()
    if not cards:
        print(style("\nممتاز! لا توجد بطاقات مستحقة للمراجعة حالياً.", "32"))
        return

    print(f"\nلديك {len(cards)} بطاقة مستحقة للمراجعة:")
    for idx, card in enumerate(cards, start=1):
        print(style(f"\n[{idx}/{len(cards)}] الموضوع: {card['topic']}", "33"))
        print(f"س: {card['question']}")
        input("اضغط Enter لإظهار الإجابة...")
        print(style(f"ج: {card['answer']}", "32"))
        while True:
            rating_raw = input(
                "قيّم تذكّرك (0=نسيت تماماً، 3=صعب، 4=جيد، 5=سهل جداً، q=خروج): "
            ).strip().lower()
            if rating_raw == "q":
                return
            if rating_raw.isdigit() and 0 <= int(rating_raw) <= 5:
                result = assistant.storage.update_flashcard_review(
                    int(card["id"]), int(rating_raw)
                )
                print(f"  تمت الجدولة للمراجعة القادمة بعد {result['interval_days']} يوم.")
                break
            print("يرجى إدخال رقم بين 0 و 5 أو q للخروج.")


def run_chat_flow(assistant: StudyAssistant) -> None:
    print("\nدخلت وضع المحادثة التعليمية (اكتب «خروج» للعودة للقائمة).")
    while True:
        user_msg = input(style("\nأنت: ", "1;34")).strip()
        if not user_msg:
            continue
        if user_msg.lower() in {"خروج", "exit", "quit", "q"}:
            break
        reply = assistant.chat(user_msg)
        print(style("\nAwab Ai study: ", "1;32") + reply)


def main() -> int:
    config = StudyConfig.from_env()
    assistant = StudyAssistant(config)
    print_banner(config)

    menu = """
اختر الخدمة المطلوبة:
  1. محادثة تعليمية مفتوحة (أسلوب سقراطي)
  2. شرح مفهوم أو درس (تقنية فينمان)
  3. اختبار تفاعلي متعدد الخيارات (MCQ)
  4. إنشاء بطاقات تعليمية (Flashcards)
  5. مراجعة البطاقات المستحقة (تكرار متباعد SM-2)
  6. إعداد خطة وجدول مذاكرة
  7. تلخيص نص أو ملحوظات
  8. عرض إحصاءات التقدم وآخر خطة
  9. مسح سجل المحادثات
  0. خروج
"""

    try:
        while True:
            print(menu)
            choice = input("اختيارك: ").strip()
            try:
                if choice == "1":
                    run_chat_flow(assistant)
                elif choice == "2":
                    topic = input("ما الموضوع الذي تريد شرحه؟ ").strip()
                    if topic:
                        lvl = input(
                            "المستوى [1=مبتدئ, 2=متوسط, 3=متقدم] (افتراضي 1): "
                        ).strip() or "1"
                        print("\n" + assistant.explain(topic, lvl))
                elif choice == "3":
                    run_quiz_flow(assistant)
                elif choice == "4":
                    topic = input("موضوع البطاقات: ").strip()
                    if topic:
                        cnt_raw = input("عدد البطاقات (افتراضي 5): ").strip() or "5"
                        cnt = max(1, min(15, int(cnt_raw))) if cnt_raw.isdigit() else 5
                        cards = assistant.create_flashcards(topic, count=cnt)
                        print(style(f"\nتم حفظ {len(cards)} بطاقة تعليمية:", "32"))
                        for i, c in enumerate(cards, 1):
                            print(f"  {i}. س: {c['question']}\n     ج: {c['answer']}")
                elif choice == "5":
                    run_review_flow(assistant)
                elif choice == "6":
                    raw_subjects = input("أدخل المواد مفصولة بفاصلة: ").strip()
                    subjects = [s.strip() for s in raw_subjects.replace("،", ",").split(",") if s.strip()]
                    if not subjects:
                        print("يرجى إدخال مادة واحدة على الأقل.")
                        continue
                    days_raw = input("كم يوماً بقي للامتحان؟ (افتراضي 7): ").strip() or "7"
                    hours_raw = input("كم ساعة تذاكر يومياً؟ (افتراضي 3): ").strip() or "3"
                    days = max(1, int(days_raw)) if days_raw.isdigit() else 7
                    try:
                        hours = max(0.5, float(hours_raw))
                    except ValueError:
                        hours = 3.0
                    print("\n" + assistant.build_study_plan(subjects, days, hours))
                elif choice == "7":
                    print("ألصق النص ثم اكتب END في سطر مستقل عند الانتهاء:")
                    lines = []
                    while True:
                        line = input()
                        if line.strip() == "END":
                            break
                        lines.append(line)
                    text = "\n".join(lines).strip()
                    if text:
                        print("\n" + assistant.summarize(text))
                elif choice == "8":
                    stats = assistant.storage.get_stats()
                    print(style("\n--- إحصاءاتك الدراسية ---", "1;36"))
                    print(f"عدد رسائل المحادثة المحفوظة: {stats['total_messages']}")
                    print(f"إجمالي البطاقات: {stats['total_cards']} (المستحقة الآن: {stats['due_cards']})")
                    print(f"عدد الاختبارات: {stats['quizzes_taken']} (متوسط الدرجات: {stats['quiz_average_pct']}%)")
                    print(f"الخطط المحفوظة: {stats['plans_saved']}")
                    latest = assistant.storage.get_latest_plan()
                    if latest:
                        print(style("\nآخر خطة مذاكرة:", "33"))
                        print(latest["plan_text"])
                elif choice == "9":
                    confirm = input("هل أنت متأكد من مسح سجل المحادثات؟ (نعم/لا): ").strip()
                    if confirm in {"نعم", "yes", "y"}:
                        assistant.storage.clear_messages()
                        print("تم مسح سجل المحادثات.")
                elif choice == "0":
                    print("بالتوفيق في دراستك! إلى اللقاء.")
                    break
                else:
                    print("خيار غير معروف، حاول مرة أخرى.")
            except Exception as exc:  # noqa: BLE001
                print(style(f"حدث خطأ: {exc}", "31"))
    except (KeyboardInterrupt, EOFError):
        print("\nتم إنهاء الجلسة. بالتوفيق!")
    finally:
        assistant.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
