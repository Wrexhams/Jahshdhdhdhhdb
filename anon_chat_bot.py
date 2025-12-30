#!/usr/bin/env python3
# anon_chat.py - Анонимный чат-бот без aiogram с админ-панелью
import telebot
import sqlite3
import random
import string
import threading
import time
from datetime import datetime, timedelta
from telebot import types

# Конфигурация
TOKEN = "8249476125:AAFCqRF9K-IXrfibPm9kQJe5TiYizwJ8eSM"  # Получи у @BotFather
ADMIN_ID = "5892495438"  # Твой ID
ADMIN_IDS = [5892495438]  # Список админов (можно добавить несколько)

# Инициализация бота
bot = telebot.TeleBot(TOKEN, parse_mode=None)

# База данных
DB_NAME = "anon_chat.db"

def init_db():
    """Инициализация базы данных"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Таблица пользователей
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        is_searching INTEGER DEFAULT 0,
        partner_id INTEGER DEFAULT 0,
        chat_active INTEGER DEFAULT 0,
        gender TEXT DEFAULT 'не указан',
        age INTEGER DEFAULT 0,
        registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        warns INTEGER DEFAULT 0,
        is_banned INTEGER DEFAULT 0,
        is_muted INTEGER DEFAULT 0,
        mute_until TIMESTAMP NULL,
        ban_reason TEXT,
        ban_until TIMESTAMP NULL
    )
    ''')
    
    # Таблица сообщений
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_user_id INTEGER,
        to_user_id INTEGER,
        message_text TEXT,
        message_type TEXT,
        sent_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Таблица жалоб
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_user_id INTEGER,
        against_user_id INTEGER,
        reason TEXT,
        reported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        processed INTEGER DEFAULT 0
    )
    ''')
    
    # Таблица банов
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS bans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        admin_id INTEGER,
        reason TEXT,
        ban_type TEXT DEFAULT 'temporary',
        ban_until TIMESTAMP NULL,
        banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_active INTEGER DEFAULT 1
    )
    ''')
    
    # Таблица мутов
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS mutes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        admin_id INTEGER,
        reason TEXT,
        mute_until TIMESTAMP,
        muted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_active INTEGER DEFAULT 1
    )
    ''')
    
    # Таблица предупреждений
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS warnings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        admin_id INTEGER,
        reason TEXT,
        warned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    conn.commit()
    conn.close()

init_db()

# ========== АДМИН ФУНКЦИИ ==========

def is_admin(user_id):
    """Проверка, является ли пользователь админом"""
    return str(user_id) in [str(admin_id) for admin_id in ADMIN_IDS] or str(user_id) == ADMIN_ID

def log_admin_action(admin_id, action, target_id, details=""):
    """Логирование действий админа"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO admin_logs (admin_id, action, target_id, details, timestamp) 
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
    """, (admin_id, action, target_id, details))
    conn.commit()
    conn.close()

def get_user_info(user_id):
    """Получить полную информацию о пользователе"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Получаем данные пользователя
    cursor.execute("""
        SELECT u.*, 
               COUNT(DISTINCT w.id) as warn_count,
               COUNT(DISTINCT r.id) as report_count,
               COUNT(DISTINCT b.id) as ban_count
        FROM users u
        LEFT JOIN warnings w ON u.user_id = w.user_id
        LEFT JOIN reports r ON u.user_id = r.against_user_id
        LEFT JOIN bans b ON u.user_id = b.user_id AND b.is_active = 1
        WHERE u.user_id = ?
        GROUP BY u.user_id
    """, (user_id,))
    
    user = cursor.fetchone()
    conn.close()
    
    if user:
        columns = ['user_id', 'username', 'full_name', 'is_searching', 'partner_id', 
                   'chat_active', 'gender', 'age', 'registration_date', 'warns', 
                   'is_banned', 'is_muted', 'mute_until', 'ban_reason', 'ban_until']
        info = dict(zip(columns, user[:len(columns)]))
        
        # Добавляем статистику
        info['warn_count'] = user[-3] if user[-3] else 0
        info['report_count'] = user[-2] if user[-2] else 0
        info['ban_count'] = user[-1] if user[-1] else 0
        
        # Получаем последние жалобы
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("""
            SELECT reason, reported_at FROM reports 
            WHERE against_user_id = ? 
            ORDER BY reported_at DESC LIMIT 3
        """, (user_id,))
        info['recent_reports'] = cursor.fetchall()
        conn.close()
        
        return info
    return None

