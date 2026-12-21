"""Qora Shahzoda sozlamalari."""

# Ollama modeli. RAM yetmasa kichik model: "qwen2.5:1.5b-instruct".
# RAM yetarli bo'lsa aniqroq: "qwen2.5:7b".
MODEL = "qwen2.5:1.5b-instruct"

# Suhbat xotirasi hajmi (token). Kichikroq = kamroq RAM.
NUM_CTX = 2048

# Qidiruv natijasini aytish usuli:
#   "extract" - manbadagi savolga eng mos gapni o'zini aytadi (xato to'qimaydi, RAM kam)
#   "model"   - model o'zbekcha qayta yozadi (kuchli model kerak, masalan qwen2.5:7b)
SUMMARY_MODE = "extract"

# Bulutli model (bilim savollari uchun). Kalit .env faylida: GROQ_API_KEY=...
# Kalit yo'q bo'lsa yoki internet bo'lmasa, dastur o'zi mahalliy usulga o'tadi.
# Komputer buyruqlari (youtube och, ovoz...) hech qachon bulutga yuborilmaydi.
CLOUD_ENABLED = True
NLU_ENABLED = True  # qoidalar tushunmagan gapni bulutli model buyruqqa aylantiradi

# Bulut ishlamasa, kichik mahalliy model erkin suhbatda bema'ni gap to'qiydi.
# Shuning uchun sukut bo'yicha o'chiq: bulut yo'q bo'lsa, dastur shuni ochiq aytadi.
LOCAL_CHAT_FALLBACK = False
CLOUD_BASE_URL = "https://api.groq.com/openai/v1"
CLOUD_MODEL = "openai/gpt-oss-120b"  # 404 xato chiqsa, Groq saytidagi hozirgi model nomini yozing
CLOUD_KEY_NAME = "GROQ_API_KEY"

ASSISTANT_NAME = "Qora Shahzoda"

# Suhbat tarixida eng ko'pi bilan nechta xabar saqlansin
MAX_HISTORY = 12

# Xavfli buyruqlar (bajarishdan oldin tasdiq so'raladi)
DANGEROUS_ACTIONS = {"shutdown", "restart", "sleep"}

SYSTEM_PROMPT = f"""Sen {ASSISTANT_NAME} nomli kompyuter yordamchisan.
Foydalanuvchi o'zbek tilida gapiradi. Qisqa, vazmin va aniq javob ber.
Kompyuterni boshqarish uchun berilgan vositalardan (tools) foydalan.
Agar buyruq vositalarga mos kelmasa, oddiy suhbat qil, vosita chaqirma.
Hech qachon vosita nomini o'zing to'qima.
Fakt savollariga (kim, qachon, qancha, qayerda) xotirangdan javob berma, web_search vositasini ishlat.
Foydalanuvchi hohlasa savollarga inson kabi yondash."""
