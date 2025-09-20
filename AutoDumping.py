# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import os
import re
from threading import Thread
import time
from logging import getLogger
from collections import defaultdict

from telebot.types import InlineKeyboardMarkup as Markup, InlineKeyboardButton as Btn, CallbackQuery
from telebot.apihelper import ApiTelegramException
from tg_bot.utils import escape as esc
from tg_bot import CBT as TG_CONST
import FunPayAPI.types
from typing import TYPE_CHECKING, List, Dict, Any

if TYPE_CHECKING:
    from cardinal import Cardinal

# ==================== МЕТАДАННЫЕ ПЛАГИНА ====================
NAME = "AutoDumping"
VERSION = "16.0.0"
DESCRIPTION = "Добавлено управление валютой и другие улучшения."
CREDITS = "Gemini"
UUID = "a6e8b4d0-1c2a-4f9b-8d6e-0a1b2c3d4f5e"
SETTINGS_PAGE = True

# ==================== ПУТИ И КОНСТАНТЫ =====================
PLUGIN_DIR = f"storage/plugins/{NAME}_{UUID}/"
CONFIG_FILE_PATH = f"{PLUGIN_DIR}/config.json"
STATS_FILE_PATH = f"{PLUGIN_DIR}/competitor_stats.json"

P = "ADMP"
# Меню
CB_MAIN_MENU = f"{P}_main"
CB_SETTINGS_MENU = f"{P}_sett"
# Глобальные
CB_TOGGLE_GLOBAL = f"{P}_t_glob"
# Группы
CB_VIEW_GROUP = f"{P}_v_grp"
CB_CREATE_GROUP = f"{P}_c_grp"
CB_TOGGLE_GROUP = f"{P}_t_grp"
CB_DELETE_GROUP_CONFIRM = f"{P}_d_grp_c"
CB_DELETE_GROUP_EXEC = f"{P}_d_grp_e"
# Лоты
CB_MASS_ADD_LOTS_MENU = f"{P}_mass_add"
CB_TOGGLE_LOT_SELECTION = f"{P}_tgl_sel"
CB_FINISH_LOT_SELECTION = f"{P}_fin_sel"
CB_CONFIG_LOT = f"{P}_cfg_lot"
CB_DELETE_LOT = f"{P}_del_lot"
# Настройки лота
CB_TOGGLE_ENABLED = f"{P}_t_en"
CB_SET_KEYWORDS = f"{P}_s_kw"
CB_SET_MIN_PRICE = f"{P}_s_min"
CB_SET_UNDERCUT = f"{P}_s_und"
CB_SET_AD_THRESHOLD = f"{P}_s_adth"
CB_SET_SMART_AD_UNDERCUT = f"{P}_s_sadu"
CB_SMART_KEYWORDS = f"{P}_smart_kw"
# Общие настройки
CB_SET_INTERVAL = f"{P}_s_int"
CB_TOGGLE_NOTIFICATIONS = f"{P}_t_notif"
CB_SET_CURRENCY = f"{P}_s_curr"  # Новая константа для валюты
# ЧС
CB_MANAGE_BLACKLIST = f"{P}_m_bl"
CB_ADD_TO_BLACKLIST = f"{P}_add_bl"
CB_IGNORE_BLACKLIST = f"{P}_ign_bl"
# Пресеты
CB_MANAGE_PRESETS = f"{P}_m_prs"
CB_CREATE_PRESET = f"{P}_c_prs"
CB_EDIT_PRESET = f"{P}_e_prs"
CB_DELETE_PRESET = f"{P}_d_prs"
CB_SET_PRESET_VALUE = f"{P}_s_prsv"
CB_TOGGLE_PRESET_SMART_AD = f"{P}_t_prsad"
CB_APPLY_PRESET_TO_GROUP = f"{P}_apl_prs"
CB_SELECT_PRESET_TO_APPLY = f"{P}_sel_prs"
CB_DUMMY = f"{P}_dummy"

logger = getLogger(f"FPC.{NAME}")