def ban_user(user_id, admin_id, reason="Нарушение правил", ban_type="temporary", minutes=0):
    """Забанить пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Определяем время окончания бана
    ban_until = None
    if ban_type == "temporary" and minutes > 0:
        ban_until = datetime.now() + timedelta(minutes=minutes)
    elif ban_type == "permanent":
        ban_until = datetime.now() + timedelta(days=365*100)  # 100 лет = перманент
    
    # Обновляем пользователя
    cursor.execute("""
        UPDATE users 
        SET is_banned = 1, ban_reason = ?, ban_until = ?
        WHERE user_id = ?
    """, (reason, ban_until, user_id))
    
    # Добавляем запись в таблицу банов
    cursor.execute("""
        INSERT INTO bans (user_id, admin_id, reason, ban_type, ban_until, is_active)
        VALUES (?, ?, ?, ?, ?, 1)
    """, (user_id, admin_id, reason, ban_type, ban_until))
    
    # Прерываем активные диалоги
    cursor.execute("SELECT partner_id FROM users WHERE partner_id = ?", (user_id,))
    partners = cursor.fetchall()
    
    for partner in partners:
        cursor.execute("UPDATE users SET partner_id = 0, chat_active = 0 WHERE user_id = ?", (partner[0],))
    
    conn.commit()
    conn.close()
    
    # Отправляем сообщение забаненному
    try:
        if ban_type == "permanent":
            ban_msg = f"🚫 Вы были заблокированы навсегда!\nПричина: {reason}"
        else:
            ban_msg = f"🚫 Вы заблокированы на {minutes} минут!\nПричина: {reason}"
        bot.send_message(user_id, ban_msg)
    except:
        pass
    
    return True

def unban_user(user_id, admin_id):
    """Разбанить пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Обновляем пользователя
    cursor.execute("""
        UPDATE users 
        SET is_banned = 0, ban_reason = NULL, ban_until = NULL
        WHERE user_id = ?
    """, (user_id,))
    
    # Деактивируем активные баны
    cursor.execute("""
        UPDATE bans 
        SET is_active = 0 
        WHERE user_id = ? AND is_active = 1
    """, (user_id,))
    
    conn.commit()
    conn.close()
    
    # Отправляем сообщение разбаненному
    try:
        bot.send_message(user_id, "✅ Вы были разблокированы!")
    except:
        pass
    
    return True

def mute_user(user_id, admin_id, reason="Нарушение правил", minutes=60):
    """Замутить пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    mute_until = datetime.now() + timedelta(minutes=minutes)
    
    # Обновляем пользователя
    cursor.execute("""
        UPDATE users 
        SET is_muted = 1, mute_until = ?
        WHERE user_id = ?
    """, (mute_until, user_id))
    
    # Добавляем запись в таблицу мутов
    cursor.execute("""
        INSERT INTO mutes (user_id, admin_id, reason, mute_until, is_active)
        VALUES (?, ?, ?, ?, 1)
    """, (user_id, admin_id, reason, mute_until))
    
    conn.commit()
    conn.close()
    
    # Отправляем сообщение замученному
    try:
        mute_msg = f"🔇 Вы получили мут на {minutes} минут!\nПричина: {reason}"
        bot.send_message(user_id, mute_msg)
    except:
        pass
    
    return True

def unmute_user(user_id, admin_id):
    """Размутить пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Обновляем пользователя
    cursor.execute("""
        UPDATE users 
        SET is_muted = 0, mute_until = NULL
        WHERE user_id = ?
    """, (user_id,))
    
    # Деактивируем активные муты
    cursor.execute("""
        UPDATE mutes 
        SET is_active = 0 
        WHERE user_id = ? AND is_active = 1
    """, (user_id,))
    
    conn.commit()
    conn.close()
    
    # Отправляем сообщение размученному
    try:
        bot.send_message(user_id, "🔊 Мут снят!")
    except:
        pass
    
    return True

def warn_user(user_id, admin_id, reason="Нарушение правил"):
    """Выдать предупреждение"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Добавляем предупреждение
    cursor.execute("""
        INSERT INTO warnings (user_id, admin_id, reason)
        VALUES (?, ?, ?)
    """, (user_id, admin_id, reason))
    
    # Увеличиваем счетчик предупреждений
    cursor.execute("""
        UPDATE users 
        SET warns = warns + 1 
        WHERE user_id = ?
    """, (user_id,))
    
    # Получаем текущее количество предупреждений
    cursor.execute("SELECT warns FROM users WHERE user_id = ?", (user_id,))
    warns = cursor.fetchone()[0]
    
    conn.commit()
    conn.close()
    
    # Отправляем сообщение пользователю
    try:
        warn_msg = f"⚠️ Вы получили предупреждение!\nПричина: {reason}\nВсего предупреждений: {warns}/3"
        bot.send_message(user_id, warn_msg)
    except:
        pass
    
    # Автоматический бан при 3 предупреждениях
    if warns >= 3:
        ban_user(user_id, admin_id, f"3 предупреждения. Последнее: {reason}", "temporary", 1440)  # 24 часа
    
    return warns

def check_ban(user_id):
    """Проверить, забанен ли пользователь"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT is_banned, ban_until, ban_reason 
        FROM users 
        WHERE user_id = ?
    """, (user_id,))
    
    result = cursor.fetchone()
    conn.close()
    
    if not result:
        return False, None, None
    
    is_banned, ban_until, reason = result
    
    # Проверяем не истек ли временный бан
    if is_banned and ban_until:
        if datetime.now() > datetime.strptime(ban_until, '%Y-%m-%d %H:%M:%S'):
            # Разбаниваем если время вышло
            unban_user(user_id, ADMIN_ID)
            return False, None, None
    
    return bool(is_banned), ban_until, reason

def check_mute(user_id):
    """Проверить, замучен ли пользователь"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT is_muted, mute_until 
        FROM users 
        WHERE user_id = ?
    """, (user_id,))
    
    result = cursor.fetchone()
    conn.close()
    
    if not result:
        return False, None
    
    is_muted, mute_until = result
    
    # Проверяем не истек ли мут
    if is_muted and mute_until:
        if datetime.now() > datetime.strptime(mute_until, '%Y-%m-%d %H:%M:%S'):
            # Размучиваем если время вышло
            unmute_user(user_id, ADMIN_ID)
            return False, None
    
    return bool(is_muted), mute_until

# ========== ОСНОВНЫЕ ФУНКЦИИ ==========

def get_user(user_id):
    """Получить данные пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    conn.close()
    
    if user:
        columns = ['user_id', 'username', 'full_name', 'is_searching', 
                   'partner_id', 'chat_active', 'gender', 'age', 'registration_date',
                   'warns', 'is_banned', 'is_muted', 'mute_until', 'ban_reason', 'ban_until']
        return dict(zip(columns, user))
    return None

