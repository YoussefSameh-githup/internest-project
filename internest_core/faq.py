"""Public "Questions about Internest" page and its FAQPage JSON-LD, from ONE list so the visible answers and the
structured data can never drift apart.

Every answer restates what the product does today, as documented on the trust page (internest_core/trust.py and
trust/trust.html), the landing page and the legal pages. No numbers, partners, rankings or guarantees. When a rule
changes there, change the answer here too (tests_geo checks the page and the schema stay identical).
"""
import datetime

from django.urls import reverse

FAQ_UPDATED = datetime.date(2026, 12, 4)

# (key, link url name or None, {lang: (question, answer)})
ITEMS = (
    ("what", "landing", {
        "en": ("What is Internest?",
               "Internest is a web platform for university students and fresh graduates in Egypt. Students prove their "
               "skills with short timed tests and other checked evidence, earn verified skill badges, and apply to "
               "internships, gigs and part-time roles with startups. Startups and universities use it to find and support "
               "students whose skills were checked."),
        "ar": ("ما هو Internest؟",
               "Internest منصة على الويب لطلاب الجامعات والخريجين الجدد في مصر. يثبت الطالب مهاراته باختبارات قصيرة "
               "محددة بوقت وبأدلة أخرى تتم مراجعتها، ويحصل على شارات مهارات موثّقة، ويتقدّم لفرص تدريب وعمل حر وعمل "
               "بدوام جزئي مع شركات ناشئة. وتستخدمه الشركات الناشئة والجامعات للوصول إلى طلاب تمت مراجعة مهاراتهم ودعمهم."),
    }),
    ("who", "university_landing", {
        "en": ("Who is Internest for?",
               "Three groups: university students and fresh graduates who want real work experience, startups and "
               "companies that hire interns and early-career talent, and universities that want to understand and "
               "improve their students' job readiness."),
        "ar": ("لمن صُمّم Internest؟",
               "لثلاث فئات: طلاب الجامعات والخريجون الجدد الباحثون عن خبرة عملية حقيقية، والشركات الناشئة والشركات التي "
               "توظّف متدربين ومواهب في بداية مسارها المهني، والجامعات التي تريد فهم جاهزية طلابها لسوق العمل وتحسينها."),
    }),
    ("free_students", "login_or_signup", {
        "en": ("Is Internest free for students?",
               "Yes. Creating an account, taking skill tests, earning verified badges and applying to opportunities are "
               "free for students."),
        "ar": ("هل Internest مجاني للطلاب؟",
               "نعم. إنشاء الحساب وأداء اختبارات المهارات والحصول على الشارات الموثّقة والتقدّم للفرص كلها مجانية للطلاب."),
    }),
    ("free_companies", "startup_register", {
        "en": ("Do companies pay to use Internest?",
               "No. Companies register and use Internest for free. Our team reviews each company before it can see "
               "individual candidates."),
        "ar": ("هل تدفع الشركات مقابل استخدام Internest؟",
               "لا. تسجّل الشركات وتستخدم Internest مجانًا، ويراجع فريقنا كل شركة قبل أن تتمكن من رؤية أي مرشح بعينه."),
    }),
    ("verified", "trust", {
        "en": ("How does a skill become verified on Internest?",
               "A skill is shown as verified only after evidence: a passed skill test with no weak sub-skill, freelance "
               "work that was checked, a certificate our team reviewed, or a course from a partner we verified that was "
               "completed on Internest and confirmed by that partner. A high score alone is not enough: a student who is "
               "weak in one sub-skill is not verified."),
        "ar": ("كيف تصبح المهارة موثّقة على Internest؟",
               "لا تظهر المهارة كموثّقة إلا بعد دليل: اختبار مهارة ناجح دون أي مهارة فرعية ضعيفة، أو عمل حر تمت مراجعته، "
               "أو شهادة راجعها فريقنا، أو دورة من شريك موثّق أُكملت على Internest وأكّدها ذلك الشريك. والدرجة العالية "
               "وحدها لا تكفي: الطالب الضعيف في مهارة فرعية واحدة لا يُعتبر موثّقًا."),
    }),
    ("test", "trust", {
        "en": ("What is the skill test like?",
               "It is a short online test with a time limit for each question. When our AI provider is available, an AI "
               "model writes a fresh set of questions for each attempt. Copy, paste and right-click are blocked during "
               "the test, and it never turns on the camera or microphone."),
        "ar": ("كيف يكون اختبار المهارة؟",
               "اختبار قصير عبر الإنترنت بوقت محدد لكل سؤال. وعندما يكون مزوّد الذكاء الاصطناعي متاحًا، يكتب نموذج ذكاء "
               "اصطناعي مجموعة أسئلة جديدة لكل محاولة. النسخ واللصق والنقر بالزر الأيمن محظورة أثناء الاختبار، ولا يشغّل "
               "الاختبار الكاميرا أو الميكروفون أبدًا."),
    }),
    ("guarantee", "trust", {
        "en": ("Does a verified skill guarantee a job or an internship?",
               "No. A verified skill shows what the student demonstrated on the day of the test. It is not a guarantee of "
               "job performance, and Internest does not guarantee hires."),
        "ar": ("هل تضمن المهارة الموثّقة الحصول على وظيفة أو تدريب؟",
               "لا. المهارة الموثّقة توضّح ما أظهره الطالب يوم الاختبار، وليست ضمانًا للأداء في العمل، ولا يضمن Internest "
               "التوظيف."),
    }),
    ("companies_checked", "trust", {
        "en": ("How are companies checked?",
               "Our team reviews each company. Until a company is verified, it sees only the number of verified "
               "candidates, never an individual candidate."),
        "ar": ("كيف تتم مراجعة الشركات؟",
               "يراجع فريقنا كل شركة. وإلى أن يتم توثيق الشركة، لا ترى إلا عدد المرشحين الموثّقين، ولا ترى أي مرشح بعينه."),
    }),
    ("contact_details", "privacy", {
        "en": ("Who can see my CV and contact details?",
               "Your phone number, email and CV are shared only after you apply to an opportunity, agree to share them, "
               "and the company shortlists or accepts you. You choose whether to appear in the Talent Pool and can turn "
               "it off at any time."),
        "ar": ("من يستطيع رؤية سيرتي الذاتية وبيانات التواصل الخاصة بي؟",
               "لا تتم مشاركة رقم هاتفك وبريدك الإلكتروني وسيرتك الذاتية إلا بعد أن تتقدّم لفرصة، وتوافق على مشاركتها، "
               "وتضعك الشركة في القائمة المختصرة أو تقبلك. وأنت من يختار الظهور في قاعدة المواهب (Talent Pool)، ويمكنك "
               "إيقاف ذلك في أي وقت."),
    }),
    ("data", "privacy", {
        "en": ("Can I download or delete my data?",
               "Yes. Students can download their data or delete their account from their profile at any time. Companies "
               "can ask us, and we act within 30 days."),
        "ar": ("هل أستطيع تنزيل بياناتي أو حذفها؟",
               "نعم. يستطيع الطالب تنزيل بياناته أو حذف حسابه من ملفه الشخصي في أي وقت. ويمكن للشركات أن تطلب ذلك منا، "
               "ونتصرف خلال 30 يومًا."),
    }),
    ("languages", None, {
        "en": ("Which languages and countries does Internest support?",
               "Internest is available in Arabic and English and works online. It is built for students and companies "
               "in Egypt."),
        "ar": ("ما اللغات والدول التي يدعمها Internest؟",
               "Internest متاح باللغتين العربية والإنجليزية ويعمل عبر الإنترنت، وهو مصمَّم للطلاب والشركات في مصر."),
    }),
    ("start", "login_or_signup", {
        "en": ("How do I get started as a student?",
               "Create a free account, upload your CV or LinkedIn export so the AI can map your skills, then take a short "
               "test for a skill you want to prove."),
        "ar": ("كيف أبدأ كطالب؟",
               "أنشئ حسابًا مجانيًا، وارفع سيرتك الذاتية أو ملف LinkedIn المُصدَّر ليحلل الذكاء الاصطناعي مهاراتك، ثم أدِّ "
               "اختبارًا قصيرًا لمهارة تريد إثباتها."),
    }),
)


def items(lang: str) -> list[dict]:
    """The questions in the visitor's language (Arabic or English), with the page each one links to."""
    key = "ar" if (lang or "").startswith("ar") else "en"
    out = []
    for slug, link, text in ITEMS:
        question, answer = text[key]
        out.append({"id": slug, "question": question, "answer": answer, "link": reverse(link) if link else ""})
    return out


def schema(page_url: str, lang: str, entries: list[dict]) -> dict:
    """schema.org FAQPage built from the same entries the page shows."""
    return {
        "@context": "https://schema.org", "@type": "FAQPage", "url": page_url, "inLanguage": "ar" if lang.startswith("ar") else "en",
        "dateModified": FAQ_UPDATED.isoformat(),
        "mainEntity": [
            {"@type": "Question", "name": e["question"], "acceptedAnswer": {"@type": "Answer", "text": e["answer"]}}
            for e in entries
        ],
    }