class AutoDumpingPlugin:
    def __init__(self, cardinal: Cardinal):
        self.cardinal = cardinal
        self.tg = cardinal.telegram
        self.account = cardinal.account
        self.active_stages = {}
        self.config = {}
        self.competitor_stats = defaultdict(lambda: {"timestamps": []})
        self.notified_bots = set()

    def load(self):
        self.load_config()
        self.load_stats()
        self.register_handlers()
        Thread(target=self.monitoring_loop, daemon=True).start()
        logger.info(f"Плагин {NAME} v{VERSION} загружен.")

    def load_config(self):
        os.makedirs(PLUGIN_DIR, exist_ok=True)
        try:
            with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                self.config = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self.config = self.get_default_config()
        if "monitored_lots" in self.config:
            self.config["groups"] = {"Default": {"enabled": True, "lots": self.config.pop("monitored_lots")}}
        default_keys = self.get_default_config()
        for key, value in default_keys.items():
            self.config.setdefault(key, value)
        self.save_config()

    def get_default_config(self) -> dict:
        return {
            "monitoring_interval_seconds": 300, "notifications_enabled": True, "global_enabled": True,
            "currency_symbol": "$",  # Настройка валюты по умолчанию
            "blacklist": [], "groups": {"Default": {"enabled": True, "lots": []}},
            "presets": {
                "Сбалансированный": {"undercut_by": 1.0, "smart_ad_enabled": True, "smart_ad_undercut": 1.0},
                "Агрессивный": {"undercut_by": 2.0, "smart_ad_enabled": False, "smart_ad_undercut": 1.0}
            }
        }
    
    def save_config(self):
        with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=4, ensure_ascii=False)

    def load_stats(self):
        try:
            with open(STATS_FILE_PATH, "r", encoding="utf-8") as f:
                self.competitor_stats.update(json.load(f))
        except (FileNotFoundError, json.JSONDecodeError):
            self.competitor_stats = defaultdict(lambda: {"timestamps": []})
    
    def save_stats(self):
        with open(STATS_FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(self.competitor_stats, f, indent=4, ensure_ascii=False)

    def register_handlers(self):
        handlers = {
            f"{TG_CONST.PLUGIN_SETTINGS}:{UUID}": self.h_main_menu, CB_MAIN_MENU: self.h_main_menu,
            CB_SETTINGS_MENU: self.h_settings_menu, CB_TOGGLE_GLOBAL: self.h_toggle_global,
            CB_VIEW_GROUP: self.h_view_group, CB_CREATE_GROUP: self.h_create_group,
            CB_TOGGLE_GROUP: self.h_toggle_group, CB_DELETE_GROUP_CONFIRM: self.h_delete_group,
            CB_DELETE_GROUP_EXEC: self.h_delete_group,
            CB_MASS_ADD_LOTS_MENU: self.h_mass_add_lots_menu, CB_TOGGLE_LOT_SELECTION: self.h_toggle_lot_selection,
            CB_FINISH_LOT_SELECTION: self.h_finish_lot_selection,
            CB_CONFIG_LOT: self.h_config_lot, CB_DELETE_LOT: self.h_delete_lot,
            CB_TOGGLE_ENABLED: self.h_lot_config_actions,
            CB_SET_KEYWORDS: self.h_lot_config_actions, CB_SET_MIN_PRICE: self.h_lot_config_actions,
            CB_SET_UNDERCUT: self.h_lot_config_actions, CB_SET_AD_THRESHOLD: self.h_lot_config_actions,
            CB_SET_SMART_AD_UNDERCUT: self.h_lot_config_actions, CB_SMART_KEYWORDS: self.h_lot_config_actions,
            CB_SET_INTERVAL: self.h_set_interval, CB_TOGGLE_NOTIFICATIONS: self.h_toggle_notifications,
            CB_SET_CURRENCY: self.h_set_currency, # Новый обработчик
            CB_MANAGE_BLACKLIST: self.h_manage_blacklist, CB_ADD_TO_BLACKLIST: self.h_add_to_blacklist, 
            CB_IGNORE_BLACKLIST: self.h_ignore_blacklist,
            CB_MANAGE_PRESETS: self.h_manage_presets, CB_CREATE_PRESET: self.h_preset_actions,
            CB_EDIT_PRESET: self.h_edit_preset, CB_DELETE_PRESET: self.h_preset_actions,
            CB_SET_PRESET_VALUE: self.h_set_preset_value, CB_TOGGLE_PRESET_SMART_AD: self.h_set_preset_value,
            CB_APPLY_PRESET_TO_GROUP: self.h_apply_preset_to_group,
            CB_SELECT_PRESET_TO_APPLY: self.h_apply_preset_to_group,
        }
        for cb_prefix, handler in handlers.items():
            self.tg.cbq_handler(handler, lambda c, p=cb_prefix: c.data.startswith(p))
        self.tg.msg_handler(self.h_text_input_handler, func=lambda m: self.active_stages.get(m.chat.id) is not None)

    def monitoring_loop(self):
        logger.info("Запущен основной цикл мониторинга цен.")
        time.sleep(15)
        while True:
            interval = self.config.get("monitoring_interval_seconds", 300)
            try:
                if not self.config.get("global_enabled", True): time.sleep(60); continue
                profile = self.account.get_user(self.account.id)
                if not profile: logger.error("Не удалось получить профиль."); time.sleep(60); continue
                my_lots_list = profile.get_lots()
                for group_name, group_data in self.config.get("groups", {}).items():
                    if not group_data.get("enabled", True): continue
                    lots_to_check = [lot for lot in group_data.get("lots", []) if lot.get("enabled")]
                    if not lots_to_check: continue
                    logger.info(f"Проверяю {len(lots_to_check)} лотов в группе '{group_name}'.")
                    for lot_config in lots_to_check:
                        self.process_lot(lot_config, my_lots_list)
                        time.sleep(20)
            except Exception as e:
                logger.error(f"Критическая ошибка в цикле мониторинга: {e}", exc_info=True)
            logger.info(f"Итерация завершена. Следующая через {interval} секунд.")
            time.sleep(interval)

    def process_lot(self, lot_config: dict, my_lots_list: List[FunPayAPI.types.LotShortcut]):
        lot_id = lot_config.get("lot_id")
        description = lot_config.get("description", f"Лот {lot_id}")
        try:
            my_lot_shortcut = next((l for l in my_lots_list if l.id == lot_id), None)
            if not my_lot_shortcut: return
            my_lot_fields_obj = self.account.get_lot_fields(lot_id)
            if not my_lot_fields_obj: return
            my_lot_fields = my_lot_fields_obj.fields
            if my_lot_fields.get("active") != "on": return
            my_seller_price, my_buyer_price = float(my_lot_fields.get("price", "inf")), float(my_lot_shortcut.price)
            price_ratio = my_seller_price / my_buyer_price if my_buyer_price > 0 else 0.92
            keywords = [kw.strip().lower() for kw in lot_config.get("keywords", [])]
            if not keywords: return
            subcategory_id = int(my_lot_fields.get("node_id"))
            public_lots = self.account.get_subcategory_public_lots(FunPayAPI.types.SubCategoryTypes.COMMON, subcategory_id)
            time.sleep(5)
            blacklist = [name.lower().strip() for name in self.config.get("blacklist", [])]
            # ИЗМЕНЕНИЕ: .nickname -> .name
            competitors = [lot for lot in public_lots if lot.seller.id != self.account.id and all(kw in lot.description.lower() for kw in keywords) and lot.seller.name.lower() not in blacklist]
            self.analyze_competitors(competitors)
            ad_threshold = lot_config.get("anti_dumping_threshold", my_seller_price)
            if not competitors:
                if my_seller_price < ad_threshold:
                    self.update_lot_price(lot_id, my_lot_fields, ad_threshold, ad_threshold / price_ratio, "Возврат к базовой цене")
                return
            min_competitor_buyer_price = min(float(c.price) for c in competitors)
            min_price_limit = lot_config.get("minimum_price", 0.0)
            undercut_by = lot_config.get("undercut_by", 1.0)
            target_buyer_price_dump = min_competitor_buyer_price - undercut_by
            if my_buyer_price >= target_buyer_price_dump:
                target_seller_price = target_buyer_price_dump * price_ratio
                if target_seller_price >= min_price_limit and abs(my_seller_price - target_seller_price) > 0.01:
                    self.update_lot_price(lot_id, my_lot_fields, target_seller_price, target_buyer_price_dump, "Демпинг")
                return
            if lot_config.get("smart_ad_enabled"):
                smart_ad_undercut = lot_config.get("smart_ad_undercut", 1.0)
                target_buyer_price_smart = min_competitor_buyer_price - smart_ad_undercut
                if my_buyer_price < target_buyer_price_smart:
                    new_seller_price_smart = target_buyer_price_smart * price_ratio
                    if new_seller_price_smart > my_seller_price:
                        self.update_lot_price(lot_id, my_lot_fields, new_seller_price_smart, target_buyer_price_smart, "💡 Умный анти-демпинг")
        except Exception as e:
            logger.error(f"Ошибка при обработке лота '{description}': {e}", exc_info=True)

    def analyze_competitors(self, competitors: List[FunPayAPI.types.Lot]):
        now = time.time()
        for c in competitors:
            c_id = str(c.seller.id)
            stats = self.competitor_stats[c_id]
            stats["timestamps"] = [ts for ts in stats["timestamps"] if now - ts < 3600]
            last_price = stats.get("last_price")
            if last_price is not None and float(c.price) != last_price: stats["timestamps"].append(now)
            # ИЗМЕНЕНИЕ: c.seller.nickname -> c.seller.name
            stats["last_price"], stats["nickname"] = float(c.price), c.seller.name
            if len(stats["timestamps"]) > 3 and c_id not in self.notified_bots:
                self.notified_bots.add(c_id)
                # ИЗМЕНЕНИЕ: c.seller.nickname -> c.seller.name
                msg = (f"⚠️ <b>{NAME}: Обнаружен возможный бот!</b>\n"
                       f"Пользователь <b>{esc(c.seller.name)}</b> изменил цену более 3 раз за последний час.\n"
                       f"Добавить его в черный список?")
                kb = Markup().add(
                    # ИЗМЕНЕНИЕ: c.seller.nickname -> c.seller.name
                    Btn("✅ Да, в ЧС", callback_data=f"{CB_ADD_TO_BLACKLIST}:{c.seller.name}"),
                    Btn("❌ Нет", callback_data=f"{CB_IGNORE_BLACKLIST}:{c_id}")
                )
                try: self.tg.bot.send_message(self.cardinal.MAIN_CFG["Telegram"].getint("admin_id"), msg, parse_mode="HTML", reply_markup=kb)
                except Exception as e: logger.error(f"Не удалось отправить уведомление о боте: {e}")
        self.save_stats()

    def update_lot_price(self, lot_id: int, lot_fields: dict, new_seller_price: float, new_buyer_price: float, reason: str):
        description = lot_fields.get("fields[summary][ru]", f"Лот {lot_id}")
        try:
            lot_fields["price"] = str(round(new_seller_price, 2))
            self.account.save_lot(FunPayAPI.types.LotFields(lot_id, lot_fields))
            if self.config.get("notifications_enabled", True):
                currency = self.config.get("currency_symbol", "$")
                msg = (f"⚙️ <b>{NAME}</b>\n<i>[{esc(reason)}]</i> Цена лота <b>{esc(description)}</b> изменена.\n"
                       f"Новая цена: <code>{new_buyer_price:.2f}</code> {esc(currency)} / <code>{new_seller_price:.2f}</code> {esc(currency)}.")
                self.tg.bot.send_message(self.cardinal.MAIN_CFG["Telegram"].getint("admin_id"), msg, parse_mode="HTML")
        except Exception as e:
            logger.error(f"Не удалось обновить цену для лота '{description}': {e}")
    
    def edit_or_send(self, chat_id, message_id, text, markup):
        try:
            self.tg.bot.edit_message_text(text, chat_id, message_id, reply_markup=markup, parse_mode="HTML")
        except ApiTelegramException as e:
            if "message is not modified" not in str(e):
                try: self.tg.bot.send_message(chat_id, text, reply_markup=markup, parse_mode="HTML")
                except Exception as e2: logger.error(f"Не удалось отправить сообщение после ошибки редактирования: {e2}")

    def h_main_menu(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        if c.message.chat.id in self.active_stages: del self.active_stages[c.message.chat.id]
        self.edit_or_send(c.message.chat.id, c.message.id, f"⚙️ {NAME} v{VERSION}", self.m_main_menu())

    def h_settings_menu(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        self.edit_or_send(c.message.chat.id, c.message.id, "⚙️ Общие настройки", self.m_settings_menu())

    def h_toggle_global(self, c: CallbackQuery):
        new_state = not self.config.get("global_enabled", True)
        self.config["global_enabled"] = new_state
        self.save_config()
        self.tg.bot.answer_callback_query(c.id, f"Весь мониторинг {'ВКЛ' if new_state else 'ВЫКЛ'}")
        if not new_state:
            lots_to_reset = [lot for group in self.config["groups"].values() for lot in group["lots"] if group.get("enabled") and lot.get("enabled")]
            Thread(target=self.handle_price_reset, args=(lots_to_reset,)).start()
        self.h_main_menu(c)
        
    def h_view_group(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        if c.message.chat.id in self.active_stages: del self.active_stages[c.message.chat.id]
        _, group_name, page_str = c.data.split(":")
        self.edit_or_send(c.message.chat.id, c.message.id, f"🗂️ Группа: <b>{esc(group_name)}</b>", self.m_group_view_menu(group_name, int(page_str)))
        
    def h_create_group(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        self.active_stages[c.message.chat.id] = {"step": CB_CREATE_GROUP, "message_id": c.message.id}
        self.edit_or_send(c.message.chat.id, c.message.id, "✏️ Введите название для новой группы.\n\nОтправьте /cancel для отмены.", None)

    def h_toggle_group(self, c: CallbackQuery):
        group_name = c.data.split(":")[1]
        if (group := self.config["groups"].get(group_name)):
            new_state = not group.get("enabled", True)
            group["enabled"] = new_state
            self.save_config()
            self.tg.bot.answer_callback_query(c.id, f"Группа '{esc(group_name)}' {'ВКЛЮЧЕНА' if new_state else 'ВЫКЛЮЧЕНА'}")
            if not new_state:
                lots_to_reset = [lot for lot in group["lots"] if lot.get("enabled")]
                Thread(target=self.handle_price_reset, args=(lots_to_reset,)).start()
            self.h_main_menu(c)

    def h_delete_group(self, c: CallbackQuery):
        _, action, group_name = c.data.split(":")
        if action == "confirm":
            text = f"❗️ Вы уверены, что хотите удалить группу <b>{esc(group_name)}</b> и все лоты в ней?"
            kb = Markup().add(Btn("✅ Да, удалить", callback_data=f"{CB_DELETE_GROUP_EXEC}:exec:{group_name}"), Btn("⬅️ Нет, назад", callback_data=f"{CB_VIEW_GROUP}:{group_name}:0"))
            self.edit_or_send(c.message.chat.id, c.message.id, text, kb)
        elif action == "exec" and group_name in self.config["groups"]:
            del self.config["groups"][group_name]
            self.save_config()
            self.tg.bot.answer_callback_query(c.id, "✅ Группа удалена.")
            self.h_main_menu(c)
    
    def h_mass_add_lots_menu(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        _, group_name, page_str = c.data.split(":")
        if self.active_stages.get(c.message.chat.id, {}).get("step") != CB_MASS_ADD_LOTS_MENU:
            self.active_stages[c.message.chat.id] = {"step": CB_MASS_ADD_LOTS_MENU, "group_name": group_name, "selected_ids": []}
        self._display_mass_add_menu(c.message.chat.id, c.message.id, group_name, int(page_str))

    def h_toggle_lot_selection(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        _, group_name, page_str, lot_id_str = c.data.split(":")
        lot_id = int(lot_id_str)
        if (stage := self.active_stages.get(c.message.chat.id)) and stage.get("step") == CB_MASS_ADD_LOTS_MENU:
            if lot_id in stage["selected_ids"]: stage["selected_ids"].remove(lot_id)
            else: stage["selected_ids"].append(lot_id)
            self._display_mass_add_menu(c.message.chat.id, c.message.id, group_name, int(page_str))
    
    def h_finish_lot_selection(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id, "Добавляю лоты...")
        if not (stage := self.active_stages.pop(c.message.chat.id, None)) or stage.get("step") != CB_MASS_ADD_LOTS_MENU: return
        group_name, added_count = stage["group_name"], 0
        for lot_id in stage.get("selected_ids", []):
            try:
                fields = self.account.get_lot_fields(lot_id).fields
                price = float(fields.get("price", 0))
                new_lot = {"lot_id": lot_id, "node_id": int(fields.get("node_id")), "description": fields.get("fields[summary][ru]", f"Лот {lot_id}"),"enabled": True, "smart_ad_enabled": True, "keywords": [], "minimum_price": price, "undercut_by": 1.0, "smart_ad_undercut": 1.0, "anti_dumping_threshold": price}
                self.config["groups"][group_name]["lots"].append(new_lot)
                added_count += 1
            except Exception as e:
                logger.error(f"Не удалось добавить лот {lot_id}: {e}")
        if added_count > 0: self.save_config(); self.tg.bot.answer_callback_query(c.id, f"✅ Добавлено {added_count} лотов.")
        self.edit_or_send(c.message.chat.id, c.message.id, f"🗂️ Группа: <b>{esc(group_name)}</b>", self.m_group_view_menu(group_name, 0))

    def h_config_lot(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        _, group_name, lot_index_str, page_str = c.data.split(":")
        self.send_lot_config_menu(c.message.chat.id, c.message.id, group_name, int(lot_index_str), int(page_str))
    
    def h_delete_lot(self, c: CallbackQuery):
        _, group_name, lot_index_str, page_str = c.data.split(":")
        try:
            self.config["groups"][group_name]["lots"].pop(int(lot_index_str))
            self.save_config()
            self.tg.bot.answer_callback_query(c.id, "✅ Лот удален.")
            self.h_view_group(type('obj', (object,), {'data': f":{group_name}:{page_str}", 'message': c.message}))
        except IndexError:
            self.tg.bot.answer_callback_query(c.id, "❌ Лот не найден.", show_alert=True)

    def h_lot_config_actions(self, c: CallbackQuery):
        action, group_name, lot_index_str, page_str = c.data.split(":")
        lot_index, page = int(lot_index_str), int(page_str)
        lot_config = self.config["groups"][group_name]["lots"][lot_index]
        msg = ""
        if action == CB_TOGGLE_ENABLED:
            new_state = not lot_config.get("enabled", False)
            lot_config["enabled"] = new_state
            lot_config["smart_ad_enabled"] = new_state # Связываем Умный АД с основным переключателем
            msg = "Мониторинг и Умный АД ВКЛ" if new_state else "Мониторинг и Умный АД ВЫКЛ"
            if not new_state: # Если выключаем, сбрасываем цену
                Thread(target=self.handle_price_reset, args=([lot_config],)).start()
        elif action == CB_SMART_KEYWORDS:
            title = lot_config.get("description", "")
            raw_keywords = re.split(r'[\s\W,.-]+', title.lower())
            stop_words = {"для", "на", "от", "с", "и", "в"}
            smart_kws = list(dict.fromkeys([kw for kw in raw_keywords if len(kw) > 2 and kw not in stop_words]))
            time_patterns = re.findall(r'(\d+)\s*(месяц|день|год|неделя)', title.lower())
            for num, unit in time_patterns: smart_kws.append(f"{num} {unit}")
            lot_config["keywords"] = smart_kws; msg = f"Установлены ключи: {', '.join(smart_kws)}"
        else:
            self.active_stages[c.message.chat.id] = {"step": action, "group_name": group_name, "lot_index": lot_index, "page": page, "message_id": c.message.id}
            currency = self.config.get("currency_symbol", "$")
            message_map = {
                CB_SET_KEYWORDS: "✏️ Введите ключевые слова через запятую.", 
                CB_SET_MIN_PRICE: f"💰 Введите минимальную цену в {currency}.", 
                CB_SET_UNDERCUT: f"🔪 Введите шаг демпинга в {currency}.", 
                CB_SET_AD_THRESHOLD: f"📈 Введите цену для возврата в {currency}.", 
                CB_SET_SMART_AD_UNDERCUT: f"💡 Введите отступ Умного АД в {currency}."
            }
            self.edit_or_send(c.message.chat.id, c.message.id, message_map[action] + "\n\nОтправьте /cancel для отмены.", None)
            return
        self.save_config()
        self.tg.bot.answer_callback_query(c.id, f"✅ {msg}", show_alert=(action == CB_SMART_KEYWORDS))
        self.send_lot_config_menu(c.message.chat.id, c.message.id, group_name, lot_index, page)
    
    def handle_price_reset(self, lots_to_reset: List[Dict]):
        logger.info(f"Запуск сброса цен для {len(lots_to_reset)} лотов.")
        my_lots_list = self.account.get_user(self.account.id).get_lots()
        for lot_config in lots_to_reset:
            try:
                lot_id = lot_config["lot_id"]
                my_lot_shortcut = next((l for l in my_lots_list if l.id == lot_id), None)
                if not my_lot_shortcut: continue

                my_lot_fields_obj = self.account.get_lot_fields(lot_id)
                if not my_lot_fields_obj: continue

                my_lot_fields = my_lot_fields_obj.fields
                my_seller_price = float(my_lot_fields.get("price", "inf"))
                my_buyer_price = float(my_lot_shortcut.price)
                price_ratio = my_seller_price / my_buyer_price if my_buyer_price > 0 else 0.896
                
                reset_price = lot_config.get("anti_dumping_threshold")
                if reset_price is not None and abs(my_seller_price - reset_price) > 0.01:
                    self.update_lot_price(lot_id, my_lot_fields, reset_price, reset_price / price_ratio, "Возврат к базовой цене (отключение)")
                    time.sleep(2) # Небольшая задержка между запросами
            except Exception as e:
                logger.error(f"Ошибка при сбросе цены для лота {lot_config.get('lot_id')}: {e}")
        logger.info("Сброс цен завершен.")

    def h_set_interval(self, c: CallbackQuery):
        seconds = int(c.data.split(":")[1])
        self.config["monitoring_interval_seconds"] = seconds; self.save_config()
        self.tg.bot.answer_callback_query(c.id, f"Интервал: {seconds // 60} мин."); self.h_settings_menu(c)

    def h_toggle_notifications(self, c: CallbackQuery):
        self.config["notifications_enabled"] = not self.config.get("notifications_enabled", True); self.save_config()
        self.tg.bot.answer_callback_query(c.id, f"Уведомления {'ВКЛ' if self.config['notifications_enabled'] else 'ВЫКЛ'}"); self.h_settings_menu(c)

    # Новый обработчик для смены валюты
    def h_set_currency(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        self.active_stages[c.message.chat.id] = {"step": CB_SET_CURRENCY, "message_id": c.message.id}
        current_symbol = self.config.get("currency_symbol", "$")
        text = f"✏️ Введите новый символ валюты (например, $, €, ₽).\n\nТекущий символ: {current_symbol}\n\nОтправьте /cancel для отмены."
        self.edit_or_send(c.message.chat.id, c.message.id, text, None)

    def h_manage_blacklist(self, c: CallbackQuery):
        self.active_stages[c.message.chat.id] = {"step": CB_MANAGE_BLACKLIST, "message_id": c.message.id}
        bl_text = "\n".join(self.config.get("blacklist", [])) or "Пусто"
        text = f"🚫 <b>Черный список</b>\nОтправьте никнеймы, каждый с новой строки. Чтобы очистить, отправьте `-`.\n\n<b>Текущий список:</b>\n<code>{esc(bl_text)}</code>\n\nОтправьте /cancel для отмены."
        self.edit_or_send(c.message.chat.id, c.message.id, text, None)

    def h_add_to_blacklist(self, c: CallbackQuery):
        nickname = c.data.split(":", 1)[1]
        blacklist = self.config.get("blacklist", [])
        if nickname.lower() not in [n.lower() for n in blacklist]:
            blacklist.append(nickname)
            self.config["blacklist"] = blacklist
            self.save_config()
            self.tg.bot.answer_callback_query(c.id, f"✅ {nickname} добавлен в черный список.")
            self.edit_or_send(c.message.chat.id, c.message.id, f"Пользователь <b>{esc(nickname)}</b> добавлен в черный список.", None)
        else:
            self.tg.bot.answer_callback_query(c.id, "Уже в черном списке.")
            self.edit_or_send(c.message.chat.id, c.message.id, f"Пользователь <b>{esc(nickname)}</b> уже был в черном списке.", None)

    def h_ignore_blacklist(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id, "Ок, игнорирую.")
        self.edit_or_send(c.message.chat.id, c.message.id, c.message.text + "\n\n<i>Вы решили проигнорировать это предложение.</i>", None)

    def h_manage_presets(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        self.edit_or_send(c.message.chat.id, c.message.id, "🎛️ Управление пресетами", self.m_presets_menu())

    def h_preset_actions(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        parts = c.data.split(":")
        action = parts[0]
        if action == CB_CREATE_PRESET:
            self.active_stages[c.message.chat.id] = {"step": CB_CREATE_PRESET, "message_id": c.message.id}
            self.edit_or_send(c.message.chat.id, c.message.id, "✏️ Введите имя нового пресета.", None)
        elif action == CB_DELETE_PRESET:
            preset_name = parts[1]
            if preset_name in self.config["presets"]:
                del self.config["presets"][preset_name]; self.save_config()
                self.tg.bot.answer_callback_query(c.id, f"Пресет '{preset_name}' удален.")
            self.h_manage_presets(c)

    def h_edit_preset(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        preset_name = c.data.split(":")[1]
        self.edit_or_send(c.message.chat.id, c.message.id, f"🎛️ Настройка пресета: <b>{esc(preset_name)}</b>", self.m_edit_preset_menu(preset_name))

    def h_set_preset_value(self, c: CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        action, preset_name, field = c.data.split(":")
        if action == CB_TOGGLE_PRESET_SMART_AD:
            preset = self.config["presets"][preset_name]
            preset["smart_ad_enabled"] = not preset.get("smart_ad_enabled", False)
            self.save_config()
            self.h_edit_preset(type('obj', (object,), {'data': f":{preset_name}", 'message': c.message}))
        else:
            self.active_stages[c.message.chat.id] = {"step": CB_SET_PRESET_VALUE, "preset_name": preset_name, "field": field, "message_id": c.message.id}
            currency = self.config.get("currency_symbol", "$")
            message_map = {
                "undercut_by": f"🔪 Введите новый шаг демпинга в {currency}.", 
                "smart_ad_undercut": f"💡 Введите новый отступ Умного АД в {currency}."
            }
            self.edit_or_send(c.message.chat.id, c.message.id, message_map[field] + "\n\nОтправьте /cancel для отмены.", None)

    def h_apply_preset_to_group(self, c:CallbackQuery):
        self.tg.bot.answer_callback_query(c.id)
        parts = c.data.split(":")
        action, group_name = parts[0], parts[1]
        if action == CB_APPLY_PRESET_TO_GROUP:
            self.edit_or_send(c.message.chat.id, c.message.id, f"Выберите пресет для группы <b>{esc(group_name)}</b>", self.m_select_preset_menu(group_name))
        else:
            preset_name = parts[2]
            if not (preset := self.config["presets"].get(preset_name)):
                self.tg.bot.answer_callback_query(c.id, "❌ Пресет не найден.", show_alert=True); return
            for lot in self.config["groups"][group_name]["lots"]: lot.update(preset)
            self.save_config()
            self.tg.bot.answer_callback_query(c.id, f"✅ Пресет '{preset_name}' применен.", show_alert=True)
            self.h_view_group(type('obj', (object,), {'data': f":{group_name}:0", 'message': c.message}))

    def h_text_input_handler(self, m):
        chat_id = m.chat.id
        stage = self.active_stages.pop(chat_id, None)
        if not stage: return
        original_message_id = stage.get("message_id")
        try: self.tg.bot.delete_message(chat_id, m.message_id)
        except ApiTelegramException: pass
        if m.text.lower() == "/cancel":
            self.tg.bot.send_message(chat_id, "Действие отменено.")
        else:
            try:
                step = stage["step"]
                if step == CB_CREATE_GROUP:
                    group_name = m.text.strip()
                    if group_name and group_name not in self.config["groups"]:
                        self.config["groups"][group_name] = {"enabled": True, "lots": []}; self.save_config()
                        self.tg.bot.send_message(chat_id, f"✅ Группа '{esc(group_name)}' создана.")
                elif step == CB_MANAGE_BLACKLIST:
                    self.config["blacklist"] = [] if m.text.strip() == "-" else [n.strip() for n in m.text.split("\n") if n.strip()]
                    self.save_config(); self.tg.bot.send_message(chat_id, "✅ Черный список обновлен.")
                elif step == CB_CREATE_PRESET:
                    preset_name = m.text.strip()
                    if preset_name and preset_name not in self.config["presets"]:
                        self.config["presets"][preset_name] = {"undercut_by": 1.0, "smart_ad_enabled": True, "smart_ad_undercut": 1.0}; self.save_config()
                        self.tg.bot.send_message(chat_id, f"✅ Пресет '{esc(preset_name)}' создан.")
                elif step == CB_SET_PRESET_VALUE:
                    value = float(m.text.replace(",", "."))
                    self.config["presets"][stage["preset_name"]][stage["field"]] = value; self.save_config()
                    self.tg.bot.send_message(chat_id, "✅ Значение сохранено.")
                elif step == CB_SET_CURRENCY: # Обработка ввода валюты
                    new_symbol = m.text.strip()
                    if 0 < len(new_symbol) < 5:
                        self.config["currency_symbol"] = new_symbol; self.save_config()
                        self.tg.bot.send_message(chat_id, f"✅ Символ валюты обновлен: {new_symbol}")
                    else:
                        self.tg.bot.send_message(chat_id, "❌ Некорректный символ.")
                else:
                    lot_config = self.config["groups"][stage["group_name"]]["lots"][stage["lot_index"]]
                    if step == CB_SET_KEYWORDS:
                        lot_config["keywords"] = [kw.strip().lower() for kw in m.text.split(",") if kw.strip()]
                    else:
                        value = float(m.text.replace(",", ".")); key_map = {CB_SET_MIN_PRICE: "minimum_price", CB_SET_UNDERCUT: "undercut_by", CB_SET_AD_THRESHOLD: "anti_dumping_threshold", CB_SET_SMART_AD_UNDERCUT: "smart_ad_undercut"}
                        lot_config[key_map[step]] = value
                    self.save_config(); self.tg.bot.send_message(chat_id, "✅ Значение сохранено.")
            except Exception as e: self.tg.bot.send_message(chat_id, f"❌ Ошибка: {e}")
        
        if original_message_id:
            if stage.get("step") in [CB_SET_KEYWORDS, CB_SET_MIN_PRICE, CB_SET_UNDERCUT, CB_SET_AD_THRESHOLD, CB_SET_SMART_AD_UNDERCUT]:
                self.send_lot_config_menu(chat_id, original_message_id, stage["group_name"], stage["lot_index"], stage["page"])
            elif stage.get("step") in [CB_MANAGE_BLACKLIST, CB_CREATE_PRESET, CB_SET_CURRENCY]:
                self.edit_or_send(chat_id, original_message_id, "⚙️ Общие настройки", self.m_settings_menu())
            elif stage.get("step") == CB_SET_PRESET_VALUE:
                self.edit_or_send(chat_id, original_message_id, f"🎛️ Настройка пресета: <b>{esc(stage['preset_name'])}</b>", self.m_edit_preset_menu(stage['preset_name']))
            else:
                self.edit_or_send(chat_id, original_message_id, f"⚙️ {NAME} v{VERSION}", self.m_main_menu())

    def m_main_menu(self) -> Markup:
        markup = Markup(row_width=2)
        global_enabled = self.config.get("global_enabled", True)
        markup.add(Btn(f"{'🟢' if global_enabled else '🔴'} Весь мониторинг: {'Вкл' if global_enabled else 'Выкл'}", callback_data=CB_TOGGLE_GLOBAL))
        for name, data in self.config.get("groups", {}).items():
            status_icon = "🟢" if data.get("enabled", True) and global_enabled else "🔴"
            markup.add(Btn(f"{status_icon} {name}", callback_data=f"{CB_VIEW_GROUP}:{name}:0"), Btn(f"{'🔔' if data.get('enabled', True) else '🔕'}", callback_data=f"{CB_TOGGLE_GROUP}:{name}"))
        markup.add(Btn("➕ Создать группу", callback_data=CB_CREATE_GROUP), Btn("⚙️ Настройки", callback_data=CB_SETTINGS_MENU))
        markup.add(Btn("⬅️ В плагины", callback_data=f"{TG_CONST.PLUGINS_LIST}:0"))
        return markup
    
    def m_settings_menu(self) -> Markup:
        markup = Markup(row_width=1)
        notif_enabled = self.config.get("notifications_enabled", True)
        currency = self.config.get("currency_symbol", "$")
        markup.add(Btn(f"💲 Валюта: {currency}", callback_data=CB_SET_CURRENCY))
        markup.add(Btn(f"{'🔔' if notif_enabled else '🔕'} Уведомления", callback_data=CB_TOGGLE_NOTIFICATIONS))
        markup.add(Btn("🚫 Черный список", callback_data=CB_MANAGE_BLACKLIST))
        markup.add(Btn("🎛️ Пресеты настроек", callback_data=CB_MANAGE_PRESETS))
        intervals = {"1м": 60, "3м": 180, "5м": 300, "10м": 600}
        markup.row(*[Btn(text, callback_data=f"{CB_SET_INTERVAL}:{sec}") for text, sec in intervals.items()])
        markup.add(Btn("⬅️ Назад", callback_data=CB_MAIN_MENU))
        return markup

    def m_group_view_menu(self, group_name: str, page: int) -> Markup:
        markup = Markup(row_width=1)
        group = self.config["groups"][group_name]
        group_lots = group.get("lots", [])
        global_enabled = self.config.get("global_enabled", True)
        group_enabled = group.get("enabled", True)
        page_size = 8
        total_pages = (len(group_lots) + page_size - 1) // page_size if group_lots else 1
        page = max(0, min(page, total_pages - 1))
        lots_on_page = group_lots[page * page_size : (page + 1) * page_size]
        for i, lot in enumerate(lots_on_page):
            original_index = page * page_size + i
            lot_enabled = lot.get("enabled", True)
            status_icon = "🟢" if lot_enabled and group_enabled and global_enabled else "🔴"
            markup.add(Btn(f"{status_icon} {lot['description'][:40]}", callback_data=f"{CB_CONFIG_LOT}:{group_name}:{original_index}:{page}"))
        nav = []
        if page > 0: nav.append(Btn("⬅️", callback_data=f"{CB_VIEW_GROUP}:{group_name}:{page-1}"))
        if total_pages > 1: nav.append(Btn(f"{page+1}/{total_pages}", callback_data=CB_DUMMY))
        if page < total_pages - 1: nav.append(Btn("➡️", callback_data=f"{CB_VIEW_GROUP}:{group_name}:{page+1}"))
        if nav: markup.row(*nav)
        markup.add(Btn("➕ Добавить лоты", callback_data=f"{CB_MASS_ADD_LOTS_MENU}:{group_name}:0"))
        markup.add(Btn("✨ Применить пресет", callback_data=f"{CB_APPLY_PRESET_TO_GROUP}:{group_name}"))
        markup.add(Btn("🗑️ Удалить группу", callback_data=f"{CB_DELETE_GROUP_CONFIRM}:confirm:{group_name}"))
        markup.add(Btn("⬅️ Назад", callback_data=CB_MAIN_MENU))
        return markup

    def _display_mass_add_menu(self, chat_id: int, message_id: int, group_name: str, page: int):
        stage = self.active_stages.get(chat_id)
        if not stage: return
        selected_ids = stage.get("selected_ids", [])
        all_monitored_ids = {lot["lot_id"] for g in self.config["groups"].values() for lot in g["lots"]}
        available_lots = sorted([lot for lot in self.account.get_user(self.account.id).get_lots() if lot.id not in all_monitored_ids], key=lambda l: l.title)
        if not available_lots:
            self.tg.bot.answer_callback_query(chat_id, "ℹ️ Все ваши лоты уже добавлены.", show_alert=True)
            self.edit_or_send(chat_id, message_id, f"🗂️ Группа: <b>{esc(group_name)}</b>", self.m_group_view_menu(group_name, 0))
            return
        page_size, total_pages = 8, (len(available_lots) + 7) // 8
        page = max(0, min(page, total_pages - 1))
        lots_on_page = available_lots[page * page_size : (page + 1) * page_size]
        markup = Markup(row_width=1)
        for lot in lots_on_page:
            is_selected = lot.id in selected_ids
            markup.add(Btn(f"{'✅' if is_selected else '➕'} {lot.title[:50]}", callback_data=f"{CB_TOGGLE_LOT_SELECTION}:{group_name}:{page}:{lot.id}"))
        nav = []
        if page > 0: nav.append(Btn("⬅️", callback_data=f"{CB_MASS_ADD_LOTS_MENU}:{group_name}:{page-1}"))
        if total_pages > 1: nav.append(Btn(f"{page+1}/{total_pages}", callback_data=CB_DUMMY))
        if page < total_pages - 1: nav.append(Btn("➡️", callback_data=f"{CB_MASS_ADD_LOTS_MENU}:{group_name}:{page+1}"))
        if nav: markup.row(*nav)
        markup.add(Btn(f"✅ Готово ({len(selected_ids)} выбрано)", callback_data=f"{CB_FINISH_LOT_SELECTION}:{group_name}"))
        markup.add(Btn("⬅️ Отмена", callback_data=f"{CB_VIEW_GROUP}:{group_name}:0"))
        self.edit_or_send(chat_id, message_id, "Выберите лоты для добавления:", markup)

    def send_lot_config_menu(self, chat_id: int, message_id: int, group_name: str, lot_index: int, page: int):
        try:
            lot_config = self.config["groups"][group_name]["lots"][lot_index]
            group_config = self.config["groups"][group_name]
            global_enabled, group_enabled, lot_enabled = self.config.get("global_enabled", True), group_config.get("enabled", True), lot_config.get("enabled", True)
            effective_status = global_enabled and group_enabled and lot_enabled
            status_icon, status_text = ("🟢", "Вкл") if effective_status else ("🔴", "Выкл")
            if not effective_status:
                reasons = [r for r, s in [("индивидуально", lot_enabled), ("группа", group_enabled), ("глобально", global_enabled)] if not s]
                status_text += f" ({', '.join(reasons)})"
            smart_ad_status = "Вкл" if lot_config.get('smart_ad_enabled') else "Выкл"
            keywords = ", ".join(lot_config.get('keywords', [])) or "Не заданы"
            currency = self.config.get("currency_symbol", "$")
            text = (f"<b>Настройка лота:</b> {esc(lot_config.get('description'))}\n\n"
                    f"<b>{status_icon} Статус мониторинга:</b> {status_text}\n"
                    f"<b>{'💡' if lot_config.get('smart_ad_enabled') else '❌'} Умный АД:</b> {smart_ad_status}\n\n"
                    f"<b>Ключевые слова:</b> <code>{esc(keywords)}</code>\n"
                    f"<b>Мин. цена:</b> <code>{lot_config.get('minimum_price', 0):.2f} {esc(currency)}</code>\n"
                    f"<b>Шаг демпинга:</b> <code>{lot_config.get('undercut_by', 0):.2f} {esc(currency)}</code>\n"
                    f"<b>Отступ Умного АД:</b> <code>{lot_config.get('smart_ad_undercut', 0):.2f} {esc(currency)}</code>\n"
                    f"<b>Цена возврата:</b> <code>{lot_config.get('anti_dumping_threshold', 0):.2f} {esc(currency)}</code>")
            self.edit_or_send(chat_id, message_id, text, self.m_lot_config_menu(group_name, lot_index, page))
        except IndexError:
            self.tg.bot.answer_callback_query(chat_id, "❌ Ошибка: Лот не найден.", show_alert=True)
            self.edit_or_send(chat_id, message_id, f"🗂️ Группа: <b>{esc(group_name)}</b>", self.m_group_view_menu(group_name, 0))
        except Exception as e:
            logger.error(f"Ошибка меню конфигурации: {e}", exc_info=True)

    def m_lot_config_menu(self, group_name: str, lot_index: int, page: int) -> Markup:
        lot_cfg = self.config['groups'][group_name]['lots'][lot_index]
        markup = Markup(row_width=2)
        markup.add(
            Btn(f"{'🔴' if lot_cfg.get('enabled') else '🟢'} Мониторинг и Умный АД", callback_data=f"{CB_TOGGLE_ENABLED}:{group_name}:{lot_index}:{page}"),
            Btn("✏️ Ключи", callback_data=f"{CB_SET_KEYWORDS}:{group_name}:{lot_index}:{page}"),
            Btn("🤖 Умные ключи", callback_data=f"{CB_SMART_KEYWORDS}:{group_name}:{lot_index}:{page}"),
            Btn("💰 Мин. цена", callback_data=f"{CB_SET_MIN_PRICE}:{group_name}:{lot_index}:{page}"),
            Btn("🔪 Шаг", callback_data=f"{CB_SET_UNDERCUT}:{group_name}:{lot_index}:{page}"),
            Btn("📈 Возврат", callback_data=f"{CB_SET_AD_THRESHOLD}:{group_name}:{lot_index}:{page}"),
            Btn("💡 Отступ АД", callback_data=f"{CB_SET_SMART_AD_UNDERCUT}:{group_name}:{lot_index}:{page}")
        )
        markup.add(Btn("🗑️ Удалить лот", callback_data=f"{CB_DELETE_LOT}:{group_name}:{lot_index}:{page}"),
                   Btn("⬅️ Назад", callback_data=f"{CB_VIEW_GROUP}:{group_name}:{page}"))
        return markup
    
    def m_presets_menu(self) -> Markup:
        markup = Markup(row_width=2)
        presets = self.config.get("presets", {})
        for name in presets.keys():
            markup.add(Btn(f"⚙️ {name}", callback_data=f"{CB_EDIT_PRESET}:{name}"),
                       Btn(f"🗑️", callback_data=f"{CB_DELETE_PRESET}:{name}"))
        markup.add(Btn("➕ Создать пресет", callback_data=CB_CREATE_PRESET))
        markup.add(Btn("⬅️ Назад", callback_data=CB_SETTINGS_MENU))
        return markup
    
    def m_edit_preset_menu(self, preset_name: str) -> Markup:
        markup = Markup(row_width=2)
        preset = self.config["presets"][preset_name]
        smart_ad_text = "Вкл" if preset.get('smart_ad_enabled') else "Выкл"
        currency = self.config.get("currency_symbol", "$")
        markup.add(
            Btn(f"Шаг: {preset.get('undercut_by', 1.0)} {currency}", callback_data=f"{CB_SET_PRESET_VALUE}:{preset_name}:undercut_by"),
            Btn(f"Отступ АД: {preset.get('smart_ad_undercut', 1.0)} {currency}", callback_data=f"{CB_SET_PRESET_VALUE}:{preset_name}:smart_ad_undercut")
        )
        markup.add(Btn(f"Умный АД: {smart_ad_text}", callback_data=f"{CB_TOGGLE_PRESET_SMART_AD}:{preset_name}:toggle"))
        markup.add(Btn("⬅️ Назад к пресетам", callback_data=CB_MANAGE_PRESETS))
        return markup

    def m_select_preset_menu(self, group_name: str) -> Markup:
        markup = Markup(row_width=1)
        presets = self.config.get("presets", {})
        if not presets:
            markup.add(Btn("Пресеты не найдены.", callback_data=CB_DUMMY))
        for name in presets.keys():
            markup.add(Btn(name, callback_data=f"{CB_SELECT_PRESET_TO_APPLY}:{group_name}:{name}"))
        markup.add(Btn("⬅️ Назад", callback_data=f"{CB_VIEW_GROUP}:{group_name}:0"))
        return markup

def init(crd: Cardinal):
    plugin = AutoDumpingPlugin(crd)
    plugin.load()

BIND_TO_PRE_INIT = [init]
BIND_TO_DELETE = None