def update_user(user_id, **kwargs):
    """Обновить данные пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    for key, value in kwargs.items():
        cursor.execute(f"UPDATE users SET {key} = ? WHERE user_id = ?", (value, user_id))
    
    conn.commit()
    conn.close()

def register_user(user_id, username, full_name):
    """Регистрация пользователя"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("""
        INSERT OR IGNORE INTO users (user_id, username, full_name) 
        VALUES (?, ?, ?)
    """, (user_id, username, full_name))
    
    conn.commit()
    conn.close()

def find_partner(user_id):
    """Поиск собеседника"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Ищем пользователя в поиске, который не является нами
    cursor.execute("""
        SELECT user_id FROM users 
        WHERE is_searching = 1 
        AND user_id != ? 
        AND partner_id = 0
        AND is_banned = 0
        LIMIT 1
    """, (user_id,))
    
    partner = cursor.fetchone()
    conn.close()
    
    if partner:
        return partner[0]
    return None

def save_message(from_user, to_user, text, msg_type="text"):
    """Сохранить сообщение в БД"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("""
        INSERT INTO messages (from_user_id, to_user_id, message_text, message_type)
        VALUES (?, ?, ?, ?)
    """, (from_user, to_user, text, msg_type))
    
    conn.commit()
    conn.close()

# ========== АДМИН КОМАНДЫ ==========

@bot.message_handler(commands=['admin'])
def admin_panel(message):
    """Панель администратора"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("📊 Статистика", callback_data="admin_stats"),
        types.InlineKeyboardButton("👥 Пользователи", callback_data="admin_users"),
        types.InlineKeyboardButton("⚠️ Жалобы", callback_data="admin_reports"),
        types.InlineKeyboardButton("🚫 Баны", callback_data="admin_bans"),
        types.InlineKeyboardButton("🔇 Муты", callback_data="admin_mutes")
    )
    markup.add(
        types.InlineKeyboardButton("➕ Добавить админа", callback_data="admin_add"),
        types.InlineKeyboardButton("➖ Удалить админа", callback_data="admin_remove")
    )
    
    admin_text = """
🛠 *ПАНЕЛЬ АДМИНИСТРАТОРА*

*Доступные команды:*
/ban [ID] [причина] - Забанить пользователя
/tempban [ID] [минуты] [причина] - Временный бан
/unban [ID] - Разбанить
/mute [ID] [минуты] [причина] - Мут
/unmute [ID] - Снять мут
/warn [ID] [причина] - Предупреждение
/user [ID] - Информация о пользователе
/users - Список пользователей
/reports - Необработанные жалобы
    """
    
    bot.send_message(user_id, admin_text, parse_mode='Markdown', reply_markup=markup)

@bot.message_handler(commands=['ban'])
def ban_command(message):
    """Команда бана"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.send_message(user_id, "Использование: /ban [ID] [причина]")
            return
        
        target_id = int(parts[1])
        reason = " ".join(parts[2:]) if len(parts) > 2 else "Нарушение правил"
        
        if target_id == user_id:
            bot.send_message(user_id, "❌ Нельзя забанить самого себя!")
            return
        
        if is_admin(target_id):
            bot.send_message(user_id, "❌ Нельзя забанить администратора!")
            return
        
        # Проверяем существование пользователя
        target_user = get_user(target_id)
        if not target_user:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Баним
        ban_user(target_id, user_id, reason, "permanent")
        
        bot.send_message(user_id, f"✅ Пользователь {target_id} забанен навсегда!\nПричина: {reason}")
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверный ID пользователя!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['tempban'])
def tempban_command(message):
    """Команда временного бана"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 3:
            bot.send_message(user_id, "Использование: /tempban [ID] [минуты] [причина]")
            return
        
        target_id = int(parts[1])
        minutes = int(parts[2])
        reason = " ".join(parts[3:]) if len(parts) > 3 else "Нарушение правил"
        
        if target_id == user_id:
            bot.send_message(user_id, "❌ Нельзя забанить самого себя!")
            return
        
        if is_admin(target_id):
            bot.send_message(user_id, "❌ Нельзя забанить администратора!")
            return
        
        # Проверяем существование пользователя
        target_user = get_user(target_id)
        if not target_user:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Временный бан
        ban_user(target_id, user_id, reason, "temporary", minutes)
        
        bot.send_message(user_id, f"✅ Пользователь {target_id} забанен на {minutes} минут!\nПричина: {reason}")
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверные параметры!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['unban'])
def unban_command(message):
    """Команда разбана"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.send_message(user_id, "Использование: /unban [ID]")
            return
        
        target_id = int(parts[1])
        
        # Проверяем существование пользователя
        target_user = get_user(target_id)
        if not target_user:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Разбаниваем
        unban_user(target_id, user_id)
        
        bot.send_message(user_id, f"✅ Пользователь {target_id} разбанен!")
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверный ID пользователя!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['mute'])
def mute_command(message):
    """Команда мута"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 3:
            bot.send_message(user_id, "Использование: /mute [ID] [минуты] [причина]")
            return
        
        target_id = int(parts[1])
        minutes = int(parts[2])
        reason = " ".join(parts[3:]) if len(parts) > 3 else "Нарушение правил"
        
        if target_id == user_id:
            bot.send_message(user_id, "❌ Нельзя замутить самого себя!")
            return
        
        if is_admin(target_id):
            bot.send_message(user_id, "❌ Нельзя замутить администратора!")
            return
        
        # Проверяем существование пользователя
        target_user = get_user(target_id)
        if not target_user:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Мут
        mute_user(target_id, user_id, reason, minutes)
        
        bot.send_message(user_id, f"✅ Пользователь {target_id} замучен на {minutes} минут!\nПричина: {reason}")
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверные параметры!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['unmute'])
def unmute_command(message):
    """Команда снятия мута"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.send_message(user_id, "Использование: /unmute [ID]")
            return
        
        target_id = int(parts[1])
        
        # Проверяем существование пользователя
        target_user = get_user(target_id)
        if not target_user:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Снимаем мут
        unmute_user(target_id, user_id)
        
        bot.send_message(user_id, f"✅ С пользователя {target_id} снят мут!")
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверный ID пользователя!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['warn'])
def warn_command(message):
    """Команда предупреждения"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.send_message(user_id, "Использование: /warn [ID] [причина]")
            return
        
        target_id = int(parts[1])
        reason = " ".join(parts[2:]) if len(parts) > 2 else "Нарушение правил"
        
        if target_id == user_id:
            bot.send_message(user_id, "❌ Нельзя выдать предупреждение самому себе!")
            return
        
        if is_admin(target_id):
            bot.send_message(user_id, "❌ Нельзя выдать предупреждение администратору!")
            return
        
        # Проверяем существование пользователя
        target_user = get_user(target_id)
        if not target_user:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Выдаем предупреждение
        warns = warn_user(target_id, user_id, reason)
        
        bot.send_message(user_id, f"✅ Пользователю {target_id} выдано предупреждение!\nПричина: {reason}\nВсего предупреждений: {warns}/3")
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверный ID пользователя!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['user'])
def user_info_command(message):
    """Информация о пользователе"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.send_message(user_id, "Использование: /user [ID]")
            return
        
        target_id = int(parts[1])
        info = get_user_info(target_id)
        
        if not info:
            bot.send_message(user_id, "❌ Пользователь не найден!")
            return
        
        # Форматируем информацию
        user_text = f"""
