# Awab Ai study — المساعد الذكي للتعليم والدراسة

🌐 **الرابط المباشر لتطبيق الويب والهاتف:** https://awabmohammed700-pixel.github.io/awab-ai-study/

برنامج متكامل يضم **تطبيق ويب متجاوب للهاتف** (`index.html`) و**نسخة Python من سطر الأوامر** (`assistant.py`) **دون الحاجة لتثبيت أي مكتبات خارجية**، ومخصص لدعم الطلاب والمتعلمين عبر:

- **محادثة تعليمية بأسلوب سقراطي** تحفظ السياق في قاعدة بيانات SQLite.
- **شرح مبسط للمفاهيم** باستخدام تقنية فينمان وبـ 3 مستويات (مبتدئ / متوسط / متقدم).
- **اختبارات اختيار من متعدد (MCQ)** تفاعلية مع تصحيح فوري وتفسير وحفظ للنتائج.
- **بطاقات استذكار (Flashcards)** مع نظام مراجعة بالتكرار المتباعد (**SM-2**).
- **إعداد خطط وجداول مذاكرة** مخصصة وحفظها للرجوع إليها.
- **تلخيص النصوص والملحوظات** واستخراج النقاط والأسئلة المتوقعة.
- **وضع تجريبي محلي (Demo Mode)** يتيح لك تجربة البرنامج بالكامل فوراً قبل إضافة مفتاح API.

## التشغيل السريع

```bash
python3 assistant.py
```

## ربط الذكاء الاصطناعي (اختياري)

انسخ ملف `.env.example` إلى `.env` ثم أضف مفتاح المزوّد الذي تفضّله:

### 1) Google Gemini
```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=YOUR_GEMINI_API_KEY
LLM_MODEL=gemini-2.5-flash
```

### 2) OpenAI أو مزوّد متوافق (مثل Groq / DeepSeek / Ollama)
```env
LLM_PROVIDER=openai
OPENAI_API_KEY=YOUR_API_KEY
OPENAI_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
```

> لاستخدام **Ollama** محلياً: اضبط `LLM_PROVIDER=openai` و`OPENAI_BASE_URL=http://localhost:11434/v1` و`LLM_MODEL=llama3.1` دون الحاجة لمفتاح API.

## تشغيل الاختبارات

```bash
python3 -m unittest test_assistant.py -v
```
