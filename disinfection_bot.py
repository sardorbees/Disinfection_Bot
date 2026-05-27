import logging
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from sqlalchemy import create_engine, Column, Integer, String, DateTime, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import asyncio

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# База данных
Base = declarative_base()
engine = create_engine('sqlite:///disinfection.db')
Session = sessionmaker(bind=engine)

class DisinfectionRecord(Base):
    __tablename__ = 'disinfection_records'
    
    id = Column(Integer, primary_key=True)
    room_number = Column(String(50))
    date = Column(DateTime, default=datetime.now)
    status = Column(String(20), default='pending')  # pending, completed, cancelled
    disinfected_by = Column(String(100))
    notes = Column(String(500))
    user_id = Column(Integer)

Base.metadata.create_all(engine)

# Класс для управления дезинфекцией
class DisinfectionManager:
    def __init__(self):
        self.session = Session()
    
    def add_record(self, room_number, user_id, disinfected_by, notes=""):
        record = DisinfectionRecord(
            room_number=room_number,
            user_id=user_id,
            disinfected_by=disinfected_by,
            notes=notes
        )
        self.session.add(record)
        self.session.commit()
        return record
    
    def update_status(self, record_id, status):
        record = self.session.query(DisinfectionRecord).filter_by(id=record_id).first()
        if record:
            record.status = status
            self.session.commit()
            return True
        return False
    
    def get_today_records(self):
        today = datetime.now().date()
        tomorrow = today + timedelta(days=1)
        return self.session.query(DisinfectionRecord).filter(
            DisinfectionRecord.date >= today,
            DisinfectionRecord.date < tomorrow
        ).all()
    
    def get_pending_records(self):
        return self.session.query(DisinfectionRecord).filter_by(status='pending').all()
    
    def get_room_history(self, room_number):
        return self.session.query(DisinfectionRecord).filter_by(room_number=room_number).order_by(DisinfectionRecord.date.desc()).limit(10).all()

manager = DisinfectionManager()

# Команды бота
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Начало работы с ботом"""
    keyboard = [
        [InlineKeyboardButton("📝 Новая дезинфекция", callback_data='new_disinfection')],
        [InlineKeyboardButton("📊 Сегодняшние записи", callback_data='today_records')],
        [InlineKeyboardButton("⏳ Ожидающие дезинфекции", callback_data='pending_records')],
        [InlineKeyboardButton("🔍 История помещения", callback_data='room_history')],
        [InlineKeyboardButton("📈 Статистика", callback_data='statistics')],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data='help')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        "🏥 *Система дезинфекции*\n\n"
        "Добро пожаловать! Я помогу вам отслеживать дезинфекцию помещений.\n\n"
        "Выберите действие:",
        reply_markup=reply_markup,
        parse_mode='Markdown'
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Помощь"""
    help_text = """
🤖 *Помощь по боту дезинфекции*

*Доступные команды:*
/start - Главное меню
/help - Эта справка
/new - Новая запись о дезинфекции
/today - Дезинфекция за сегодня
/pending - Ожидающие дезинфекции
/history - История по помещению
/stats - Статистика

*Как использовать:*
1. Добавьте новую запись о проведенной дезинфекции
2. Отслеживайте статус дезинфекций
3. Просматривайте историю помещений
4. Получайте статистику по дезинфекциям

*Статусы дезинфекции:*
• ⏳ Ожидает - Дезинфекция запланирована
• ✅ Выполнена - Дезинфекция проведена
• ❌ Отменена - Дезинфекция отменена
"""
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def new_disinfection_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Начать процесс добавления дезинфекции"""
    query = update.callback_query
    await query.answer()
    
    await query.edit_message_text(
        "🏥 *Новая запись о дезинфекции*\n\n"
        "Введите номер помещения:",
        parse_mode='Markdown'
    )
    context.user_data['waiting_for'] = 'room_number'

async def handle_room_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка номера помещения"""
    room_number = update.message.text
    context.user_data['room_number'] = room_number
    context.user_data['waiting_for'] = 'disinfected_by'
    
    await update.message.reply_text(
        f"Помещение *{room_number}*\n\n"
        "Введите ФИО сотрудника, проводившего дезинфекцию:",
        parse_mode='Markdown'
    )