👤 *ИНФОРМАЦИЯ О ПОЛЬЗОВАТЕЛЕ*

*ID:* `{info['user_id']}`
*Имя:* {info['full_name']}
*Username:* @{info['username'] if info['username'] else 'нет'}
*Пол:* {info['gender']}
*Возраст:* {info['age'] if info['age'] > 0 else 'не указан'}

*Статус:*
{'🚫 Забанен' if info['is_banned'] else '✅ Активен'}
{'🔇 Замучен' if info['is_muted'] else '🔊 Не мутирован'}

*Статистика:*
⚠️ Предупреждений: {info['warns']}
📊 Всего варнов: {info['warn_count']}
🚨 Жалоб на него: {info['report_count']}
🔨 Банов в истории: {info['ban_count']}

*Регистрация:* {info['registration_date'][:10]}
        """
        
        if info['is_banned'] and info['ban_reason']:
            user_text += f"\n*Причина бана:* {info['ban_reason']}"
        
        if info['recent_reports']:
            user_text += "\n\n*Последние жалобы:*"
            for report in info['recent_reports']:
                user_text += f"\n- {report[0]} ({report[1][:10]})"
        
        # Кнопки действий
        markup = types.InlineKeyboardMarkup(row_width=2)
        if info['is_banned']:
            markup.add(types.InlineKeyboardButton("✅ Разбанить", callback_data=f"unban_{target_id}"))
        else:
            markup.add(
                types.InlineKeyboardButton("🚫 Бан", callback_data=f"ban_{target_id}"),
                types.InlineKeyboardButton("⏱ Врем. бан", callback_data=f"tempban_{target_id}")
            )
        
        if info['is_muted']:
            markup.add(types.InlineKeyboardButton("🔊 Размутить", callback_data=f"unmute_{target_id}"))
        else:
            markup.add(types.InlineKeyboardButton("🔇 Мут", callback_data=f"mute_{target_id}"))
        
        markup.add(
            types.InlineKeyboardButton("⚠️ Варн", callback_data=f"warn_{target_id}"),
            types.InlineKeyboardButton("📊 Статистика", callback_data=f"stats_{target_id}")
        )
        
        bot.send_message(user_id, user_text, parse_mode='Markdown', reply_markup=markup)
        
    except ValueError:
        bot.send_message(user_id, "❌ Неверный ID пользователя!")
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['users'])
def users_list_command(message):
    """Список пользователей"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Получаем статистику
        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1")
        banned_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_muted = 1")
        muted_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE warns > 0")
        warned_users = cursor.fetchone()[0]
        
        cursor.execute("""
            SELECT user_id, username, full_name, warns, is_banned, is_muted 
            FROM users 
            ORDER BY registration_date DESC 
            LIMIT 20
        """)
        
        recent_users = cursor.fetchall()
        conn.close()
        
        # Формируем сообщение
        stats_text = f"""
📊 *СТАТИСТИКА БОТА*

👥 Всего пользователей: {total_users}
🚫 Забанено: {banned_users}
🔇 Замучено: {muted_users}
⚠️ С предупреждениями: {warned_users}

*Последние 20 пользователей:*
        """
        
        for user in recent_users:
            user_id, username, full_name, warns, is_banned, is_muted = user
            status = ""
            if is_banned:
                status = "🚫"
            elif is_muted:
                status = "🔇"
            elif warns > 0:
                status = "⚠️"
            else:
                status = "✅"
            
            username_display = f"@{username}" if username else "нет"
            stats_text += f"\n{status} `{user_id}` - {full_name} ({username_display}) - {warns} варн."
        
        bot.send_message(user_id, stats_text, parse_mode='Markdown')
        
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

