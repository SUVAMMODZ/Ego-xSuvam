import os
import asyncio
import logging
from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from pytgcalls import PyTgCalls
from pytgcalls.types import MediaStream
from flask import Flask
from threading import Thread

# ================== CONFIG ==================
API_ID = int(os.environ.get("30696661", 0))
API_HASH = os.environ.get("04b37c9d76c1207246805cf71cb07681", "")
BOT_TOKEN = os.environ.get("8925428244:AAHR4fHlcwsoooitGiABZ-zVSHr_-hGeIOg", "")
SESSION_STRING = os.environ.get("1BVtsOKMBu062xWnW91zxgBHQ2yd5O28hVmDFLerqM3I04Y2loHQPaL-YrtplnZTVwMDHWv1mde0eNh2c2g37DpcQvW5ZnN5KLCnQLKaPVN1m-DmeYxKzHR1IJaNWPZ5j-Jr66YonKcD4c7nmUTgwjFm-Qio8VpTcuo2NKE1q_rvzF-nDzQLdXPAmISC9Z5Om9DSdPZLBNCOX-u_syA2C4RocF7Mw-VV3QvmxCjJGkOjBjRw7BDFyoITqipM7ADoms5c9HRM-Dw_1uK6THB0F3WOGdJ1zlbYRpFPxc3ldBpNJG5IJGSw_6SwjkYRkam4kPlabH-ZawJzKA-D0CxQD_nLEI9wtD9A=", "")

RECORDINGS_DIR = "recordings"
os.makedirs(RECORDINGS_DIR, exist_ok=True)

# ================== KEEP-ALIVE (Render) ==================
app = Flask(__name__)
@app.route('/')
def home():
    return "Bot is alive!"

def run_flask():
    app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 8080)))

def keep_alive():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()

# ================== CLIENTS ==================
bot = Client("bot_session", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)
assistant = Client("assistant_session", api_id=API_ID, api_hash=API_HASH, session_string=SESSION_STRING)

# Initialize PyTgCalls with the assistant userbot
calls = PyTgCalls(assistant)

# Global state per chat
playlists = {}          # chat_id -> list of file paths
current_index = {}      # chat_id -> int
is_playing = {}         # chat_id -> bool

# ================== HELPERS ==================
def get_recordings():
    files = []
    for f in sorted(os.listdir(RECORDINGS_DIR)):
        if f.lower().endswith(('.mp3', '.m4a', '.wav', '.ogg', '.opus', '.flac', '.aac')):
            files.append(os.path.join(RECORDINGS_DIR, f))
    return files

async def play_next(chat_id):
    """Play the next recording in the queue, loop back to start after the last."""
    if chat_id not in playlists or not playlists[chat_id]:
        await bot.send_message(chat_id, "❌ No recordings uploaded.")
        return

    playlist = playlists[chat_id]
    idx = current_index.get(chat_id, 0) % len(playlist)  # loop
    file_path = playlist[idx]

    try:
        # New PyTgCalls 3.0.1 API for joining and playing a file
        stream = MediaStream(file_path)
        await calls.join_group_call(chat_id, stream)
        
        await bot.send_message(chat_id, f"▶️ Now playing: `{os.path.basename(file_path)}` (Track {idx+1}/{len(playlist)})")
        current_index[chat_id] = (idx + 1) % len(playlist)
        is_playing[chat_id] = True
    except Exception as e:
        await bot.send_message(chat_id, f"⚠️ Error playing file: {e}")
        is_playing[chat_id] = False

# ================== BOT HANDLERS ==================
@bot.on_message(filters.command("start") & filters.private)
async def start_handler(client, message):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Upload Recording", callback_data="upload")],
        [InlineKeyboardButton("🆔 Send Group ID", callback_data="send_group")]
    ])
    await message.reply(
        "🎵 **Voice Chat Bot**\n\n"
        "Choose an option below:\n"
        "• Upload Recording → send me an audio file.\n"
        "• Send Group ID → I'll join that group's voice chat and start playing all uploaded recordings in a loop.",
        reply_markup=keyboard
    )

@bot.on_callback_query()
async def callback_handler(client, callback_query):
    data = callback_query.data
    if data == "upload":
        await callback_query.message.reply("📤 Please send me the audio file now.")
    elif data == "send_group":
        await callback_query.message.reply("🆔 Please send the group ID (e.g., `-1001234567890`).")
    await callback_query.answer()

@bot.on_message(filters.audio | filters.voice | filters.document & filters.private)
async def upload_handler(client, message):
    if not (message.audio or message.voice or (message.document and message.document.file_name.lower().endswith(('.mp3','.m4a','.wav','.ogg','.opus','.flac','.aac')))):
        await message.reply("❌ Please upload a valid audio file.")
        return

    await message.reply("⏳ Downloading your recording...")
    file_path = await message.download(file_name=os.path.join(RECORDINGS_DIR, ""))
    await message.reply(f"✅ Saved: `{os.path.basename(file_path)}`\nYou can upload more or send a group ID to start playback.")

@bot.on_message(filters.text & filters.private & filters.regex(r'^-?\d+$'))
async def group_id_handler(client, message):
    chat_id = int(message.text.strip())
    await message.reply(f"🔍 Checking group `{chat_id}`...")

    try:
        chat = await bot.get_chat(chat_id)
    except Exception as e:
        await message.reply(f"❌ Could not access that group. Make sure the bot and your assistant account are both members. Error: {e}")
        return

    recordings = get_recordings()
    if not recordings:
        await message.reply("❌ No recordings found. Please upload at least one audio file first.")
        return

    playlists[chat_id] = recordings
    current_index[chat_id] = 0
    is_playing[chat_id] = False

    await message.reply(f"✅ Group `{chat_id}` registered with {len(recordings)} recording(s).\nStarting playback now...")
    await play_next(chat_id)

# ================== PYTGCALLS EVENT: NEXT TRACK ==================
@calls.on_stream_end()
async def stream_end_handler(client, update):
    chat_id = update.chat_id
    if is_playing.get(chat_id, False):
        await play_next(chat_id)  # automatically play next / loop

# ================== START ==================
async def main():
    keep_alive()
    await bot.start()
    await assistant.start()
    await calls.start()
    logging.info("Bot & Assistant started.")
    await asyncio.Event().wait()  # run forever

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
