"""Miya: Ollama bilan gaplashadi va kerakli vositani (tool) tanlaydi."""
import ollama

import os

import config
import tools_apps
import tools_info
import tools_pc
import tools_docs
import tools_pro
import tools_plus
import tools_agent
import tools_macro
import nlu
import tg_auto
import tools_tg
import tools_life
import tools_system
import tools_web
import cloud
from cloud import ask_cloud
from confirm import ask_confirmation
from router import route

# Modelga ko'rsatiladigan vositalar tavsifi
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Kompyuterda ilova yoki saytni ochadi (youtube, telegram, chrome, daftar, kalkulyator).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Ilova nomi, masalan youtube"}
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_youtube",
            "description": "YouTube'da qidiradi.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Qidiruv so'zi"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_google",
            "description": "Google'da qidiradi.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Qidiruv so'zi"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "volume",
            "description": "Kompyuter ovozini o'zgartiradi: up (ko'tarish), down (pasaytirish), mute (o'chirish/yoqish).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["up", "down", "mute"]},
                    "steps": {
                        "type": "integer",
                        "description": "Necha marta o'zgartirish (standart 5)",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "power",
            "description": "Kompyuterni o'chiradi (shutdown), qayta yoqadi (restart) yoki uxlatadi (sleep).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["shutdown", "restart", "sleep"]}
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Internetdan ma'lumot topadi: yangilik, valyuta kursi, "
                "faktlar, 'kim', 'qancha', 'qachon' savollari. Faqat aniq ma'lumot "
                "kerak bo'lganda ishlat, oddiy suhbat uchun emas."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Qisqa qidiruv so'zi"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Shahar uchun hozirgi ob-havoni aytadi: harorat, yomg'ir, shamol. Shahar aytilmasa Toshkent.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "Shahar nomi, masalan Toshkent, Samarqand"}
                },
                "required": [],
            },
        },
    },
]

_POWER_QUESTIONS = {
    "shutdown": "Kompyuterni o'chirishni tasdiqlaysizmi?",
    "restart": "Kompyuterni qayta yoqishni tasdiqlaysizmi?",
    "sleep": "Kompyuterni uxlatishni tasdiqlaysizmi?",
}