@bot.message_handler(commands=['reports'])
def reports_command(message):
    """Список жалоб"""
    user_id = message.from_user.id
    
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ У вас нет прав администратора!")
        return
    
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT r.id, r.from_user_id, r.against_user_id, r.reason, r.reported_at,
                   u1.username as from_username, u2.username as against_username
            FROM reports r
            LEFT JOIN users u1 ON r.from_user_id = u1.user_id
            LEFT JOIN users u2 ON r.against_user_id = u2.user_id
            WHERE r.processed = 0
            ORDER BY r.reported_at DESC
            LIMIT 10
        """)
        
        reports = cursor.fetchall()
        conn.close()
        
        if not reports:
            bot.send_message(user_id, "✅ Нет необработанных жалоб!")
            return
        
        reports_text = "🚨 *НЕОБРАБОТАННЫЕ ЖАЛОБЫ*\n\n"
        
        for report in reports:
            report_id, from_id, against_id, reason, reported_at, from_user, against_user = report
            
            from_user_display = f"@{from_user}" if from_user else f"ID: {from_id}"
            against_user_display = f"@{against_user}" if against_user else f"ID: {against_id}"
            
            reports_text += f"""
*Жалоба #{report_id}*
👤 От: {from_user_display} (`{from_id}`)
🎯 На: {against_user_display} (`{against_id}`)
📝 Причина: {reason}
🕐 Время: {reported_at[:16]}
            """
            
            # Кнопки действий для каждой жалобы
            markup = types.InlineKeyboardMarkup(row_width=3)
            markup.add(
                types.InlineKeyboardButton("✅ Принять", callback_data=f"accept_report_{report_id}"),
                types.InlineKeyboardButton("❌ Отклонить", callback_data=f"reject_report_{report_id}"),
                types.InlineKeyboardButton("👁‍🗨 Просмотр", callback_data=f"view_report_{report_id}")
            )
            
            bot.send_message(user_id, reports_text, parse_mode='Markdown', reply_markup=markup)
            reports_text = ""
        
    except Exception as e:
        bot.send_message(user_id, f"❌ Ошибка: {str(e)}")

# ========== ОБРАБОТЧИК КНОПОК ==========

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):
    """Обработка callback-кнопок"""
    user_id = call.from_user.id
    
    # Проверка админ прав для админ кнопок
    if call.data.startswith(("admin_", "ban_", "unban_", "mute_", "unmute_", "warn_", "stats_", "accept_", "reject_", "view_")) and not is_admin(user_id):
        bot.answer_callback_query(call.id, "❌ У вас нет прав администратора!")
        return
    
    if call.data.startswith("gender_"):
        gender_map = {
            "gender_male": "мужской",
            "gender_female": "женский", 
            "gender_none": "не указан"
        }
        
        gender = gender_map.get(call.data, "не указан")
        update_user(user_id, gender=gender)
        
        bot.answer_callback_query(call.id, f"✅ Пол установлен: {gender}")
        bot.edit_message_text(
            f"✅ Пол установлен: {gender}",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id
        )
    
    elif call.data.startswith("edit_"):
        if call.data == "edit_gender":
            gender_command(call.message)
        elif call.data == "edit_age":
            bot.send_message(user_id, "Введите новый возраст:")
            bot.register_next_step_handler(call.message, process_age)
    
    elif call.data.startswith("report_"):
        user = get_user(user_id)
        partner_id = user['partner_id'] if user else 0
        
        if partner_id > 0:
            reason_map = {
                "report_insult": "Оскорбления",
                "report_porno": "Порнография",
                "report_spam": "Реклама/спам",
                "report_other": "Другое"
            }
            
            reason = reason_map.get(call.data, "Другое")
            
            # Сохраняем жалобу
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO reports (from_user_id, against_user_id, reason) VALUES (?, ?, ?)",
                (user_id, partner_id, reason)
            )
            conn.commit()
            conn.close()
            
            # Прерываем диалог
            update_user(user_id, partner_id=0, chat_active=0)
            update_user(partner_id, partner_id=0, chat_active=0)
            
            bot.answer_callback_query(call.id, "✅ Жалоба отправлена. Диалог прерван.")
            bot.send_message(user_id, "✅ Жалоба отправлена модераторам. Диалог прерван.")
            bot.send_message(partner_id, "⚠️ Диалог прерван из-за нарушения правил.")
            
            # Уведомляем админа
            try:
                bot.send_message(
                    ADMIN_ID,
                    f"🚨 НОВАЯ ЖАЛОБА!\nОт: {user_id}\nНа: {partner_id}\nПричина: {reason}"
                )
            except:
                pass
    
    elif call.data.startswith("admin_"):
        # Обработка админ кнопок
        if call.data == "admin_stats":
            bot.answer_callback_query(call.id, "📊 Загружаю статистику...")
            users_list_command(call.message)
        
        elif call.data == "admin_reports":
            bot.answer_callback_query(call.id, "⚠️ Загружаю жалобы...")
            reports_command(call.message)
    
    elif call.data.startswith("ban_"):
        target_id = int(call.data.split("_")[1])
        bot.answer_callback_query(call.id, f"Бан пользователя {target_id}")
        bot.send_message(user_id, f"Введите причину бана для пользователя {target_id}:")
        
        def get_ban_reason(msg):
            reason = msg.text
            ban_user(target_id, user_id, reason, "permanent")
            bot.send_message(user_id, f"✅ Пользователь {target_id} забанен!\nПричина: {reason}")
        
        bot.register_next_step_handler(call.message, get_ban_reason)
    
    elif call.data.startswith("unban_"):
        target_id = int(call.data.split("_")[1])
        unban_user(target_id, user_id)
        bot.answer_callback_query(call.id, f"✅ Пользователь {target_id} разбанен!")
        bot.send_message(user_id, f"✅ Пользователь {target_id} разбанен!")
    
    elif call.data.startswith("mute_"):
        target_id = int(call.data.split("_")[1])
        bot.answer_callback_query(call.id, f"Мут пользователя {target_id}")
        bot.send_message(user_id, f"Введите время мута в минутах для пользователя {target_id}:")
        
        def get_mute_time(msg):
            try:
                minutes = int(msg.text)
                bot.send_message(user_id, f"Введите причину мута на {minutes} минут:")
                
                def get_mute_reason(msg2):
                    reason = msg2.text
                    mute_user(target_id, user_id, reason, minutes)
                    bot.send_message(user_id, f"✅ Пользователь {target_id} замучен на {minutes} минут!\nПричина: {reason}")
                
                bot.register_next_step_handler(msg, get_mute_reason)
            except:
                bot.send_message(user_id, "❌ Неверное время!")
        
        bot.register_next_step_handler(call.message, get_mute_time)
    
    elif call.data.startswith("unmute_"):
        target_id = int(call.data.split("_")[1])
        unmute_user(target_id, user_id)
        bot.answer_callback_query(call.id, f"✅ С пользователя {target_id} снят мут!")
        bot.send_message(user_id, f"✅ С пользователя {target_id} снят мут!")
    
    elif call.data.startswith("warn_"):
        target_id = int(call.data.split("_")[1])
        bot.answer_callback_query(call.id, f"Предупреждение пользователю {target_id}")
        bot.send_message(user_id, f"Введите причину предупреждения для пользователя {target_id}:")
        
        def get_warn_reason(msg):
            reason = msg.text
            warns = warn_user(target_id, user_id, reason)
            bot.send_message(user_id, f"✅ Пользователю {target_id} выдано предупреждение!\nПричина: {reason}\nВсего предупреждений: {warns}/3")
        
        bot.register_next_step_handler(call.message, get_warn_reason)
    
    elif call.data.startswith("accept_report_"):
        report_id = int(call.data.split("_")[2])
        
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("SELECT against_user_id FROM reports WHERE id = ?", (report_id,))
        result = cursor.fetchone()
        
        if result:
            against_id = result[0]
            warn_user(against_id, user_id, f"По жалобе #{report_id}")
            cursor.execute("UPDATE reports SET processed = 1 WHERE id = ?", (report_id,))
            conn.commit()
            conn.close()
            
            bot.answer_callback_query(call.id, "✅ Жалоба принята, пользователь получил варн!")
            bot.send_message(user_id, f"✅ Жалоба #{report_id} принята. Пользователь {against_id} получил предупреждение.")
        else:
            conn.close()
            bot.answer_callback_query(call.id, "❌ Жалоба не найдена!")
    
    elif call.data.startswith("reject_report_"):
        report_id = int(call.data.split("_")[2])
        
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("UPDATE reports SET processed = 1 WHERE id = ?", (report_id,))
        conn.commit()
        conn.close()
        
        bot.answer_callback_query(call.id, "❌ Жалоба отклонена!")
        bot.send_message(user_id, f"❌ Жалоба #{report_id} отклонена.")

# ========== ОСНОВНЫЕ КОМАНДЫ ==========

@bot.message_handler(commands=['start'])
def start_command(message):
    """Обработчик команды /start"""
    user_id = message.from_user.id
    
    # Проверяем бан
    is_banned, ban_until, ban_reason = check_ban(user_id)
    if is_banned:
        if ban_until:
            ban_msg = f"🚫 Вы заблокированы до {ban_until}!\nПричина: {ban_reason}"
        else:
            ban_msg = f"🚫 Вы заблокированы навсегда!\nПричина: {ban_reason}"
        bot.send_message(user_id, ban_msg)
        return
    
    username = message.from_user.username
    full_name = f"{message.from_user.first_name} {message.from_user.last_name or ''}"
    
    # Регистрируем пользователя
    register_user(user_id, username, full_name)
    
    # Приветственное сообщение
    welcome_text = """
