import asyncio
import aiosqlite
import random
import json
from datetime import datetime
from PIL import Image, ImageDraw
from io import BytesIO

from aiogram import Bot, Dispatcher, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery, Message, BufferedInputFile
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import os
from dotenv import load_dotenv
load_dotenv()

TOKEN = os.getenv("TOKEN")
bot = Bot(TOKEN)
dp = Dispatcher()

class QuizState(StatesGroup):
    choosing_count = State()
    in_quiz = State()


async def init_db():
    async with aiosqlite.connect("quiz_results.db") as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS ratings (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT,
                total_score INTEGER DEFAULT 0,
                tests_count INTEGER DEFAULT 0
            )
        """)
        await db.commit()

async def save_result(user_id, name, score):
    async with aiosqlite.connect("quiz_results.db") as db:
        # Foydalanuvchi borligini tekshirish
        async with db.execute("SELECT total_score, tests_count FROM ratings WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            if row:
                new_score = row[0] + score
                new_count = row[1] + 1
                await db.execute("UPDATE ratings SET total_score = ?, tests_count = ?, full_name = ? WHERE user_id = ?",
                                 (new_score, new_count, name, user_id))
            else:
                await db.execute("INSERT INTO ratings (user_id, full_name, total_score, tests_count) VALUES (?, ?, ?, ?)",
                                 (user_id, name, score, 1))
        await db.commit()
        
@dp.message(Command("rating"))
async def show_rating(msg: Message):
    async with aiosqlite.connect("quiz_results.db") as db:
        async with db.execute("SELECT full_name, total_score FROM ratings ORDER BY total_score DESC LIMIT 10") as cursor:
            rows = await cursor.fetchall()
            
    if not rows:
        await msg.answer("Hozircha reyting bo'sh.")
        return

    text = "🏆 **TOP 10 FOYDALANUVCHI**\n\n"
    for i, row in enumerate(rows, 1):
        text += f"{i}. {row[0]} — {row[1]} ball\n"
    
    await msg.answer(text, parse_mode="Markdown")                


def load_questions():
    with open('questions.json', 'r', encoding='utf-8') as f:
        return json.load(f)

# Sertifikat funksiyasi
def create_cert(name, score, total, sub):
    img = Image.new('RGB', (1000, 700), color=(10, 30, 60))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 980, 680], outline="gold", width=10)
    draw.text((500, 150), "SERTIFIKAT", fill="gold", anchor="mm", font_size=80)
    draw.text((500, 300), name.upper(), fill="white", anchor="mm", font_size=60)
    draw.text((500, 450), f"Fan: {sub}", fill="white", anchor="mm", font_size=40)
    draw.text((500, 550), f"Natija: {score} / {total}", fill="gold", anchor="mm", font_size=50)
    
    bio = BytesIO()
    img.save(bio, format='PNG')
    bio.seek(0)
    return bio

@dp.message(Command("start"))
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    db = load_questions()
    btns = [[InlineKeyboardButton(text=f"📚 {s}", callback_data=f"sel_{s}")] for s in db.keys()]
    await msg.answer("Fanni tanlang:", reply_markup=InlineKeyboardMarkup(inline_keyboard=btns))

@dp.callback_query(F.data.startswith("sel_"))
async def select_sub(call: CallbackQuery, state: FSMContext):
    sub = call.data.split("_")[1]
    db = load_questions()
    max_q = len(db[sub])
    
    await state.update_data(subject=sub)
    await state.set_state(QuizState.choosing_count)
    
    # Savol sonini tanlash tugmalari
    counts = [5, 10, 15, 20]
    btns = [[InlineKeyboardButton(text=f"{c} ta", callback_data=f"count_{c}")] for c in counts if c <= max_q]
    # Agar max_q ro'yxatdagilardan farqli bo'lsa, hammasini yechish tugmasi
    btns.append([InlineKeyboardButton(text=f"Hammasi ({max_q} ta)", callback_data=f"count_{max_q}")])
    
    await call.message.edit_text(f"<b>{sub}</b> fanida {max_q} ta savol bor.\nNechtasini yechmoqchisiz?", 
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=btns), parse_mode="HTML")

@dp.callback_query(F.data.startswith("count_"))
async def set_count(call: CallbackQuery, state: FSMContext):
    count = int(call.data.split("_")[1])
    data = await state.get_data()
    sub = data['subject']
    
    db = load_questions()
    all_q = db[sub]
    random.shuffle(all_q) # Savollar random
    selected_q = all_q[:count]
    
    await state.update_data(qs=selected_q, idx=0, score=0, total=count)
    await state.set_state(QuizState.in_quiz)
    await call.message.delete()
    await send_q(call.message, state)

async def send_q(msg: Message, state: FSMContext):
    data = await state.get_data()
    idx, qs, total = data['idx'], data['qs'], data['total']

    if idx >= total:
        cert = create_cert(msg.chat.first_name, data['score'], total, data['subject'])
        await msg.answer_photo(BufferedInputFile(cert.read(), filename="c.png"), 
                               caption=f"Tayyor! Natija: {data['score']}/{total}")
        await state.clear()
        return

    curr = qs[idx]
    opts = list(enumerate(curr['o']))
    random.shuffle(opts) # Javoblar random
    
    btns = [[InlineKeyboardButton(text=o, callback_data=f"ans_{i}")] for i, o in opts]
    await msg.answer(f"<b>{data['subject']}</b> | Savol {idx+1}/{total}\n\n{curr['q']}", 
                     reply_markup=InlineKeyboardMarkup(inline_keyboard=btns), parse_mode="HTML")

@dp.callback_query(F.data.startswith("ans_"))
async def check_a(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    
    # 1. Xotirada savollar borligini tekshirish (KeyError: 'qs' oldini oladi)
    if not data or 'qs' not in data:
        await call.answer("⚠️ Ma'lumot topilmadi. Bot yangilangan bo'lishi mumkin. Iltimos, /start bosing.", show_alert=True)
        return

    ans = int(call.data.split("_")[1])
    idx = data.get('idx', 0)
    
    # To'g'ri javobni tekshirish
    try:
        if ans == data['qs'][idx]['c']:
            await call.answer("To'g'ri! ✅")
            await state.update_data(score=data['score'] + 1)
        else:
            await call.answer("Noto'g'ri! ❌", show_alert=True)
    except (IndexError, KeyError):
        await call.answer("Xatolik yuz berdi. Qayta boshlang.", show_alert=True)
        return
        
    await state.update_data(idx=idx + 1)

    # 2. Xabarni xavfsiz o'chirish (Message to delete not found oldini oladi)
    try:
        await call.message.delete()
    except Exception:
        pass # Xabar allaqachon o'chgan bo'lsa, xato bermaydi

    # Keyingi savolga o'tish
async def main():
    # 1. Jadvalni yaratish funksiyasini bot ishga tushishidan oldin chaqiramiz
    await init_db() 
    print("Bot ishga tushdi...")
    
    # 2. Keyin pollingni boshlaymiz
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())