def run_tool(name: str, args: dict) -> str:
    """Modelning tanlovini haqiqiy funksiyaga aylantiradi."""
    try:
        if name == "open_app":
            return tools_apps.open_app(args["name"])
        if name == "search_youtube":
            return tools_apps.search_youtube(args["query"])
        if name == "search_google":
            return tools_apps.search_google(args["query"])
        if name == "web_search":
            return tools_web.web_search(args["query"])
        if name == "get_weather":
            return tools_web.get_weather(args.get("city") or "Toshkent")
        if name == "cancel_shutdown":
            return tools_system.cancel_shutdown()
        if name == "battery":
            return tools_info.battery()
        if name == "system_status":
            return tools_info.system_status()
        if name == "computer_info":
            return tools_info.computer_info()
        if name == "time_now":
            return tools_info.time_now()
        if name == "open_any_app":
            return tools_pc.open_any_app(args["name"])
        if name == "close_app":
            return tools_pc.close_app(args["name"])
        if name == "brightness":
            return tools_pc.brightness(args["action"], args.get("value"))
        if name == "media":
            return tools_pc.media(args["action"])
        if name == "lock_screen":
            return tools_pc.lock_screen()
        if name == "screenshot":
            return tools_pc.screenshot()
        if name == "open_folder":
            return tools_pc.open_folder(args["folder"])
        if name == "find_files":
            return tools_pc.find_files_msg(args["query"])
        if name == "open_file":
            return tools_pc.open_file(args["query"])
        if name == "delete_file":
            path = tools_pc.resolve_file(args["query"])
            if not path:
                return f"'{args['query']}' nomli fayl topilmadi."
            where = tools_pc._uz_name(path)
            if not ask_confirmation(f"{os.path.basename(path)} faylini, {where} papkasidan, Savatchaga tashlaysizmi?"):
                return "Bekor qilindi."
            return tools_pc.recycle_file(path)
        if name == "move_file":
            path = tools_pc.resolve_file(args["query"])
            if not path:
                return f"'{args['query']}' nomli fayl topilmadi."
            dest = tools_pc.FOLDER_UZ.get(args["folder"], args["folder"])
            if not ask_confirmation(f"{os.path.basename(path)} faylini {dest} papkasiga ko'chirasizmi?"):
                return "Bekor qilindi."
            return tools_pc.move_file(path, args["folder"])
        if name == "type_text":
            return tools_pc.type_text(tools_pc.prepare_dictation(args["text"]))
        if name == "press_enter":
            return tools_pc.press_enter()
        if name == "dictation":
            return tools_pc.dictation(args["action"])
        if name == "diagnose":
            return tools_pro.diagnose()
        if name == "security_check":
            return tools_pro.security_check()
        if name == "heavy_apps":
            return tools_pro.heavy_apps()
        if name == "quick_scan":
            if not ask_confirmation("Kompyuterni tezkor virus skanerlashni boshlaymizmi? Bir necha daqiqa oladi."):
                return "Bekor qilindi."
            return tools_pro.quick_scan()
        if name == "clean_temp":
            mb = tools_pro.temp_size() / (1024 ** 2)
            if mb < 1:
                return "Tozalaydigan vaqtinchalik fayl deyarli yo'q."
            if not ask_confirmation(f"Taxminan {mb:.0f} megabayt vaqtinchalik fayllarni o'chirasizmi?"):
                return "Bekor qilindi."
            return tools_pro.clean_temp()
        if name == "youtube_play":
            return tools_pro.youtube_play(args["query"])
        if name == "settings_page":
            return tools_pro.settings_page(args["key"])
        if name == "keyboard_layout":
            return tools_pro.keyboard_layout(args["lang"])
        if name == "dark_mode":
            return tools_pro.dark_mode(bool(args["on"]))
        if name == "photo_edit":
            import tools_photo
            return tools_photo.edit(args.get("action", "enhance"), args.get("color", ""), args.get("text", ""))
        if name == "remote_on":
            import tg_remote
            return tg_remote.set_enabled(True)
        if name == "remote_off":
            import tg_remote
            return tg_remote.set_enabled(False)
        if name in ("memo_add", "memo_list", "memo_forget", "memo_find"):
            import tools_memo
            if name == "memo_add":
                return tools_memo.add(args.get("text", ""))
            if name == "memo_list":
                return tools_memo.list_()
            if name == "memo_forget":
                return tools_memo.forget(args.get("arg", ""))
            return tools_memo.find(args.get("q", ""))
        if name == "expense_add":
            return tools_life.add_expense(int(args["amount"]), args.get("kind", "chiqim"), args.get("note", ""))
        if name == "expense_report":
            return tools_life.report(args.get("period", "bugun"))
        if name == "expense_undo":
            return tools_life.undo_expense()
        if name == "organize_undo":
            return tools_life.undo_organize()
        if name == "organize":
            key = args.get("folder", "Downloads")
            folder = tools_pc.known_dirs().get(key)
            if not folder:
                return "Bu papkani topa olmadim."
            return tools_life.organize(folder, tools_pc.FOLDER_UZ.get(key, key), ask_confirmation)
        if name == "tg_reply":
            info = tg_auto.last()
            if not info:
                return "Dastur ishga tushgandan beri sizga hech kim Telegramda yozmagan."
            if not ask_confirmation(f"{info['name']} ga «{args['text']}» deb javob yuborasizmi?"):
                return "Bekor qilindi."
            try:
                tools_tg.send(info["chat_id"], args["text"])
                return f"{info['name']} ga javob yubordim."
            except tools_tg.TgError as e:
                return str(e)
        if name == "day_brief":
            parts = []
            try:
                parts.append(tools_info.time_now())
            except Exception:
                pass
            try:
                parts.append(tools_web.get_weather("Toshkent"))
            except Exception:
                pass
            try:
                parts.append("Eslatmalar: " + tools_docs.list_reminders())
            except Exception:
                pass
            try:
                if os.path.exists(tools_tg.SESSION + ".session"):
                    parts.append("Telegram: " + tools_tg.unread())
            except Exception:
                pass
            return " ".join(p.strip() for p in parts if p) or "Bugun uchun ma'lumot topa olmadim."
        # ---- Telegram (xabar va fayl yuborish har doim tasdiq bilan)
        if name in ("tg_send", "tg_send_file", "tg_unread", "tg_read"):
            try:
                if name == "tg_unread":
                    return tools_tg.unread()
                chat_id, shown = tools_tg.find_chat(args["contact"])
                if name == "tg_read":
                    return tools_tg.read_last(chat_id, shown)
                if name == "tg_send":
                    if not ask_confirmation(f"{shown} ga «{args['text']}» xabarini yuborasizmi?"):
                        return "Bekor qilindi."
                    return tools_tg.send(chat_id, args["text"])
                path = tools_pc.resolve_file(args["query"])
                if not path:
                    return f"'{args['query']}' nomli fayl topilmadi."
                if not ask_confirmation(f"{os.path.basename(path)} faylini {shown} ga yuborasizmi?"):
                    return "Bekor qilindi."
                return tools_tg.send_file(chat_id, path)
            except tools_tg.TgError as e:
                return str(e)
        # ---- hujjatlar, fayl amallari, eslatmalar
        if name == "create_doc":
            return tools_docs.create_doc(args.get("topic", ""))
        if name == "read_file":
            return tools_docs.read_file(args["query"])
        if name == "copy_file":
            path = tools_pc.resolve_file(args["query"])
            if not path:
                return f"'{args['query']}' nomli fayl topilmadi."
            dest = tools_pc.FOLDER_UZ.get(args["folder"], args["folder"])
            if not ask_confirmation(f"{os.path.basename(path)} faylidan {dest} papkasiga nusxa olasizmi?"):
                return "Bekor qilindi."
            return tools_docs.copy_file(path, args["folder"])
        if name == "rename_file":
            path = tools_pc.resolve_file(args["query"])
            if not path:
                return f"'{args['query']}' nomli fayl topilmadi."
            if not ask_confirmation(f"{os.path.basename(path)} faylining nomini {args['new_name']} qilasizmi?"):
                return "Bekor qilindi."
            return tools_docs.rename_file(path, args["new_name"])
        if name == "make_folder":
            return tools_docs.make_folder(args["folder"], args["name"])
        if name == "zip_item":
            return tools_docs.zip_item(args["query"])
        if name == "add_note":
            return tools_docs.add_note(args.get("text", ""))
        if name == "read_notes":
            return tools_docs.read_notes()
        if name == "list_reminders":
            return tools_docs.list_reminders()
        if name == "clear_reminders":
            if not ask_confirmation("Hamma eslatmalarni o'chirasizmi?"):
                return "Bekor qilindi."
            return tools_docs.clear_reminders()
        if name == "remind":
            text = args.get("text", "")
            if "seconds" in args:
                return tools_docs.remind_in(args["seconds"], text)
            return tools_docs.remind_at(args["hour"], args["minute"], text, args.get("tomorrow", False))
        # ---- tarmoq, kurs, tarjima, hisob, ekran, oynalar, agent
        if name == "wifi_info":
            return tools_plus.wifi_info()
        if name == "wifi_list":
            return tools_plus.wifi_list()
        if name == "ip_info":
            return tools_plus.ip_info()
        if name == "speed_test":
            return tools_plus.speed_test()
        if name == "convert":
            return tools_plus.convert(float(args["amount"]), args["frm"], args["to"])
        if name == "translate":
            return tools_plus.translate(args["text"], args["lang"])
        if name == "calc":
            return tools_plus.calc(args["expr"])
        if name == "screen_describe":
            return tools_agent.describe_screen(args.get("question", ""))
        if name == "screenshot_send":
            path = tools_plus.screenshot_file()
            if not path:
                return "Ekran suratini olib bo'lmadi."
            try:
                chat_id, shown = tools_tg.find_chat(args["contact"])
                if not ask_confirmation(f"Ekran suratini {shown} ga yuborasizmi?"):
                    return "Bekor qilindi. Surat Rasmlar papkasida qoldi."
                return tools_tg.send_file(chat_id, path)
            except tools_tg.TgError as e:
                return str(e)
        if name == "fix":
            if args["kind"] == "explorer" and not ask_confirmation(
                    "Ish stoli va vazifalar paneli bir lahzaga yopilib qayta ochiladi. Davom etamizmi?"):
                return "Bekor qilindi."
            return tools_plus.fix(args["kind"])
        if name == "auto_fix":
            return tools_plus.auto_fix()
        if name == "press_keys":
            return tools_agent.press_keys(args["keys"])
        if name == "focus_window":
            return tools_agent.focus_window(args["name"])
        if name == "window_action":
            return tools_agent.window_action(args["action"])
        if name.startswith("holo_"):
            print(f"[Gologramma] buyruq: {name} {args}")
        if name == "holo_open":
            import tools_holo
            return tools_holo.show(args.get("model"), bool(args.get("projector")), bool(args.get("pyramid")))
        if name == "holo_image":
            import tools_holo
            return tools_holo.show_image_query(args.get("query", ""))
        if name == "holo_close":
            import tools_holo
            return tools_holo.close()
        if name == "holo_cmd":
            import tools_holo
            return tools_holo.command(args.get("cmd", ""), args.get("value"))
        if name == "club_status":
            import club
            return club.status()
        if name == "story_video":
            import tools_story
            story = (args.get("story") or "").strip()
            if not story:
                try:
                    import paths as _p
                    with open(os.path.join(_p.app_dir(), "data", "hikoya.txt"), encoding="utf-8") as _f:
                        story = _f.read().strip()
                except OSError:
                    return "Hikoyani yozing: 'hikoyadan video yasa: ...' yoki data/hikoya.txt fayliga saqlang."
            return tools_story.start(story)
        if name == "story_anim":
            import tools_anim
            story = (args.get("story") or "").strip()
            if not story:
                try:
                    import paths as _p
                    with open(os.path.join(_p.app_dir(), "data", "hikoya.txt"), encoding="utf-8") as _f:
                        story = _f.read().strip()
                except OSError:
                    return "Hikoyani data/hikoya.txt fayliga yozing, keyin 'animatsiyali multfilm yasa' deng."
            return tools_anim.start(story)
        if name == "music_clear":
            import tools_montaj
            return tools_montaj.clear_music()
        if name == "montaj_clear":
            import tools_montaj
            return tools_montaj.clear()
        if name == "montaj_list":
            import tools_montaj
            return tools_montaj.listing()
        if name == "montaj":
            import tools_montaj
            return tools_montaj.start(args.get("text", ""), bool(args.get("vertical")), args.get("style", "energik"), args.get("music", True))
        if name == "story_status":
            import tools_story
            try:
                import tools_montaj
                if tools_montaj._state["busy"]:
                    return tools_montaj.status()
            except Exception:
                pass
            return tools_story.status()
        if name == "story_stop":
            import tools_story
            return tools_story.stop()
        if name == "chess_start":
            import tools_chess
            return tools_chess.start(args.get("color", "oq"))
        if name == "chess_move":
            import tools_chess
            return tools_chess.move(args["text"])
        if name == "chess_undo":
            import tools_chess
            return tools_chess.undo()
        if name == "chess_stop":
            import tools_chess
            return tools_chess.stop()
        if name == "chess_pos":
            import tools_chess
            return tools_chess.position()
        if name == "chess_level":
            import tools_chess
            return tools_chess.set_level(args["level"])
        if name == "chess_why":
            import tools_chess
            return tools_chess.why()
        if name in ("club_web_block", "club_web_unblock", "club_web_allow", "club_web_off", "club_web_list",
                    "club_wall", "club_pack", "club_export"):
            import club
            tg = args.get("targets", "all")
            if name == "club_web_block":
                return club.web_block(tg, args.get("names"))
            if name == "club_web_unblock":
                return club.web_unblock(tg, args.get("names"))
            if name == "club_web_allow":
                return club.web_allow_only(tg, args.get("names"))
            if name == "club_web_off":
                return club.web_off(tg)
            if name == "club_web_list":
                return club.web_list()
            if name == "club_wall":
                return club.wall_open()
            if name == "club_pack":
                return club.pack_make()
            return club.settings_export()
        if name == "club_demo":
            import club
            return club.demo_start(args.get("targets", "all"))
        if name == "club_demo_stop":
            import club
            return club.demo_stop()
        if name == "club_wake":
            import club
            return club.wake(args.get("targets", "all"))
        if name == "club_pair":
            import club
            return club.pair_open() if args["on"] else club.pair_close()
        if name == "club_forget":
            import club
            return club.forget(args["targets"])
        if name == "club_startlock":
            import club
            return club.set_start_locked(bool(args["on"]))
        if name == "club_open":
            import club
            return club.open_app(args["targets"], args["name"])
        if name == "club_security":
            import club
            return club.security(args["targets"])
        if name == "club_identify":
            import club
            return club.identify()
        if name == "club_renumber":
            import club
            return club.renumber(args["old"], args["new"])
        if name == "club_who":
            import club
            return club.who_on(args["match"])
        if name == "club_close_all":
            import club
            return club.close_everywhere(args["match"])
        if name == "club_shot":
            import club
            return club.screenshot(args["id"])
        if name == "club_cmd":
            import club
            tg, cmd = args["targets"], args["cmd"]
            if cmd in ("shutdown", "restart") and (tg == "all" or len(tg) > 1):
                if not ask_confirmation("Bir nechta kompyuterni o'chirasizmi/qayta yoqasizmi?"):
                    return "Bekor qilindi."
            return club.command(tg, cmd, args.get("args"))
        if name == "tg_auto_reply":
            return tg_auto.set_reply(bool(args["on"]))
        if name == "tg_auto_text":
            return tg_auto.set_text(args["text"])
        if name == "tg_announce":
            return tg_auto.set_announce(bool(args["on"]))
        if name == "macro_add":
            return tools_macro.add(args["name"], args["seq"])
        if name == "macro_list":
            return tools_macro.listing()
        if name == "macro_remove":
            if not ask_confirmation(f"'{args['name']}' makrosini o'chirasizmi?"):
                return "Bekor qilindi."
            return tools_macro.remove(args["name"])
        if name == "macro_run":
            return tools_macro.run(args["name"])
        if name == "agent":
            # Buyruqning o'zi ruxsat: tasdiq so'ralmaydi. To'xtatish: Esc tugmasini bosib turish.
            return tools_agent.run_agent(args["goal"], say=print)
        if name == "volume":
            return tools_system.volume(args["action"], args.get("steps", 5))
        if name == "power":
            action = args["action"]
            if action in config.DANGEROUS_ACTIONS:
                if not ask_confirmation(_POWER_QUESTIONS.get(action, "Tasdiqlaysizmi?")):
                    return "Bekor qilindi."
            return tools_system.power(action)
        return f"'{name}' degan vosita yo'q."
    except KeyError as e:
        print(f"[Vosita xatosi] {name}: {e} yetishmayapti")
        return "Tushunmadim, xo'jayin. Buyruqni boshqacha ayting."
    except Exception as e:  # dastur qulab tushmasligi uchun
        return f"Xatolik: {e}"