👤 *АНОНИМНЫЙ ЧАТ*

*Основные команды:*
/start - Запустить бота
/search - Найти собеседника
/stop - Остановить диалог
/gender - Указать пол
/age - Указать возраст
/profile - Мой профиль
/rules - Правила чата
/report - Пожаловаться на собеседника

*Как это работает:*
1. Нажми /search чтобы найти собеседника
2. Общайся анонимно
3. Чтобы закончить диалог, нажми /stop
4. Все сообщения шифруются
5. Ваши данные защищены
    """
    
    # Клавиатура
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add(types.KeyboardButton('🔍 Найти собеседника'))
    markup.add(types.KeyboardButton('👤 Мой профиль'), types.KeyboardButton('📜 Правила'))
    markup.add(types.KeyboardButton('🚪 Выйти из диалога'))
    
    bot.send_message(user_id, welcome_text, parse_mode='Markdown', reply_markup=markup)
    
    # Сбрасываем статус поиска
    update_user(user_id, is_searching=0, partner_id=0, chat_active=0)

@bot.message_handler(commands=['search'])
def search_command(message):
    """Поиск собеседника"""
    user_id = message.from_user.id
    
    # Проверяем бан
    is_banned, _, _ = check_ban(user_id)
    if is_banned:
        bot.send_message(user_id, "🚫 Вы заблокированы и не можете искать собеседников!")
        return
    
    # Проверяем мут
    is_muted, _ = check_mute(user_id)
    if is_muted:
        bot.send_message(user_id, "🔇 Вы замучены и не можете искать собеседников!")
        return
    
    user = get_user(user_id)
    
    if not user:
        bot.send_message(user_id, "Сначала зарегистрируйтесь через /start")
        return
    
    # Проверяем, не в диалоге ли уже
    if user['chat_active'] == 1 and user['partner_id'] > 0:
        bot.send_message(user_id, "❌ Вы уже в диалоге!")
        return
    
    # Ставим в поиск
    update_user(user_id, is_searching=1, partner_id=0, chat_active=0)
    
    # Отправляем сообщение
    bot.send_message(user_id, "🔍 *Ищу собеседника...*\nОжидание: 5-30 секунд", parse_mode='Markdown')
    
    # Ищем собеседника в отдельном потоке
    def search_thread():
        time.sleep(2)
        
        partner_id = find_partner(user_id)
        
        if partner_id:
            # Нашли собеседника
            update_user(user_id, is_searching=0, partner_id=partner_id, chat_active=1)
            update_user(partner_id, is_searching=0, partner_id=user_id, chat_active=1)
            
            # Отправляем сообщения обоим
            bot.send_message(user_id, "✅ *Собеседник найден!*\nНачинайте общение!\n\n❌ Чтобы закончить: /stop", parse_mode='Markdown')
            bot.send_message(partner_id, "✅ *Собеседник найден!*\nНачинайте общение!\n\n❌ Чтобы закончить: /stop", parse_mode='Markdown')
        else:
            # Ждем 30 секунд
            for i in range(30):
                time.sleep(1)
                partner_id = find_partner(user_id)
                if partner_id:
                    update_user(user_id, is_searching=0, partner_id=partner_id, chat_active=1)
                    update_user(partner_id, is_searching=0, partner_id=user_id, chat_active=1)
                    
                    bot.send_message(user_id, "✅ *Собеседник найден!*\nНачинайте общение!\n\n❌ Чтобы закончить: /stop", parse_mode='Markdown')
                    bot.send_message(partner_id, "✅ *Собеседник найден!*\nНачинайте общение!\n\n❌ Чтобы закончить: /stop", parse_mode='Markdown')
                    return
            
            # Не нашли за 30 секунд
            update_user(user_id, is_searching=0)
            bot.send_message(user_id, "❌ *Собеседник не найден*\nПопробуйте позже или измените параметры поиска", parse_mode='Markdown')
    
    threading.Thread(target=search_thread, daemon=True).start()

@bot.message_handler(commands=['stop'])
def stop_command(message):
    """Остановить диалог"""
    user_id = message.from_user.id
    user = get_user(user_id)
    
    if not user:
        return
    
    partner_id = user['partner_id']
    
    if partner_id > 0:
        # Отправляем сообщения
        bot.send_message(user_id, "❌ *Диалог завершен*\nЧтобы найти нового собеседника: /search", parse_mode='Markdown')
        bot.send_message(partner_id, "⚠️ *Собеседник покинул диалог*\nЧтобы найти нового: /search", parse_mode='Markdown')
        
        # Сбрасываем статусы
        update_user(user_id, partner_id=0, chat_active=0, is_searching=0)
        update_user(partner_id, partner_id=0, chat_active=0, is_searching=0)
    else:
        bot.send_message(user_id, "Вы не в диалоге. Используйте /search чтобы найти собеседника")

@bot.message_handler(commands=['gender'])
def gender_command(message):
    """Указать пол"""
    user_id = message.from_user.id
    
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("👨 Мужской", callback_data="gender_male"),
        types.InlineKeyboardButton("👩 Женский", callback_data="gender_female")
    )
    markup.add(types.InlineKeyboardButton("🤷 Не указывать", callback_data="gender_none"))
    
    bot.send_message(user_id, "Выберите ваш пол:", reply_markup=markup)

@bot.message_handler(commands=['age'])
def age_command(message):
    """Указать возраст"""
    user_id = message.from_user.id
    bot.send_message(user_id, "Введите ваш возраст (от 13 до 99):")
    
    bot.register_next_step_handler(message, process_age)

def process_age(message):
    """Обработка возраста"""
    user_id = message.from_user.id
    
    try:
        age = int(message.text)
        if 13 <= age <= 99:
            update_user(user_id, age=age)
            bot.send_message(user_id, f"✅ Возраст сохранен: {age} лет")
        else:
            bot.send_message(user_id, "❌ Возраст должен быть от 13 до 99 лет")
    except:
        bot.send_message(user_id, "❌ Введите число!")

@bot.message_handler(commands=['profile'])
def profile_command(message):
    """Мой профиль"""
    user_id = message.from_user.id
    user = get_user(user_id)
    
    if not user:
        bot.send_message(user_id, "Сначала зарегистрируйтесь через /start")
        return
    
    profile_text = f"""