async def handle_disinfected_by(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка ФИО сотрудника"""
    disinfected_by = update.message.text
    context.user_data['disinfected_by'] = disinfected_by
    context.user_data['waiting_for'] = 'notes'
    
    keyboard = [
        [InlineKeyboardButton("📝 Добавить примечание", callback_data='add_notes')],
        [InlineKeyboardButton("✅ Завершить без примечаний", callback_data='no_notes')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        f"Сотрудник: *{disinfected_by}*\n\n"
        "Хотите добавить примечание?",
        reply_markup=reply_markup,
        parse_mode='Markdown'
    )

async def handle_notes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка примечаний"""
    notes = update.message.text
    await save_disinfection_record(update, context, notes)

async def save_disinfection_record(update: Update, context: ContextTypes.DEFAULT_TYPE, notes=""):
    """Сохранение записи о дезинфекции"""
    room_number = context.user_data.get('room_number')
    disinfected_by = context.user_data.get('disinfected_by')
    user_id = update.effective_user.id
    
    record = manager.add_record(room_number, user_id, disinfected_by, notes)
    
    # Очищаем состояние
    context.user_data.clear()
    
    keyboard = [[InlineKeyboardButton("📊 Главное меню", callback_data='main_menu')]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        f"✅ *Дезинфекция успешно зарегистрирована!*\n\n"
        f"📍 Помещение: {room_number}\n"
        f"👤 Сотрудник: {disinfected_by}\n"
        f"🕐 Время: {datetime.now().strftime('%d.%m.%Y %H:%M')}\n"
        f"📝 Примечания: {notes if notes else 'Нет'}\n"
        f"🆔 ID записи: {record.id}",
        reply_markup=reply_markup,
        parse_mode='Markdown'
    )

async def today_records(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать записи за сегодня"""
    query = update.callback_query
    await query.answer()
    
    records = manager.get_today_records()
    
    if not records:
        await query.edit_message_text(
            "📊 *Дезинфекция за сегодня*\n\n"
            "За сегодня нет записей о дезинфекции.",
            parse_mode='Markdown'
        )
        return
    
    message = "📊 *Дезинфекция за сегодня*\n\n"
    for record in records:
        status_emoji = "✅" if record.status == 'completed' else "⏳" if record.status == 'pending' else "❌"
        message += f"{status_emoji} *{record.room_number}* - {record.disinfected_by}\n"
        message += f"   Время: {record.date.strftime('%H:%M')}\n"
        message += f"   Статус: {record.status}\n\n"
    
    keyboard = [[InlineKeyboardButton("🏠 Главное меню", callback_data='main_menu')]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(message, reply_markup=reply_markup, parse_mode='Markdown')

async def pending_records(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать ожидающие дезинфекции"""
    query = update.callback_query
    await query.answer()
    
    records = manager.get_pending_records()
    
    if not records:
        await query.edit_message_text(
            "⏳ *Ожидающие дезинфекции*\n\n"
            "Нет ожидающих дезинфекций.",
            parse_mode='Markdown'
        )
        return
    
    message = "⏳ *Ожидающие дезинфекции*\n\n"
    for record in records:
        message += f"🆔 {record.id} - *{record.room_number}*\n"
        message += f"   Сотрудник: {record.disinfected_by}\n"
        message += f"   Время: {record.date.strftime('%d.%m.%Y %H:%M')}\n"
        message += f"   Примечания: {record.notes}\n\n"
    
    keyboard = [
        [InlineKeyboardButton("✅ Отметить выполненной", callback_data='mark_completed')],
        [InlineKeyboardButton("🏠 Главное меню", callback_data='main_menu')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(message, reply_markup=reply_markup, parse_mode='Markdown')

async def room_history_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Начать поиск истории помещения"""
    query = update.callback_query
    await query.answer()
    
    await query.edit_message_text(
        "🔍 *История дезинфекции помещения*\n\n"
        "Введите номер помещения для просмотра истории:",
        parse_mode='Markdown'
    )
    context.user_data['waiting_for'] = 'history_room'

async def handle_history_room(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка номера помещения для истории"""
    room_number = update.message.text
    records = manager.get_room_history(room_number)
    
    if not records:
        await update.message.reply_text(
            f"🔍 *История помещения {room_number}*\n\n"
            f"Записей о дезинфекции для помещения {room_number} не найдено.",
            parse_mode='Markdown'
        )
        return
    
    message = f"🔍 *История помещения {room_number}*\n\n"
    for i, record in enumerate(records, 1):
        status_emoji = "✅" if record.status == 'completed' else "⏳"
        message += f"{i}. {status_emoji} *{record.date.strftime('%d.%m.%Y')}*\n"
        message += f"   Сотрудник: {record.disinfected_by}\n"
        message += f"   Статус: {record.status}\n"
        if record.notes:
            message += f"   Примечания: {record.notes}\n"
        message += "\n"
    
    keyboard = [[InlineKeyboardButton("🏠 Главное меню", callback_data='main_menu')]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(message, reply_markup=reply_markup, parse_mode='Markdown')
    context.user_data.clear()

async def statistics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать статистику"""
    query = update.callback_query
    await query.answer()
    
    session = Session()
    
    # Общая статистика
    total_records = session.query(DisinfectionRecord).count()
    completed_today = session.query(DisinfectionRecord).filter(
        DisinfectionRecord.date >= datetime.now().date(),
        DisinfectionRecord.status == 'completed'
    ).count()
    
    # Статистика по помещениям
    rooms_stats = session.query(
        DisinfectionRecord.room_number,
        DisinfectionRecord.status
    ).all()
    
    unique_rooms = len(set([r.room_number for r in rooms_stats]))
    
    # Последние 5 записей
    recent_records = session.query(DisinfectionRecord).order_by(DisinfectionRecord.date.desc()).limit(5).all()
    
    message = f"""
📈 *Статистика дезинфекции*

📊 *Общая информация:*
• Всего дезинфекций: {total_records}
• Выполнено сегодня: {completed_today}
• Обработано помещений: {unique_rooms}

📅 *Последние 5 записей:*
"""
    
    for record in recent_records:
        message += f"\n• {record.date.strftime('%d.%m.%Y %H:%M')} - Помещение {record.room_number} ({record.status})"
    
    keyboard = [[InlineKeyboardButton("🏠 Главное меню", callback_data='main_menu')]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(message, reply_markup=reply_markup, parse_mode='Markdown')
    session.close()

async def mark_completed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отметить дезинфекцию как выполненную"""
    query = update.callback_query
    await query.answer()
    
    records = manager.get_pending_records()
    
    if not records:
        await query.edit_message_text("Нет ожидающих дезинфекций.")
        return
    
    keyboard = []
    for record in records:
        keyboard.append([InlineKeyboardButton(
            f"✅ Помещение {record.room_number} ({record.date.strftime('%H:%M')})",
            callback_data=f'complete_{record.id}'
        )])
    keyboard.append([InlineKeyboardButton("🏠 Главное меню", callback_data='main_menu')])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(
        "Выберите дезинфекцию для отметки как выполненной:",
        reply_markup=reply_markup
    )

async def handle_complete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка отметки выполнения"""
    query = update.callback_query
    await query.answer()
    
    record_id = int(query.data.split('_')[1])
    if manager.update_status(record_id, 'completed'):
        await query.edit_message_text("✅ Дезинфекция отмечена как выполненная!")
    else:
        await query.edit_message_text("❌ Ошибка при обновлении статуса")

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка callback запросов"""
    query = update.callback_query
    await query.answer()
    
    if query.data == 'main_menu':
        await start(update, context)
    elif query.data == 'new_disinfection':
        await new_disinfection_start(update, context)
    elif query.data == 'today_records':
        await today_records(update, context)
    elif query.data == 'pending_records':
        await pending_records(update, context)
    elif query.data == 'room_history':
        await room_history_start(update, context)
    elif query.data == 'statistics':
        await statistics(update, context)
    elif query.data == 'help':
        await help_command(update, context)
    elif query.data == 'mark_completed':
        await mark_completed(update, context)
    elif query.data == 'add_notes':
        await query.edit_message_text("Введите примечание:")
        context.user_data['waiting_for'] = 'notes'
    elif query.data == 'no_notes':
        await save_disinfection_record(update, context)
    elif query.data.startswith('complete_'):
        await handle_complete(update, context)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка текстовых сообщений"""
    waiting_for = context.user_data.get('waiting_for')
    
    if waiting_for == 'room_number':
        await handle_room_number(update, context)
    elif waiting_for == 'disinfected_by':
        await handle_disinfected_by(update, context)
    elif waiting_for == 'notes':
        await handle_notes(update, context)
    elif waiting_for == 'history_room':
        await handle_history_room(update, context)
    else:
        await update.message.reply_text(
            "Пожалуйста, используйте кнопки меню для навигации.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🏠 Главное меню", callback_data='main_menu')
            ]])
        )

def main():
    """Запуск бота"""
    # Замените 'YOUR_TOKEN' на токен вашего бота
    TOKEN = 'YOUR_BOT_TOKEN_HERE'
    
    application = Application.builder().token(TOKEN).build()
    
    # Регистрация обработчиков
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    print("Бот запущен...")
    application.run_polling()

if __name__ == '__main__':
    main()