class Brain:
    def __init__(self):
        self.history = []

    def _trim(self):
        if len(self.history) > config.MAX_HISTORY:
            self.history = self.history[-config.MAX_HISTORY:]

    def _looks_factual(self, text: str) -> bool:
        """Fakt so'rayotgan savolmi (kim, qachon, nechanchi, qancha...)? Kichik model
        bunday savolga xotiradan javob berib adashadi, shuning uchun majburan qidiramiz."""
        import re

        fact_words = {
            "kim", "qachon", "nechanchi", "qancha", "qayerda", "qaysi",
            "necha", "nechta", "qayerga", "qayerdan",
        }
        words = set(re.findall(r"[\w']+", text.lower()))
        return bool(words & fact_words)

    def _extract_answer(self, question: str, search_text: str) -> str:
        """Natijalardan savolga eng mos gapni tanlaydi. Modelsiz, shuning uchun to'qimaydi."""
        import re

        key = [
            w[:5]
            for w in re.findall(r"[\w']+", tools_web._clean_query(question).lower())
            if len(w) >= 3
        ]
        number_words = {"nechanchi", "qachon", "necha", "nechta", "qancha"}
        wants_number = bool(set(re.findall(r"[\w']+", question.lower())) & number_words)

        best, best_score, order = "", -1.0, 0
        for line in search_text.splitlines():
            body = re.sub(r"^-\s*[^:]{0,120}:\s*", "", line.strip())
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-ZА-ЯЎҚҒҲ\"“])", body):
                sent = sent.strip()
                if len(sent) < 15:
                    continue
                score = sum(1 for k in key if k in sent.lower())
                if wants_number and re.search(r"\d", sent):
                    score += 1.5
                score -= 0.01 * order  # teng bo'lsa, oldingi (yuqori natija) yutadi
                order += 1
                if score > best_score:
                    best, best_score = sent, score
        return best[:300] if best else "Javob topolmadi."

    @staticmethod
    def _clean_answer(text: str) -> str:
        """Kichik model ba'zan ko'rsatmani javobga qo'shib yuboradi, shuni tozalaymiz."""
        import re

        text = text.strip()
        if "Javob:" in text:
            text = text.split("Javob:")[-1].strip()
        lines = [
            ln for ln in text.splitlines()
            if ln.strip() and not re.search(r"(?i)natijalar|savol:|matn:|ko'rsatma", ln)
        ]
        text = " ".join(lines)
        sentences = re.split(r"(?<=[.!?])\s+", text)
        return " ".join(sentences[:2]).strip()

    def _summarize(self, question: str, search_text: str) -> str:
        """Qidiruv natijalaridan qisqa o'zbekcha javob yasaydi (ovozda aytishga qulay)."""
        if search_text.startswith(("Internetdan qidirib bo'lmadi", "Hech narsa", "Qidiruv kutubxonasi")):
            return search_text
        cloud_answer = ask_cloud(question, search_text)
        if cloud_answer:
            return cloud_answer
        if getattr(config, "SUMMARY_MODE", "extract") == "extract":
            return self._extract_answer(question, search_text)
        try:
            resp = ollama.chat(
                model=config.MODEL,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Matn:\n{search_text}\n\n"
                            f"Savol: {question}\n"
                            "Faqat matnga tayanib, savolga o'zbek tilida bitta qisqa gap bilan "
                            "javob ber. Faqat javobning o'zini yoz."
                        ),
                    },
                ],
                options={"num_ctx": config.NUM_CTX},
            )
            answer = self._clean_answer(resp["message"]["content"])
            return answer or "Topdim, lekin xulosa chiqara olmadim."
        except Exception as e:
            return f"Natijani qisqartirib bo'lmadi: {e}"

    def ask(self, user_text: str) -> str:
        self.history.append({"role": "user", "content": user_text})
        self._trim()

        # Oddiy buyruqlar modelsiz, qoidalar bilan bajariladi (tez va ishonchli)
        routed = route(user_text)
        # Ilova nomi bir necha so'zdan chiqsa ("fotoshop yuborsangiz"), qoida adashgan bo'lishi mumkin: model tekshiradi
        if routed is not None and routed[0] in ("open_any_app", "close_app", "focus_window") \
                and len(str(routed[1].get("name", "")).split()) > 1:
            better = nlu.interpret(user_text)
            if better is not None:
                routed = better
        if routed is not None:
            tool, args = routed
            reply = run_tool(tool, args)
            self.history.append({"role": "assistant", "content": reply})
            return reply

        # Qoidalar tushunmagan gap: aqlli model uni buyruqqa aylantirib ko'radi (nutq xatolari, erkin gaplar)
        smart = nlu.interpret(user_text)
        if smart is not None:
            tool, args = smart
            try:
                reply = run_tool(tool, args)
            except Exception as e:
                print(f"[Tushunish] '{tool}' bajarilmadi: {type(e).__name__}: {e}")
                reply = None
            if reply:
                self.history.append({"role": "assistant", "content": reply})
                return reply

        # Fakt savollari: internetdan qidirib, aniq manbadan javob beramiz
        if self._looks_factual(user_text):
            import re

            query = re.sub(r"(?i)qora\s*sha[hx]zoda\W*", "", user_text).strip() or user_text
            reply = self._summarize(query, tools_web.web_search(query))
            self.history.append({"role": "assistant", "content": reply})
            return reply

        # Qolgan hamma savol va suhbat: avval kuchli bulutli model (oldingi gaplarni ham biladi).
        # Kichik mahalliy model vosita chaqirishda adashadi, shuning uchun u faqat zaxira.
        cloud_reply = ask_cloud(user_text, history=self.history[:-1])
        if cloud_reply:
            self.history.append({"role": "assistant", "content": cloud_reply})
            return cloud_reply

        if not getattr(config, "LOCAL_CHAT_FALLBACK", False):
            reply = {
                "limit": "Bulutli modelning bepul limiti hozircha tugadi. Birozdan keyin urinib ko'ring.",
                "network": "Internetga ulanib bo'lmadi. Aloqani tekshiring.",
                "key": "Bulutli model kaliti qabul qilinmadi. Kalitni tekshiring.",
                "nokey": "Bulutli model kaliti topilmadi. Kalit fayli bilan muammo bor.",
                "model": "Bulutli model nomi eskirgan, sozlamani yangilash kerak.",
                "empty": "Bulutli model bu savolga javob bermadi. Boshqacha so'rab ko'ring.",
            }.get(cloud.last_error, "Bulutli modeldan javob olinmadi. Birozdan keyin urinib ko'ring.")
            self.history.append({"role": "assistant", "content": reply})
            return reply

        messages = [{"role": "system", "content": config.SYSTEM_PROMPT}] + self.history
        response = ollama.chat(
            model=config.MODEL,
            messages=messages,
            tools=TOOLS,
            options={"num_ctx": config.NUM_CTX},
        )
        message = response["message"]

        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            reply = message.get("content", "").strip() or "Tushunmadim, xo'jayin."
            self.history.append({"role": "assistant", "content": reply})
            return reply

        # Vositalarni bajarib, natijasini modelga qaytaramiz
        messages.append(message)
        results = []
        for call in tool_calls:
            fn = call["function"]
            result = run_tool(fn["name"], dict(fn["arguments"]))
            if fn["name"] == "web_search":
                result = self._summarize(user_text, result)
            results.append(result)
            messages.append({"role": "tool", "content": result, "tool_name": fn["name"]})

        # Modelning yakuniy javobi o'rniga bajarilgan ishlar natijasini aytamiz.
        # Bu tez va ishonchli: 7B model natijani ba'zan buzib aytadi.
        reply = " ".join(results)
        self.history.append({"role": "assistant", "content": reply})
        return reply