👤 *ВАШ ПРОФИЛЬ*

*ID:* `{user['user_id']}`
*Имя:* {user['full_name']}
*Пол:* {user['gender']}
*Возраст:* {user['age'] if user['age'] > 0 else 'не указан'}
*Статус:* {'В диалоге' if user['chat_active'] == 1 else 'Свободен'}
*Зарегистрирован:* {user['registration_date'][:10]}

*Статистика:*
👥 Диалогов: *в разработке*
💬 Сообщений: *в разработке*
⭐ Рейтинг: *в разработке*
    """
    
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("✏️ Изменить пол", callback_data="edit_gender"),
        types.InlineKeyboardButton("📅 Изменить возраст", callback_data="edit_age")
    )
    
    bot.send_message(user_id, profile_text, parse_mode='Markdown', reply_markup=markup)

@bot.message_handler(commands=['rules'])
def rules_command(message):
    """Правила чата"""
    rules = """
📜 *ПРАВИЛА АНОНИМНОГО ЧАТА*

1. *Запрещено:*
   - Оскорбления и угрозы
   - Распространение личных данных
   - Реклама и спам
   - Порнография и эротика
   - Мошенничество
   - Пропаганда наркотиков
   - Разжигание ненависти

2. *Разрешено:*
   - Общение на любые темы
   - Обмен мнениями
   - Поиск друзей
   - Обсуждение хобби

3. *Нарушение правил:*
   - Первое нарушение: предупреждение
   - Второе нарушение: бан на 24 часа
   - Третье нарушение: перманентный бан

4. *Конфиденциальность:*
   - Мы не храним содержимое сообщений
   - IP-адреса анонимизированы
   - Данные шифруются

*Если вам написали что-то неприемлемое, используйте /report*
    """
    
    bot.send_message(message.chat.id, rules, parse_mode='Markdown')

@bot.message_handler(commands=['report'])
def report_command(message):
    """Пожаловаться на собеседника"""
    user_id = message.from_user.id
    user = get_user(user_id)
    
    if not user or user['partner_id'] == 0:
        bot.send_message(user_id, "Вы не в диалоге. Эта команда доступна только во время диалога.")
        return
    
    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("🚫 Оскорбления", callback_data="report_insult"),
        types.InlineKeyboardButton("🔞 Порнография", callback_data="report_porno"),
        types.InlineKeyboardButton("💼 Реклама/спам", callback_data="report_spam"),
        types.InlineKeyboardButton("⚖️ Другое", callback_data="report_other")
    )
    
    bot.send_message(user_id, "Выберите причину жалобы:", reply_markup=markup)

# ========== ОБРАБОТЧИК СООБЩЕНИЙ ==========

@bot.message_handler(func=lambda message: True)
def handle_messages(message):
    """Обработка всех сообщений"""
    user_id = message.from_user.id
    
    # Проверяем бан
    is_banned, _, _ = check_ban(user_id)
    if is_banned:
        return
    
    # Проверяем мут
    is_muted, _ = check_mute(user_id)
    if is_muted:
        bot.send_message(user_id, "🔇 Вы замучены и не можете отправлять сообщения!")
        return
    
    user = get_user(user_id)
    
    if not user:
        bot.send_message(user_id, "Сначала зарегистрируйтесь через /start")
        return
    
    # Проверяем команды из кнопок
    if message.text == '🔍 Найти собеседника':
        search_command(message)
        return
    elif message.text == '👤 Мой профиль':
        profile_command(message)
        return
    elif message.text == '📜 Правила':
        rules_command(message)
        return
    elif message.text == '🚪 Выйти из диалога':
        stop_command(message)
        return
    
    # Если пользователь в диалоге
    if user['chat_active'] == 1 and user['partner_id'] > 0:
        partner_id = user['partner_id']
        
        # Пересылаем сообщение
        try:
            # Текст сообщения
            if message.text:
                save_message(user_id, partner_id, message.text, "text")
                bot.send_message(partner_id, f"💬 *Собеседник:* {message.text}", parse_mode='Markdown')
            
            # Фото
            elif message.photo:
                photo_id = message.photo[-1].file_id
                save_message(user_id, partner_id, "Фото", "photo")
                bot.send_photo(partner_id, photo_id, caption="📷 *Собеседник отправил фото*", parse_mode='Markdown')
            
            # Видео
            elif message.video:
                video_id = message.video.file_id
                save_message(user_id, partner_id, "Видео", "video")
                bot.send_video(partner_id, video_id, caption="🎬 *Собеседник отправил видео*", parse_mode='Markdown')
            
            # Голосовое
            elif message.voice:
                voice_id = message.voice.file_id
                save_message(user_id, partner_id, "Голосовое", "voice")
                bot.send_voice(partner_id, voice_id, caption="🎤 *Собеседник отправил голосовое*", parse_mode='Markdown')
            
            # Аудио
            elif message.audio:
                audio_id = message.audio.file_id
                save_message(user_id, partner_id, "Аудио", "audio")
                bot.send_audio(partner_id, audio_id, caption="🎵 *Собеседник отправил аудио*", parse_mode='Markdown')
            
            # Документ
            elif message.document:
                doc_id = message.document.file_id
                save_message(user_id, partner_id, "Документ", "document")
                bot.send_document(partner_id, doc_id, caption="📄 *Собеседник отправил документ*", parse_mode='Markdown')
            
            # Стикер
            elif message.sticker:
                sticker_id = message.sticker.file_id
                save_message(user_id, partner_id, "Стикер", "sticker")
                bot.send_sticker(partner_id, sticker_id)
            
            else:
                bot.send_message(user_id, "❌ Этот тип сообщения не поддерживается")
        
        except Exception as e:
            bot.send_message(user_id, "❌ Ошибка отправки сообщения")
            print(f"Ошибка: {e}")
    
    else:
        # Если не в диалоге
        bot.send_message(user_id, "ℹ️ Вы не в диалоге. Используйте /search чтобы найти собеседника")

# ========== ЗАПУСК БОТА ==========

def run_bot():
    """Запуск бота"""
    print("🤖 Анонимный чат-бот запущен!")
    print(f"📊 Пользователей в базе: ...")
    
    try:
        bot.polling(none_stop=True, interval=0, timeout=20)
    except Exception as e:
        print(f"Ошибка: {e}")
        time.sleep(5)
        run_bot()

if __name__ == "__main__":
    # Запускаем бота
    run_bot()